#!/usr/bin/env python3
"""Gera os SVGs animados do perfil (tema Hatsune Miku x Kasane Teto).

    python tools/build.py              # gera tudo em Assets/svg/
    python tools/build.py cards footer # so algumas partes
    python tools/build.py stats        # so as contribuicoes (usado pelo GitHub Actions)

Como funciona
- Cada peca sai em duas versoes: desktop (Assets/svg/) e compacta (Assets/svg/m/),
  trocadas no README com <picture>. O GitHub espreme a coluna do README ao lado da
  barra lateral, entao a compacta vale para qualquer janela ate 1100px, nao so celular:

      janela   375  430  768  1024  1100 | 1101  1280  1440
      coluna   293  348  383   575   651 |  652   831   846   (px)

- MIN_SIZE garante que nenhum texto fique ilegivel depois dessa reducao.
- Todo texto vira <path> (fontTools), entao nada depende de fonte instalada.
- As imagens de Assets/art/ entram embutidas no SVG; o resto e vetor.
- As animacoes sao CSS em passos, todas no mesmo compasso (TICK). O navegador redesenha o
  SVG inteiro a cada mudanca; sem isso seriam 60 vezes por segundo, e o ventilador liga.
  Pelo mesmo motivo nao ha SMIL (<animate>): ele redesenha a cada quadro mesmo parado.
- As fontes (OFL, Google Fonts) sao baixadas para tools/.cache/fonts na 1a execucao.

Dependencias: fonttools (sempre) e pillow (tudo menos `stats` e `langs`).
"""
from __future__ import annotations

import base64
import html
import io
import json
import math
import os
import random
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

LOGIN = "SammyKunimatsu"

ROOT = Path(__file__).resolve().parent.parent
ART = ROOT / "Assets" / "art"
OUT = ROOT / "Assets" / "svg"
CACHE = ROOT / "tools" / ".cache"
FONTS = CACHE / "fonts"
ICONS = CACHE / "icons"

WD, WC = 1280, 560     # largura do canvas: desktop e compacto
MIN_SIZE = 18          # menor texto permitido: ~9px na pior coluna, ~12px no desktop
TICK = 0.1             # duracoes, atrasos e passos das animacoes sao multiplos disto (s)

# ── paleta ────────────────────────────────────────────────────────────────
INK = "#080B12"        # fundo dos banners
PANEL = "#10151F"      # fundo dos paineis
LINE = "#232C3D"       # bordas
TEXT = "#F1F7F8"
SOFT = "#C3CEDB"
MUTED = "#93A3B8"
MIKU, MIKU_HI = "#39C5BB", "#8AF2E8"
TETO, TETO_HI = "#E8415F", "#FF96AB"
ACCENTS = {"miku": (MIKU, MIKU_HI), "teto": (TETO, TETO_HI)}

GFONTS = "https://github.com/google/fonts/raw/main/ofl/"
FONT_SOURCES = {
    "Unbounded.ttf": GFONTS + "unbounded/Unbounded%5Bwght%5D.ttf",
    "Figtree.ttf": GFONTS + "figtree/Figtree%5Bwght%5D.ttf",
    "JetBrainsMono.ttf": GFONTS + "jetbrainsmono/JetBrainsMono%5Bwght%5D.ttf",
    "DelaGothicOne.ttf": GFONTS + "delagothicone/DelaGothicOne-Regular.ttf",
}
SIMPLE_ICONS = "https://cdn.jsdelivr.net/npm/simple-icons@11.14.0/icons/{slug}.svg"


# ── utilidades ────────────────────────────────────────────────────────────
def num(v: float) -> str:
    s = f"{v:.1f}"
    if s.endswith(".0"):
        s = s[:-2]
    return "0" if s == "-0" else s


def fetch(url: str, dest: Path) -> Path:
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(url, headers={"User-Agent": "profile-readme-build"})
        with urllib.request.urlopen(req, timeout=60) as r:
            dest.write_bytes(r.read())
    return dest


class Face:
    """Uma fonte (ou instancia de peso de uma fonte variavel) pronta para virar path."""

    def __init__(self, file: str, wght: int | None = None):
        src = fetch(FONT_SOURCES[file], FONTS / file)
        if wght is None:
            font = TTFont(src)
        else:
            inst = FONTS / f"{Path(file).stem}-{wght}.ttf"
            if not inst.exists():
                tmp = inst.with_suffix(f".{os.getpid()}.tmp")
                instancer.instantiateVariableFont(TTFont(src), {"wght": wght}).save(tmp)
                tmp.replace(inst)
            font = TTFont(inst)
        self.gs = font.getGlyphSet()
        self.cmap = font.getBestCmap()
        self.hmtx = font["hmtx"]
        self.upm = font["head"].unitsPerEm
        self.cap = getattr(font["OS/2"], "sCapHeight", 0) / self.upm or 0.7

    def has(self, ch: str) -> bool:
        return ord(ch) in self.cmap


_FACES: dict[tuple, Face] = {}


def face(file: str, wght: int | None = None) -> Face:
    key = (file, wght)
    if key not in _FACES:
        _FACES[key] = Face(file, wght)
    return _FACES[key]


def UB(w=700): return face("Unbounded.ttf", w)        # titulos e numeros
def SANS(w=500): return face("Figtree.ttf", w)        # texto corrido e rotulos
def MONO(w=500): return face("JetBrainsMono.ttf", w)  # terminal, codigo e etiquetas
def JP(): return face("DelaGothicOne.ttf")


def layout(t: str, f: Face, size: float, tracking: float = 0):
    """Posiciona os glifos; cai para outra fonte quando o glifo nao existe."""
    if size < MIN_SIZE:
        raise ValueError(f"texto pequeno demais ({size:.1f} < {MIN_SIZE}): {t!r}")
    out, x = [], 0.0
    for ch in t:
        ff = f if f.has(ch) else next((c for c in (JP(), MONO(), UB()) if c.has(ch)), None)
        if ff is None:
            raise KeyError(f"nenhuma fonte tem o glifo {ch!r}")
        g = ff.cmap[ord(ch)]
        out.append((ff, g, x))
        x += ff.hmtx[g][0] * size / ff.upm + tracking
    return out, (x - tracking if t else 0.0)


def text_d(t, f, size, x=0.0, y=0.0, anchor="start", tracking=0.0):
    """Texto -> (path d, largura)."""
    glyphs, w = layout(t, f, size, tracking)
    x0 = x - (w / 2 if anchor == "middle" else w if anchor == "end" else 0)
    parts = []
    for ff, g, gx in glyphs:
        pen = SVGPathPen(ff.gs, ntos=num)
        s = size / ff.upm
        ff.gs[g].draw(TransformPen(pen, (s, 0, 0, -s, x0 + gx, y)))
        parts.append(pen.getCommands())
    return "".join(parts), w


def text(t, f, size, x, y, fill, anchor="start", tracking=0.0, extra=""):
    d, _ = text_d(t, f, size, x, y, anchor, tracking)
    return f'<path d="{d}" fill="{fill}"{(" " + extra) if extra else ""}/>'


def width(t, f, size, tracking=0.0):
    return layout(t, f, size, tracking)[1]


def fit(t, f, size, max_w, tracking=0.0):
    """Maior corpo ate `size` em que o texto cabe em max_w."""
    w = width(t, f, size, tracking)
    return size if w <= max_w else size * max_w / w


def wrap(t, f, size, max_w):
    """Quebra em linhas de largura parecida, sem deixar palavra sozinha no fim."""
    def greedy(limit):
        lines, cur = [], ""
        for word in t.split():
            test = f"{cur} {word}".strip()
            if cur and width(test, f, size) > limit:
                lines.append(cur)
                cur = word
            else:
                cur = test
        return lines + [cur]
    best = greedy(max_w)
    limit = max_w
    while limit > max_w * 0.6 and len(greedy(limit - 8)) == len(best):
        limit -= 8
    return greedy(limit)


def data_uri(im, **kw) -> str:
    buf = io.BytesIO()
    im.save(buf, "WEBP", method=6, **kw)
    return "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode()


def chibi(name: str, px: int):
    """(data URI, proporcao largura/altura) de um chibi, reduzido para `px` de altura."""
    from PIL import Image
    im = Image.open(ART / f"chibi-{name}.webp").convert("RGBA")
    ratio = im.width / im.height
    return data_uri(im.resize((round(px * ratio), px), Image.LANCZOS), quality=88), ratio


def icon_d(slug: str) -> str:
    svg_txt = fetch(SIMPLE_ICONS.format(slug=slug), ICONS / f"{slug}.svg").read_text(encoding="utf-8")
    return re.search(r'<path d="([^"]+)"', svg_txt).group(1)


# quem pede menos movimento ve tudo parado: .mov some e .still aparece no lugar
# (Firefox e Safari respeitam dentro de <img>; o Chrome ainda ignora)
BASE_CSS = (".still{display:none}@media (prefers-reduced-motion:reduce)"
            "{*{animation:none!important}.mov{display:none}.still{display:inline}}")


def svg(w, h, label, css, defs, body) -> str:
    label = html.escape(label, quote=True)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {num(h)}" width="{w}" height="{num(h)}" '
        f'role="img" aria-label="{label}">\n<title>{label}</title>\n'
        + (f"<style>{css}{BASE_CSS}</style>\n" if css else "") + f"<defs>{defs}</defs>\n{body}\n</svg>\n"
    )


def write(name: str, content: str):
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    print(f"  {path.relative_to(ROOT).as_posix():36s} {path.stat().st_size / 1024:7.1f} KB")


def lin(id_, stops, x1=0, x2=1, y1=0, y2=0, user=False):
    units = ' gradientUnits="userSpaceOnUse"' if user else ""
    s = "".join(f'<stop offset="{o}" stop-color="{c}"{f" stop-opacity={chr(34)}{a}{chr(34)}" if a != 1 else ""}/>'
                for o, c, a in stops)
    return f'<linearGradient id="{id_}"{units} x1="{num(x1)}" x2="{num(x2)}" y1="{num(y1)}" y2="{num(y2)}">{s}</linearGradient>'


def glow(id_, color, cx, cy, r, a):
    return (f'<radialGradient id="{id_}" gradientUnits="userSpaceOnUse" cx="{num(cx)}" cy="{num(cy)}" r="{num(r)}">'
            f'<stop offset="0" stop-color="{color}" stop-opacity="{a}"/><stop offset="1" stop-color="{color}" stop-opacity="0"/></radialGradient>')


def duo(x1, x2, id_="duo"):
    return lin(id_, [(0, MIKU, 1), (.5, "#C9D6E4", 1), (1, TETO, 1)], x1, x2, user=True)


def panel(W, H, washes, rx=24):
    """Painel escuro com bordas e manchas de cor (ids de gradiente)."""
    return (f'<rect x="1" y="1" width="{W - 2}" height="{num(H - 2)}" rx="{rx}" fill="{PANEL}"/>'
            f'<g clip-path="url(#p)">' + "".join(f'<rect width="{W}" height="{num(H)}" fill="url(#{g})"/>' for g in washes) + "</g>"
            f'<rect x="1" y="1" width="{W - 2}" height="{num(H - 2)}" rx="{rx}" fill="none" stroke="{LINE}" stroke-width="1.5"/>')


def panel_clip(W, H, rx=24):
    return f'<clipPath id="p"><rect x="1" y="1" width="{W - 2}" height="{num(H - 2)}" rx="{rx}"/></clipPath>'


def keyframes(name, prop, values):
    """@keyframes com intervalos iguais, para casar com steps()."""
    n = len(values) - 1
    return f"@keyframes {name}{{" + "".join(f"{100 * i / n:.3f}%{{{prop.replace('$', str(v))}}}" for i, v in enumerate(values)) + "}"


def beat(rng, lo, hi):
    """Tempo aleatorio entre lo e hi, no compasso."""
    return round(rng.randint(round(lo / TICK), round(hi / TICK)) * TICK, 1)


EQ = {"eqa": [.2, .55, .8, .6, 1, .7], "eqb": [.4, .9, .55, 1, .35, .22], "eqc": [.14, .4, .3, .55, .92, .6, .75]}
EQ_CSS = ".eq rect{transform-box:fill-box;transform-origin:50% 100%}" + "".join(
    keyframes(k, "transform:scaleY($)", v) for k, v in EQ.items())
BOB_CSS = keyframes("bob", "transform:translateY($px)", [0, -.7, -2.5, -4.3, -5]) + ".bob{animation:bob 2s steps(5) infinite alternate}"


def eq_bars(rng, xs, base_y, heights, bw):
    out = ""
    for cx, h in zip(xs, heights):
        k, ticks = rng.choice(list(EQ)), rng.choice((2, 3, 3, 4))     # passos entre um nivel e o proximo
        dur = (len(EQ[k]) - 1) * ticks * TICK
        out += (f'<rect x="{num(cx - bw / 2)}" y="{num(base_y - h)}" width="{num(bw)}" height="{num(h)}" rx="{num(bw / 2.6)}" '
                f'style="animation:{k} {dur:.1f}s -{beat(rng, 0, 3)}s steps({ticks}) infinite alternate"/>')
    return out


# ── 1. banner principal ───────────────────────────────────────────────────
PHRASES = [
    "Desenvolvedor de Software",
    "Bots de Discord, web e jogos",
    "TypeScript · C# · Python",
    "Miku & Teto no fone de ouvido",
]


def typing(phrases, f, size, x0, y, fill, cursor_fill):
    """Efeito de digitacao: um clip desliza sobre cada frase, uma letra por TICK.

    Devolve (css, defs, corpo). O atraso negativo faz o 1o quadro ja mostrar a primeira frase inteira.
    """
    HOLD, GAP = 2.4, 0.4
    t, tracks = 0.0, []
    for p in phrases:
        glyphs, w = layout(p, f, size)
        stops = [g[2] for g in glyphs[1:]] + [w]          # largura apos cada caractere
        ev = []
        for s in stops:
            t += TICK
            ev.append((t, s))
        t += HOLD
        left = [0.0] + stops[:-1]
        for s in left[-1:0:-3] + [0.0]:                   # apaga 3 letras por vez
            t += TICK
            ev.append((t, s))
        t += GAP
        tracks.append((w, ev))
    total = t

    def frames(name, ev):
        return (f"@keyframes {name}{{0%{{transform:translateX(0)}}"
                + "".join(f"{100 * at / total:.3f}%{{transform:translateX({num(v)}px)}}" for at, v in ev) + "}")

    css = f".ty{{animation:{total:.1f}s -3s step-end infinite}}"
    defs, body = "", '<g class="mov">'
    for i, (p, (w, ev)) in enumerate(zip(phrases, tracks)):
        css += frames(f"ty{i}", ev) + f".ty{i}{{animation-name:ty{i}}}"
        defs += (f'<clipPath id="ty{i}"><rect class="ty ty{i}" x="{num(x0 - 2 - w)}" y="{num(y - size)}" '
                 f'width="{num(w + 2)}" height="{num(size * 1.5)}"/></clipPath>')
        body += f'<g clip-path="url(#ty{i})">{text(p, f, size, x0, y, fill)}</g>'
    css += (frames("cu", [e for _, ev in tracks for e in ev]) + "@keyframes blink{0%{opacity:1}50%{opacity:0}}"
            f".cur{{animation:cu {total:.1f}s -3s step-end infinite,blink 1s step-end infinite}}")
    body += (f'<rect class="cur" x="{num(x0 + 3)}" y="{num(y - size * 0.86)}" width="{num(size * 0.5)}" '
             f'height="{num(size * 1.08)}" rx="2" fill="{cursor_fill}"/></g>')
    return css, defs, body + f'<g class="still">{text(phrases[0], f, size, x0, y, fill)}</g>'


def vertical_tag(chars, code, x, y, accent, hi):
    """Etiqueta vertical no estilo poster japones, com o codigo dentro da mesma placa."""
    size, step, w = 24, 29, 60
    h = len(chars) * step + 64
    out = (f'<rect x="{x - w / 2}" y="{y}" width="{w}" height="{h}" rx="16" fill="{INK}" fill-opacity=".84" '
           f'stroke="{accent}" stroke-opacity=".8" stroke-width="1.5"/>')
    for i, ch in enumerate(chars):
        out += text(ch, JP(), size, x, y + 36 + i * step, hi, "middle")
    ly = y + len(chars) * step + 24
    out += f'<rect x="{x - 16}" y="{ly}" width="32" height="1.5" fill="{accent}" opacity=".7"/>'
    return out + text(code, MONO(700), 18, x, ly + 26, TEXT, "middle")


def name_glow(lines, cx, sigma):
    """Brilho atras do nome como imagem pronta: um filtro de blur seria refeito a cada quadro."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    UB(900)                                           # garante o .ttf desse peso no cache
    pad, k = sigma * 3, .5
    x0 = min(cx - w / 2 for *_, w in lines) - pad
    x1 = max(cx + w / 2 for *_, w in lines) + pad
    y0 = min(y - size for _, size, _, y, _ in lines) - pad
    y1 = max(y for *_, y, _ in lines) + pad
    W, H = round((x1 - x0) * k), round((y1 - y0) * k)
    mask = Image.new("L", (W, H))
    draw = ImageDraw.Draw(mask)
    for t, size, tracking, y, w in lines:
        font = ImageFont.truetype(str(FONTS / "Unbounded-900.ttf"), round(size * k))
        for (_, _, gx), ch in zip(layout(t, UB(900), size, tracking)[0], t):
            draw.text(((cx - w / 2 + gx - x0) * k, (y - y0) * k), ch, 255, font=font, anchor="ls")
    mask = mask.filter(ImageFilter.GaussianBlur(sigma * k))
    stops = [(0, (138, 242, 232)), (.42, (250, 255, 255)), (.58, (255, 248, 250)), (1, (255, 150, 171))]
    row = Image.new("RGB", (W, 1))
    for i in range(W):
        t = min(max((i / k + x0 - (cx - lines[0][4] / 2)) / lines[0][4], 0), 1)
        (a, ca), (b, cb) = next((p, q) for p, q in zip(stops, stops[1:]) if t <= q[0])
        f = (t - a) / (b - a)
        row.putpixel((i, 0), tuple(round(u + (v - u) * f) for u, v in zip(ca, cb)))
    im = row.resize((W, H)).convert("RGBA")
    im.putalpha(mask)
    return f'<image href="{data_uri(im, quality=80)}" x="{num(x0)}" y="{num(y0)}" width="{num(x1 - x0)}" height="{num(y1 - y0)}" opacity=".5"/>'


def name_defs(name, cx, tw):
    return (f'<clipPath id="nc"><path d="{name}"/></clipPath>'
            + lin("ng", [(0, MIKU_HI, 1), (.42, "#FAFFFF", 1), (.58, "#FFF8FA", 1), (1, TETO_HI, 1)], cx - tw / 2, cx + tw / 2, user=True)
            + lin("shg", [(0, "#fff", 0), (.5, "#fff", .85), (1, "#fff", 0)]))


def build_hero_d():
    from PIL import Image
    W, H = WD, 520
    rng = random.Random(3901)

    # recorte da arte: leve zoom e deslocamento para centralizar o vao escuro do meio
    src = Image.open(ART / "hero-source.jpg").convert("RGB")
    zoom, ox, oy = 1.04, 45, 12
    iw = W * zoom
    ih = iw * src.height / src.width
    box = (ox / iw * src.width, oy / ih * src.height, (ox + W) / iw * src.width, (oy + H) / ih * src.height)
    uri = data_uri(src.crop(tuple(round(v) for v in box)).resize((1920, 780), Image.LANCZOS), quality=82)

    # bloco do titulo
    cx, tw = 640, 436
    ub = UB(900)
    s1 = 100 * tw / width("SAMMY", ub, 100, 2)
    s2 = 100 * tw / width("KUNIMATSU", ub, 100, 1)
    pill_h = 50
    block = 30 + ub.cap * s1 + 16 + ub.cap * s2 + 28 + pill_h  # kicker + linhas + pilula
    top = (H - 46 - block) / 2 + 6                              # 46 = faixa do equalizador
    y_kick = top + 14
    y1 = top + 30 + ub.cap * s1
    y2 = y1 + 16 + ub.cap * s2
    y_pill = y2 + 28
    name = (text_d("SAMMY", ub, s1, cx, y1, "middle", 2 * s1 / 100)[0]
            + text_d("KUNIMATSU", ub, s2, cx, y2, "middle", 1 * s2 / 100)[0])

    halo = name_glow([("SAMMY", s1, 2 * s1 / 100, y1, tw), ("KUNIMATSU", s2, s2 / 100, y2, tw)], cx, 16)
    kick_d, kick_w = text_d("サミー・クニマツ", JP(), 19, cx, y_kick, "middle", 9)
    kl = cx - kick_w / 2 - 18
    kr = cx + kick_w / 2 + 18

    pill_w = 470
    px = cx - pill_w / 2
    ty_css, ty_defs, ty_body = typing(PHRASES, MONO(500), 21, px + 52, y_pill + 32.5, TEXT, TETO_HI)

    n = 66
    pitch = (W - 72) / n
    xs = [36 + pitch * (i + 0.5) for i in range(n)]
    hs = [(26 + 44 * abs(x - cx) / 604) * (0.5 + 0.5 * rng.random()) for x in xs]

    dots = ""
    for i in range(22):
        left = i % 2 == 0
        dur = rng.randint(5, 9)
        x = rng.uniform(24, 440) if left else rng.uniform(850, 1256)
        dots += (f'<circle cx="{num(x)}" cy="{num(rng.uniform(150, 500))}" r="{num(rng.uniform(1.4, 3.4))}" '
                 f'fill="{MIKU_HI if left else TETO_HI}" style="animation:rise {dur}s '
                 f'-{beat(rng, 0, 9)}s steps({dur * 2}) infinite"/>')
    notes = ""
    for ch, x, y, s, col, dur, dl in [("♪", 372, 196, 30, MIKU_HI, 8, 0), ("♫", 424, 404, 24, MIKU_HI, 9, -4),
                                       ("♫", 904, 180, 28, TETO_HI, 8, -2), ("♪", 874, 414, 24, TETO_HI, 10, -6)]:
        notes += f'<g style="animation:note {dur}s {dl}s steps({dur * 2}) infinite">{text(ch, JP(), s, x, y, col)}</g>'

    css = (
        EQ_CSS
        + "@keyframes rise{0%{transform:translateY(0);opacity:0}20%{transform:translateY(-22px);opacity:.9}100%{transform:translateY(-110px);opacity:0}}"
        "@keyframes note{0%{transform:translate(0,10px);opacity:0}20%{transform:translate(3px,-4px);opacity:.85}"
        "80%{transform:translate(11px,-44px);opacity:.6}100%{transform:translate(14px,-58px);opacity:0}}"
        + SHINE_CSS + ty_css
    )
    defs = (
        f'<clipPath id="card"><rect width="{W}" height="{H}" rx="28"/></clipPath>'
        + name_defs(name, cx, tw) + duo(0, W)
        + lin("fade", [(0, INK, 0), (1, INK, .88)], 0, 0, 0, 1)
        + f'<radialGradient id="scrim"><stop offset="0" stop-color="{INK}" stop-opacity=".78"/>'
        f'<stop offset=".6" stop-color="{INK}" stop-opacity=".45"/><stop offset="1" stop-color="{INK}" stop-opacity="0"/></radialGradient>'
        + glow("gm", MIKU, 150, 300, 320, .55) + glow("gt", TETO, 1130, 300, 320, .55)
        + lin("kg1", [(0, MIKU, 0), (1, MIKU_HI, 1)]) + lin("kg2", [(0, TETO_HI, 1), (1, TETO, 0)])
        + ty_defs
    )
    body = (
        '<g clip-path="url(#card)">'
        f'<rect width="{W}" height="{H}" fill="{INK}"/>'
        f'<image href="{uri}" width="{W}" height="{H}" preserveAspectRatio="xMidYMid slice"/>'
        f'<rect width="480" height="{H}" fill="url(#gm)" opacity=".42"/><rect x="800" width="480" height="{H}" fill="url(#gt)" opacity=".42"/>'
        f'<ellipse cx="{cx}" cy="{num(top + block / 2)}" rx="372" ry="212" fill="url(#scrim)"/>'
        f'<rect y="{H - 170}" width="{W}" height="170" fill="url(#fade)"/>'
        f"{dots}{notes}"
        f'<g class="eq" fill="url(#duo)" opacity=".62">{eq_bars(rng, xs, H, hs, 8)}</g>'
        f'<rect x="{num(kl - 74)}" y="{num(y_kick - 7.5)}" width="74" height="2" rx="1" fill="url(#kg1)"/>'
        f'<rect x="{num(kr)}" y="{num(y_kick - 7.5)}" width="74" height="2" rx="1" fill="url(#kg2)"/>'
        f'<path d="{kick_d}" fill="{SOFT}"/>'
        f"{halo}"
        f'<path d="{name}" fill="url(#ng)"/>'
        f'<g clip-path="url(#nc)"><g transform="skewX(-20)"><rect class="sh" x="{num(cx - tw / 2 - 40)}" y="{num(y1 - ub.cap * s1 - 10)}" '
        f'width="110" height="{num(y2 - y1 + ub.cap * s1 + 20)}" fill="url(#shg)"/></g></g>'
        f'<rect x="{num(px)}" y="{num(y_pill)}" width="{pill_w}" height="{pill_h}" rx="{pill_h / 2}" fill="{INK}" fill-opacity=".8" stroke="url(#duo)" stroke-opacity=".6" stroke-width="1.5"/>'
        f'<path d="M{num(px + 25)} {num(y_pill + 16.5)}l8.5 8.5-8.5 8.5" fill="none" stroke="{MIKU_HI}" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/>'
        f"{ty_body}"
        + vertical_tag("初音ミク", "CV01", 50, 30, MIKU, MIKU_HI)
        + vertical_tag("重音テト", "0401", W - 50, 30, TETO, TETO_HI)
        + "</g>"
        f'<rect x="1.25" y="1.25" width="{W - 2.5}" height="{H - 2.5}" rx="27" fill="none" stroke="url(#duo)" stroke-width="2.5" stroke-opacity=".8"/>'
    )
    write("hero.svg", svg(W, H, HERO_LABEL, css, defs, body))


# o reflexo so passa no fim de cada ciclo, rapido, a 20 quadros por segundo
SHINE_CSS = "@keyframes shine{0%,85%{transform:translateX(0)}100%{transform:translateX(900px)}}.sh{animation:shine 8s steps(24) infinite}"
HERO_LABEL = "Sammy Kunimatsu — Desenvolvedor de Software. Banner com Hatsune Miku e Kasane Teto."


def build_hero_c():
    from PIL import Image
    W, H = WC, 520
    rng = random.Random(3902)

    # junta os dois lados da arte, sem o vao escuro do meio, para os rostos ficarem maiores
    src = Image.open(ART / "hero-source.jpg").convert("RGB")
    lw, rw = round(src.width * 0.40), round(src.width * 0.34)
    strip = Image.new("RGB", (lw + rw, src.height))
    strip.paste(src.crop((0, 0, lw, src.height)), (0, 0))
    strip.paste(src.crop((src.width - rw, 0, src.width, src.height)), (lw, 0))
    ah = W * strip.height / strip.width
    seam = W * lw / (lw + rw)
    uri = data_uri(strip.resize((W * 2, round(ah * 2)), Image.LANCZOS), quality=82)

    cx, tw = W / 2, 420
    ub = UB(900)
    s1 = 100 * tw / width("SAMMY", ub, 100, 2)
    s2 = 100 * tw / width("KUNIMATSU", ub, 100, 1)
    y_kick = 226
    y1 = y_kick + 22 + ub.cap * s1
    y2 = y1 + 15 + ub.cap * s2
    y_pill = y2 + 26
    name = (text_d("SAMMY", ub, s1, cx, y1, "middle", 2 * s1 / 100)[0]
            + text_d("KUNIMATSU", ub, s2, cx, y2, "middle", 1 * s2 / 100)[0])
    halo = name_glow([("SAMMY", s1, 2 * s1 / 100, y1, tw), ("KUNIMATSU", s2, s2 / 100, y2, tw)], cx, 14)
    kick_d, kick_w = text_d("サミー・クニマツ", JP(), 20, cx, y_kick, "middle", 8)
    pill_w, pill_h = 484, 54
    px = cx - pill_w / 2
    ty_css, ty_defs, ty_body = typing(PHRASES, MONO(500), 22.5, px + 52, y_pill + 35, TEXT, TETO_HI)

    n = 34
    pitch = (W - 40) / n
    xs = [20 + pitch * (i + 0.5) for i in range(n)]
    hs = [(14 + 24 * abs(x - cx) / 260) * (0.5 + 0.5 * rng.random()) for x in xs]

    css = EQ_CSS + SHINE_CSS + ty_css
    defs = (
        f'<clipPath id="card"><rect width="{W}" height="{H}" rx="26"/></clipPath>'
        + name_defs(name, cx, tw) + duo(0, W)
        + lin("fade", [(0, INK, 0), (.55, INK, .8), (1, INK, 1)], 0, 0, 150, ah - 20, user=True)
        + lin("seam", [(0, INK, 0), (.5, INK, .96), (1, INK, 0)], seam - 46, seam + 46, user=True)
        + ty_defs
    )
    body = (
        '<g clip-path="url(#card)">'
        f'<rect width="{W}" height="{H}" fill="{INK}"/>'
        f'<image href="{uri}" width="{W}" height="{num(ah)}"/>'
        f'<rect x="{num(seam - 46)}" width="92" height="{num(ah)}" fill="url(#seam)"/>'
        f'<rect y="150" width="{W}" height="{num(ah - 148)}" fill="url(#fade)"/>'
        f'<g class="eq" fill="url(#duo)" opacity=".6">{eq_bars(rng, xs, H, hs, 8)}</g>'
        f'<path d="{kick_d}" fill="{SOFT}"/>'
        f'<rect x="{num(cx - kick_w / 2 - 62)}" y="{y_kick - 8}" width="48" height="2" rx="1" fill="{MIKU_HI}" opacity=".8"/>'
        f'<rect x="{num(cx + kick_w / 2 + 14)}" y="{y_kick - 8}" width="48" height="2" rx="1" fill="{TETO_HI}" opacity=".8"/>'
        f"{halo}"
        f'<path d="{name}" fill="url(#ng)"/>'
        f'<g clip-path="url(#nc)"><g transform="skewX(-20)"><rect class="sh" x="{num(cx - tw / 2 - 20)}" y="{num(y1 - ub.cap * s1 - 10)}" '
        f'width="96" height="{num(y2 - y1 + ub.cap * s1 + 20)}" fill="url(#shg)"/></g></g>'
        f'<rect x="{num(px)}" y="{num(y_pill)}" width="{pill_w}" height="{pill_h}" rx="{pill_h / 2}" fill="{INK}" fill-opacity=".72" stroke="url(#duo)" stroke-opacity=".6" stroke-width="1.5"/>'
        f'<path d="M{num(px + 25)} {num(y_pill + 18)}l9 9-9 9" fill="none" stroke="{MIKU_HI}" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"/>'
        f"{ty_body}</g>"
        f'<rect x="1.25" y="1.25" width="{W - 2.5}" height="{H - 2.5}" rx="25" fill="none" stroke="url(#duo)" stroke-width="2.5" stroke-opacity=".8"/>'
    )
    write("m/hero.svg", svg(W, H, HERO_LABEL, css, defs, body))


# ── 2. cabecalhos de secao ────────────────────────────────────────────────
SECTIONS = [  # numero, arquivo, titulo, subtitulo (pt · en), japones, lado, chibi
    ("01", "about", "SOBRE MIM", "quem está por trás do código · about me", "自己紹介", "miku", "miku-wave"),
    ("02", "now", "TOCANDO AGORA", "no que estou trabalhando · now playing", "制作中", "teto", "teto-laptop"),
    ("03", "projects", "PROJETOS", "para baixar ou clonar · featured projects", "プロジェクト", "miku", "miku-sing"),
    ("04", "stack", "STACK", "o que eu uso de verdade · tech stack", "技術スタック", "teto", "teto-baguette"),
    ("05", "stats", "ESTATÍSTICAS", "atividade e linguagens · activity", "統計", "miku", "miku-laptop"),
]


def header(i, sec, compact):
    no, slug, title, sub, jp, who, art = sec
    accent, hi = ACCENTS[who]
    if compact:
        W, H, top, ph, ch_h, tx = WC, 136, 42, 92, 126, 118
    else:
        W, H, top, ph, ch_h, tx = WD, 134, 36, 96, 130, 150
    uri, ratio = chibi(art, 260 if compact else 190)
    ch_w = ch_h * ratio
    ch_x = W - (14 if compact else 26) - ch_w
    mid = top + ph / 2

    room = ch_x - tx - (10 if compact else 420)
    t_size = fit(title, UB(700), 29 if compact else 36, room, 1.2)
    title_d, title_w = text_d(title, UB(700), t_size, tx, top + (42 if compact else 47), tracking=1.2)
    sub_t = sub.split(" · ")[0] if compact else sub
    sub_size = fit(sub_t, SANS(500), 20 if compact else 21.5, room)
    sub_d, sub_w = text_d(sub_t, SANS(500), sub_size, tx + 1, top + (69 if compact else 76))

    css = BOB_CSS
    defs = (
        f'<clipPath id="p"><rect x="1" y="{top}" width="{W - 2}" height="{ph}" rx="20"/></clipPath>'
        + glow("g", accent, 40, mid, 250 if compact else 330, .34)
        + glow("g2", accent, ch_x + ch_w / 2, top + ph, 170 if compact else 210, .3)
    )
    extra = ""
    if not compact:
        # forma de onda entre o titulo e a etiqueta japonesa, com o trecho "tocado" aceso
        rng = random.Random(100 + i)
        jp_d, jp_w = text_d(jp, JP(), 24, ch_x - 20, top + 57, "end", 2)
        wx0 = tx + max(title_w, sub_w) + 40
        wx1 = ch_x - 20 - jp_w - 34
        nb = max(int((wx1 - wx0) / 8), 0)
        wave, phase = "", rng.uniform(0, 6)
        for k in range(nb):
            a = 0.5 + 0.5 * math.sin(k * 0.33 + phase) * math.sin(k * 0.071 + phase * 2)
            hgt = 5 + 36 * (0.25 + 0.75 * abs(a)) * (0.55 + 0.45 * rng.random())
            wave += f'<rect x="{num(wx0 + k * 8)}" y="{num(mid - hgt / 2)}" width="3.6" height="{num(hgt)}" rx="1.8"/>'
        span = nb * 8                                 # acende uma barra a cada 2 compassos
        css += (f"@keyframes play{{to{{transform:translateX({span}px)}}}}"
                f".play{{animation:play {nb * 2 * TICK:.1f}s -{2 + i * 1.6:.1f}s steps({nb}) infinite}}")
        defs += f'<clipPath id="played"><rect class="play" x="{num(wx0 - span)}" y="{top}" width="{span}" height="{ph}"/></clipPath>'
        extra = (f'<g fill="{accent}" opacity=".3">{wave}</g><g class="mov" fill="{hi}" clip-path="url(#played)">{wave}</g>'
                 f'<circle cx="{num(wx1 + 14)}" cy="{mid}" r="3.5" fill="{hi}"/><path d="{jp_d}" fill="{hi}" opacity=".92"/>')
    body = (
        f'<rect x="1" y="{top}" width="{W - 2}" height="{ph}" rx="20" fill="{PANEL}"/>'
        f'<g clip-path="url(#p)"><rect y="{top}" width="{W}" height="{ph}" fill="url(#g)"/>'
        f'<rect y="{top}" width="{W}" height="{ph}" fill="url(#g2)"/>'
        f'<rect x="1" y="{top}" width="7" height="{ph}" fill="{accent}"/></g>'
        f'<rect x="1" y="{top}" width="{W - 2}" height="{ph}" rx="20" fill="none" stroke="{LINE}" stroke-width="1.5"/>'
        + text("TRACK", MONO(700), 18, 26 if compact else 36, top + (33 if compact else 34), hi, tracking=2 if compact else 4)
        + text(no, UB(900), 36 if compact else 40, 25 if compact else 34, top + (72 if compact else 77), accent)
        + f'<rect x="{tx - 18 if compact else tx - 22}" y="{top + 18}" width="1.5" height="{ph - 36}" fill="{LINE}"/>'
        f'<path d="{title_d}" fill="{TEXT}"/><path d="{sub_d}" fill="{MUTED}"/>'
        + extra
        + f'<g class="bob"><image href="{uri}" x="{num(ch_x)}" y="{num(top + ph - ch_h + 2)}" width="{num(ch_w)}" height="{ch_h}"/></g>'
    )
    write(f"{'m/' if compact else ''}header-{slug}.svg", svg(W, H, f"Track {no} — {title.capitalize()}", css, defs, body))


def build_headers():
    for i, sec in enumerate(SECTIONS):
        header(i, sec, False)
        header(i, sec, True)


# ── 3. chips (stack e links) ──────────────────────────────────────────────
TERMINAL_D = "M3 4h18a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zm3.3 4.3L5 9.6 7.6 12 5 14.4l1.3 1.3L10 12zM11 14.5v1.8h6v-1.8z"
FOLDER_D = "M2 5a2 2 0 0 1 2-2h5.2l2.4 2.6H20a2 2 0 0 1 2 2V19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2zm2 4.4V19h16V9.4z"
DOWNLOAD_D = "M10.6 3h2.8v9.2l3.3-3.3 2 2L12 17.6 5.3 10.9l2-2 3.3 3.3zM4 18.4h16V21H4z"

# (arquivo, rotulo, icone do simple-icons ou path, estilo)
# estilos: link-* = botao cheio · dia = uso direto · uso = tambem uso · estudo = estudando · util = ferramentas
CHIPS = [
    ("link-inputrix", "Baixar o Inputrix", DOWNLOAD_D, "link-miku"),
    ("link-repos", "Repositórios", FOLDER_D, "link-teto"),
    ("link-discord", "Discord", "discord", "link-teto"),       # pronto para quando houver um link de verdade
    ("typescript", "TypeScript", "typescript", "dia"),
    ("nodejs", "Node.js", "nodedotjs", "dia"),
    ("react", "React", "react", "dia"),
    ("nextjs", "Next.js", "nextdotjs", "dia"),
    ("mongodb", "MongoDB", "mongodb", "dia"),
    ("discordjs", "Discord.js", "discord", "dia"),
    ("csharp", "C#", "csharp", "dia"),
    ("unity", "Unity", "unity", "dia"),
    ("javascript", "JavaScript", "javascript", "uso"),
    ("python", "Python", "python", "uso"),
    ("lua", "Lua", "lua", "uso"),
    ("tailwind", "Tailwind CSS", "tailwindcss", "uso"),
    ("electron", "Electron", "electron", "uso"),
    ("java", "Java", "openjdk", "uso"),
    ("flutter", "Flutter", "flutter", "uso"),
    ("supabase", "Supabase", "supabase", "uso"),
    ("blender", "Blender", "blender", "uso"),
    ("kotlin", "Kotlin", "kotlin", "estudo"),
    ("react-native", "React Native", "react", "estudo"),
    ("git", "Git", "git", "util"),
    ("vscode", "VS Code", "visualstudiocode", "util"),
    ("antigravity", "Antigravity", "google", "util"),
    ("opencode", "OpenCode", TERMINAL_D, "util"),
]


def build_chips():
    H = 56
    for file, label, icon, style in CHIPS:
        d = icon if icon.startswith("M") else icon_d(icon)
        solid = style.startswith("link-")
        lab_d, lw = text_d(label, UB(600 if solid else 500), 18.5, 56, 35.5, tracking=0.4)
        W = math.ceil(56 + lw + 24)
        box = f'x="1" y="1" width="{W - 2}" height="{H - 2}" rx="16"'
        defs, ic, tx = "", TEXT, TEXT
        if solid:
            accent, hi = ACCENTS[style[5:]]
            miku = style.endswith("miku")
            defs = lin("b", [(0, hi if miku else accent, 1), (1, accent if miku else "#B92745", 1)], y2=1)
            shell = f'<rect {box} fill="url(#b)"/>'
            ic = tx = INK if miku else "#FFFFFF"
        elif style == "dia":
            shell = f'<rect {box} fill="{PANEL}"/><rect {box} fill="{MIKU}" fill-opacity=".2" stroke="{MIKU}" stroke-width="2"/>'
            ic = MIKU_HI
        elif style == "uso":
            shell = f'<rect {box} fill="{PANEL}" stroke="{TETO}" stroke-opacity=".6" stroke-width="1.5"/>'
            ic = TETO_HI
        elif style == "estudo":
            shell = f'<rect {box} fill="{PANEL}" stroke="{MUTED}" stroke-width="1.5" stroke-dasharray="6 5"/>'
            ic, tx = MUTED, SOFT
        else:
            shell = f'<rect {box} fill="{PANEL}" stroke="{LINE}" stroke-width="1.5"/>'
            ic = SOFT
        write(f"chips/{file}.svg", svg(W, H, label, "", defs, (
            shell + f'<path d="{d}" fill="{ic}" transform="translate(20 16)"/><path d="{lab_d}" fill="{tx}"/>')))


# ── 4. cards de projeto ───────────────────────────────────────────────────
CARDS = [
    dict(file="terrachan", who="miku", now=True, kicker="EM DESENVOLVIMENTO", title="TerraChan", visual="shot-terrachan",
         text="Bot de Discord com painel na web: moderação, automações, tickets e economia em uma única central.",
         tags=["TypeScript", "Discord.js", "Next.js", "MongoDB"]),
    dict(file="backrooms", who="teto", now=True, kicker="EM DESENVOLVIMENTO", title="Backrooms", visual="corridor",
         text="Terror cooperativo em LAN para até 6 pessoas, na Unity 6 com HDRP e ray tracing. São cinco níveis, com cenários inspirados em um clipe da Teto.",
         tags=["C#", "Unity 6", "HDRP", "Blender"]),
    dict(file="inputrix", who="miku", now=False, kicker="APP PARA WINDOWS", title="Inputrix", visual="shot-inputrix",
         text="Automação de teclado e mouse em baixo nível: emula sinais reais de hardware, que os jogos não ignoram.",
         tags=["Electron", "TypeScript", "Python", "Win32"]),
    dict(file="bot-template", who="teto", now=False, kicker="TEMPLATE PARA CLONAR", title="Bot Template v14", visual="code",
         text="Base pronta de bot para Discord.js v14, com MongoDB e sistema de idiomas em português, inglês e espanhol.",
         tags=["TypeScript", "Discord.js", "MongoDB", "i18n"]),
]

# trecho real de src/index.ts do Template-Discord-Bot-v14
CODE = [
    [("client.", TEXT), ("login", MIKU_HI), ("(process.env.", TEXT), ("BOT_TOKEN", TETO_HI), (");", TEXT)],
    [],
    [("client.", TEXT), ("on", MIKU_HI), ("(", TEXT), ('"ready"', "#F5C97A"), (", ", TEXT), ("async", TETO_HI), ("() => {", TEXT)],
    [("  i18n.", TEXT), ("setLocale", MIKU_HI), ("(language);", TEXT)],
    [("  ", TEXT), ("await", TETO_HI), (" moduleController", MIKU_HI), ("(client);", TEXT)],
    [("});", TEXT)],
]


def draw_code(x, y, w, h):
    out = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#0A0E16"/><rect x="{x}" y="{y}" width="{w}" height="42" fill="#151C29"/>'
    out += "".join(f'<circle cx="{x + 24 + i * 20}" cy="{y + 21}" r="5.5" fill="{c}"/>' for i, c in enumerate(["#F2607A", "#F5C97A", "#39C5BB"]))
    out += text("src/index.ts", MONO(500), 18, x + 96, y + 27, MUTED)
    cw = width("0", MONO(500), 19)
    for i, line in enumerate(CODE):
        ly = y + 73 + i * 28
        out += text(str(i + 1), MONO(500), 19, x + 34, ly, "#4A5872", "middle")
        col = 0
        for t, c in line:
            if t.strip():
                out += text(t, MONO(500), 19, x + 58 + col * cw, ly, c)
            col += len(t)
    return "", out, ""


def draw_corridor(x, y, w, h, vw, vh):
    """Corredor sem fim em perspectiva, visto por uma filmadora (ilustracao propria)."""
    vx, vy = x + vw * .56, y + vh * .47
    corners = dict(tl=(x, y), tr=(x + w, y), bl=(x, y + h), br=(x + w, y + h))

    def P(c, t):
        cx, cy = corners[c]
        return cx + (vx - cx) * t, cy + (vy - cy) * t

    def mix(a, b, k):
        return a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k

    def poly(pts, fill, extra=""):
        return f'<path d="M{"L".join(f"{num(px)} {num(py)}" for px, py in pts)}Z" fill="{fill}"{extra}/>'

    def shade(rgb, k):
        return "#" + "".join(f"{max(0, min(255, round(c * k))):02X}" for c in rgb)

    n = 18
    ts = [1 - 1 / (1 + .5 * i) for i in range(n + 1)]
    out = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#050308"/>'
    lamps = ""
    for i in range(n):
        a, b = ts[i], ts[i + 1]
        k = 1.12 / (1 + .3 * i) * max(0, 1 - i / n) ** .5
        k *= 1 if i % 2 else .8                       # cada lampada ilumina o seu trecho
        out += poly([P("tl", a), P("tr", a), P("tr", b), P("tl", b)], shade((64, 24, 38), k))
        out += poly([P("bl", a), P("br", a), P("br", b), P("bl", b)], shade((46, 15, 26), k))
        out += poly([P("tl", a), P("tl", b), P("bl", b), P("bl", a)], shade((122, 40, 62), k))
        out += poly([P("tr", a), P("tr", b), P("br", b), P("br", a)], shade((104, 33, 53), k))
        if i % 2:
            a2, b2 = a + (b - a) * .2, a + (b - a) * .8
            q = [mix(P("tl", a2), P("tr", a2), .4), mix(P("tl", a2), P("tr", a2), .6),
                 mix(P("tl", b2), P("tr", b2), .6), mix(P("tl", b2), P("tr", b2), .4)]
            flick = ' class="flk"' if i == 3 else f' opacity="{num(max(.1, 1 - i / n))}"'
            lx, ly = mix(q[0], q[2], .5)
            lamps += (f'<g{flick}><ellipse cx="{num(lx)}" cy="{num(ly)}" rx="{num(150 / (1 + .55 * i))}" ry="{num(74 / (1 + .55 * i))}" fill="url(#lamp)"/>'
                      + poly(q, "#FFE9EE") + "</g>")
        if i in (1, 4, 7):                            # portas a esquerda
            a2, b2 = a + (b - a) * .2, a + (b - a) * .8
            out += poly([mix(P("tl", a2), P("bl", a2), .24), mix(P("tl", b2), P("bl", b2), .24), P("bl", b2), P("bl", a2)], "#07040A",
                        f' stroke="{TETO}" stroke-opacity=".5" stroke-width="1.5"')
        if i in (2, 5, 9):                            # portas a direita
            a2, b2 = a + (b - a) * .2, a + (b - a) * .8
            out += poly([mix(P("tr", a2), P("br", a2), .24), mix(P("tr", b2), P("br", b2), .24), P("br", b2), P("br", a2)], "#07040A",
                        f' stroke="{TETO}" stroke-opacity=".5" stroke-width="1.5"')
    end = ts[-1]
    out += poly([P("tl", end), P("tr", end), P("br", end), P("bl", end)], "#030205")
    out += (f'<g class="eyes" fill="#FF5470"><circle cx="{num(vx - 5)}" cy="{num(vy + 3)}" r="1.9"/><circle cx="{num(vx + 5)}" cy="{num(vy + 3)}" r="1.9"/></g>')
    out += lamps
    out += f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="url(#vig)"/>'
    # visor da filmadora
    m, s = 20, 26
    hud = "".join(f'<path d="M{num(px)} {num(py + sy * s)}V{num(py)}H{num(px + sx * s)}"/>' for px, py, sx, sy in
                  [(x + m, y + m, 1, 1), (x + vw - m, y + m, -1, 1), (x + m, y + vh - m, 1, -1)])
    out += f'<g fill="none" stroke="#fff" stroke-opacity=".7" stroke-width="2">{hud}</g>'
    out += f'<circle class="rec" cx="{x + m + 24}" cy="{y + m + 25}" r="6.5" fill="{TETO}"/>' + text("REC", MONO(700), 20, x + m + 38, y + m + 32, "#fff", tracking=1.5)
    defs = (f'<radialGradient id="lamp"><stop offset="0" stop-color="#FFD5DE" stop-opacity=".62"/><stop offset="1" stop-color="#FF8AA2" stop-opacity="0"/></radialGradient>'
            f'<radialGradient id="vig" gradientUnits="userSpaceOnUse" cx="{num(vx)}" cy="{num(vy)}" r="{num(vw * .66)}"><stop offset=".45" stop-color="#050308" stop-opacity="0"/>'
            f'<stop offset="1" stop-color="#050308" stop-opacity=".62"/></radialGradient>')
    css = ("@keyframes flk{0%,44%,50%,55%{opacity:1}42%,53%{opacity:.12}47%{opacity:.6}}.flk{animation:flk 6s step-end infinite}"
           "@keyframes rec{0%{opacity:1}55%{opacity:.15}}.rec{animation:rec 1.4s step-end infinite}"
           "@keyframes eyes{0%,66%,74%{opacity:0}60%,67%{opacity:.95}}.eyes{animation:eyes 9s step-end infinite}")
    return defs, out, css


def draw_shot(name, x, y, w, h):
    from PIL import Image
    im = Image.open(ART / f"{name}.webp").convert("RGB")
    return "", (f'<image href="{data_uri(im, quality=80)}" x="{x}" y="{y}" width="{w}" height="{h}" '
                f'preserveAspectRatio="xMinYMin slice"/>'), ""


def button(label, right, bottom, accent, hi):
    """Botao cheio no canto da imagem, para os cards que abrem um link."""
    size, h = 19, 46
    w = width(label, SANS(700), size) + 66
    x, y = right - w, bottom - h
    fg = INK if accent == MIKU else "#FFFFFF"
    return (f'<rect x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{h}" rx="{h / 2}" fill="{hi if accent == MIKU else accent}"/>'
            + text(label, SANS(700), size, x + 22, y + 29.5, fg)
            + f'<path d="M{num(x + w - 34)} {num(y + 29)}l11-11m-9 0h9v9" fill="none" stroke="{fg}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>')


def card(p, compact):
    accent, hi = ACCENTS[p["who"]]
    rng = random.Random(p["file"])
    if compact:
        W, x0, room = WC, 26, WC - 52
        vx, vy, vw, vh, seen_w, seen_h = 0, 0, 560, 262, 560, 262
        y_kick, t_size, b_size, lh = 304, 38, 22, 31
    else:
        W, x0, room = WD, 44, 620
        vx, vy, vw, vh, seen_w, seen_h = 716, 36, 610, 290, 564, 268
        y_kick, t_size, b_size, lh = 62, 42, 22.5, 32
    lines = wrap(p["text"], SANS(500), b_size, room)
    y_title = y_kick + (50 if compact else 54)
    y_text = y_title + (42 if compact else 44)
    y_tags = y_text + (len(lines) - 1) * lh + (24 if compact else 26)
    H = y_tags + 38 + (28 if compact else 34)
    if not compact:                                   # mesma altura para todos, com o texto centralizado
        dy = (304 - H) / 2
        y_kick, y_title, y_text, y_tags, H = y_kick + dy, y_title + dy, y_text + dy, y_tags + dy, 304

    if p["visual"] == "corridor":
        v_defs, v_body, v_css = draw_corridor(vx, vy, vw, vh, seen_w, seen_h)
    elif p["visual"] == "code":
        v_defs, v_body, v_css = draw_code(vx, vy, vw, vh)
    else:
        v_defs, v_body, v_css = draw_shot(p["visual"], vx, vy, vw, vh)

    if p["now"]:                                      # "tocando": mini equalizador; senao, um play
        lead = f'<g class="eq" fill="{hi}">{eq_bars(rng, [x0 + 3 + k * 8 for k in range(4)], y_kick, [17, 12, 18, 14], 5)}</g>'
        d, w = text_d(p["kicker"], MONO(700), 18.5, x0 + 42, y_kick, tracking=1.4)
        lx = x0 + 42 + w + 20                         # cadeado: projeto de codigo fechado
        lead += (f'<path d="{d}" fill="{hi}"/><rect x="{num(lx)}" y="{num(y_kick - 9)}" width="14" height="11" rx="2.4" fill="{MUTED}"/>'
                 f'<path d="M{num(lx + 3.2)} {num(y_kick - 9)}v-3a3.8 3.8 0 0 1 7.6 0v3" fill="none" stroke="{MUTED}" stroke-width="2.2"/>'
                 + text("CÓDIGO FECHADO", MONO(700), 18.5, lx + 22, y_kick, MUTED, tracking=1.4))
    else:
        lead = (f'<path d="M{x0 + 2} {num(y_kick - 16)}l17 9-17 9z" fill="{hi}" stroke="{hi}" stroke-width="2" stroke-linejoin="round"/>'
                + text(p["kicker"], MONO(700), 18.5, x0 + 34, y_kick, hi, tracking=1.4))
    tags, x = "", x0
    for t in p["tags"]:
        d, w = text_d(t, SANS(600), 19, x + 15, y_tags + 25.5)
        tags += (f'<rect x="{num(x)}" y="{num(y_tags)}" width="{num(w + 30)}" height="38" rx="19" fill="{accent}" fill-opacity=".14" '
                 f'stroke="{accent}" stroke-opacity=".55" stroke-width="1.3"/><path d="{d}" fill="{hi}"/>')
        x += w + 30 + 9
    assert x - 9 <= x0 + room + 24, f"etiquetas largas demais em {p['file']}"

    defs = panel_clip(W, H) + v_defs + glow("g", accent, x0, y_title, 520 if not compact else 420, .2)
    css = (EQ_CSS if p["now"] else "") + v_css
    if compact:
        defs += lin("vf", [(0, PANEL, 0), (1, PANEL, 1)], 0, 0, vh - 84, vh, user=True)
        window = f'<g clip-path="url(#p)">{v_body}<rect y="{vh - 84}" width="{W}" height="86" fill="url(#vf)"/></g>'
        badge = "" if p["now"] else button("Ver no GitHub", W - 22, vh - 4, accent, hi)
    else:
        defs += f'<clipPath id="v"><rect x="{vx}" y="{vy}" width="{vw}" height="{vh}" rx="16"/></clipPath>'
        halo = "".join(f'<rect x="{vx}" y="{vy}" width="{vw}" height="{vh}" rx="16" fill="none" stroke="#000" stroke-opacity="{o}" stroke-width="{s}"/>'
                       for s, o in ((30, .07), (18, .1), (8, .16)))
        if not p["now"]:                              # escurece a base da imagem para o botao respirar
            defs += lin("vf", [(0, INK, 0), (1, INK, .9)], 0, 0, H - 120, H, user=True)
            v_body += f'<rect x="{vx}" y="{H - 120}" width="{vw}" height="120" fill="url(#vf)"/>'
        window = (f'<g clip-path="url(#p)">{halo}<g clip-path="url(#v)">{v_body}</g>'
                  f'<rect x="{vx}" y="{vy}" width="{vw}" height="{vh}" rx="16" fill="none" stroke="#fff" stroke-opacity=".2" stroke-width="1.5"/></g>')
        badge = "" if p["now"] else button("Ver no GitHub", W - 26, H - 24, accent, hi)
    body = (
        panel(W, H, ["g"]) + window
        + f'<rect x="1" y="1" width="{W - 2}" height="{num(H - 2)}" rx="24" fill="none" stroke="{LINE}" stroke-width="1.5"/>'
        + lead
        + text(p["title"], UB(800), fit(p["title"], UB(800), t_size, room, .4), x0 - 1, y_title, TEXT, tracking=.4)
        + "".join(text(line, SANS(500), b_size, x0, y_text + k * lh, SOFT) for k, line in enumerate(lines))
        + tags + badge
    )
    write(f"{'m/' if compact else ''}card-{p['file']}.svg", svg(W, H, f"{p['title']} — {p['text']}", css, defs, body))


def build_cards():
    for p in CARDS:
        card(p, False)
        card(p, True)


# ── 5. contribuicoes (equalizador) ────────────────────────────────────────
MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
QUERY = ("query($login:String!){user(login:$login){contributionsCollection{contributionCalendar{"
         "totalContributions weeks{contributionDays{date contributionCount}}}}}}")


def fetch_calendar():
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        token = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": QUERY, "variables": {"login": LOGIN}}).encode(),
        headers={"Authorization": f"bearer {token}", "User-Agent": "profile-readme-build"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.load(r)
    if "errors" in data:
        raise RuntimeError(data["errors"])
    return data["data"]["user"]["contributionsCollection"]["contributionCalendar"]


def contributions(cal, compact):
    weeks = [(w["contributionDays"][0]["date"], sum(d["contributionCount"] for d in w["contributionDays"]))
             for w in cal["weeks"]]
    total = cal["totalContributions"]
    year = [v for _, v in weeks]
    if compact:
        W, H, pad, base, maxh, shown = WC, 408, 28, 350, 130, weeks[-26:]
    else:
        W, H, pad, base, maxh, shown = WD, 404, 44, 344, 172, weeks
    vals = [v for _, v in shown]
    peak = max(vals) or 1
    best = vals.index(max(vals))
    n = len(shown)
    pitch = (W - 2 * pad) / n
    bw = min(pitch * 0.64, 15)

    bars, caps, labels, last_month = "", "", "", None
    for i, (start, v) in enumerate(shown):
        cx = pad + pitch * (i + 0.5)
        h = max(4, maxh * v / peak)                   # escala linear, a partir do zero
        bars += (f'<rect x="{num(cx - bw / 2)}" y="{num(base - h)}" width="{num(bw)}" height="{num(h)}" rx="{num(min(4, h / 2))}"'
                 + ("" if v else ' opacity=".28"') + "/>")
        if h >= 12:
            caps += (f'<rect x="{num(cx - bw / 2)}" y="{num(base - h - 9)}" width="{num(bw)}" height="3.5" rx="1.7" '
                     f'style="animation-delay:-{(n - i) % 36 * TICK:.1f}s"/>')
        _, m, d = (int(q) for q in start.split("-"))
        if m != last_month and d <= 7:
            labels += text(MONTHS[m - 1], SANS(500), 18.5, cx - bw / 2, base + 32, MUTED)
            last_month = m

    cells = [(str(total), "contribuições no ano" if not compact else "no ano", "url(#duo)"),
             (str(max(year)), "melhor semana", MIKU_HI),
             (f"{sum(1 for v in year if v)}/{len(year)}", "semanas ativas", TETO_HI)]
    stats = ""
    if compact:
        for x, (value, label, color) in zip((pad, 196, 386), cells):
            stats += text(value, UB(800), 32, x, 146, color) + text(label, SANS(500), 19, x + 1, 173, MUTED)
        head = (text("CONTRIBUIÇÕES", UB(700), 26, pad, 56, TEXT, tracking=1.2)
                + text("gráfico: uma barra por semana, últimas 26", SANS(500), 20, pad, 87, MUTED))
    else:
        sx = W - pad
        for value, label, color in reversed(cells):
            sx -= max(width(value, UB(800), 36), width(label, SANS(500), 20))
            stats += text(value, UB(800), 36, sx, 78, color) + text(label, SANS(500), 20, sx + 1, 108, MUTED)
            sx -= 48
        head = (text("CONTRIBUIÇÕES", UB(700), 28, pad, 74, TEXT, tracking=1.2)
                + text("uma barra por semana, no último ano", SANS(500), 21, pad, 107, MUTED))

    css = keyframes("cap", "transform:translateY($px)", [0, -1, -3.5, -6, -7]) + ".c rect{animation:cap 1.6s steps(4) infinite alternate}"
    defs = (panel_clip(W, H) + duo(pad, W - pad)
            + lin("duohi", [(0, MIKU_HI, 1), (.5, "#FFFFFF", 1), (1, TETO_HI, 1)], pad, W - pad, user=True)
            + glow("gm", MIKU, 0, H, W * .42, .2) + glow("gt", TETO, W, H, W * .42, .22))
    body = (
        panel(W, H, ["gm", "gt"]) + head + stats
        + f'<rect x="{pad}" y="{base}" width="{W - 2 * pad}" height="1.5" fill="{LINE}"/>'
        f'<g fill="url(#duo)">{bars}</g><g class="c" fill="url(#duohi)">{caps}</g>'
        + text(str(vals[best]), SANS(700), 20, pad + pitch * (best + 0.5), base - maxh - 20, TEXT, "middle")
        + labels
    )
    write(f"{'m/' if compact else ''}contributions.svg", svg(
        W, H, f"Contribuições no GitHub: {total} no último ano, melhor semana com {max(year)}, "
              f"{sum(1 for v in year if v)} de {len(year)} semanas ativas.", css, defs, body))


def build_stats():
    cal = fetch_calendar()
    contributions(cal, False)
    contributions(cal, True)


# ── 6. linguagens (medidor de nivel) ──────────────────────────────────────
def languages(data, compact):
    rows = data["linguagens"]                         # [nome, % inteira]; soma 100 com "Outras"
    y_, m_ = data["medido_em"].split("-")
    when = f"{MONTHS[int(m_) - 1]}/{y_}"
    note = "Outras: " + ", ".join(data["outras"])
    if compact:
        W, pad, y0, step, bh = WC, 28, 132, 62, 16
        mx, period = pad, (W - 2 * pad) / 100
    else:
        W, pad, y0, step, bh = WD, 44, 140, 46, 20
        mx, period = 232, 9.2
    H = y0 + len(rows) * step + (36 if compact else 46)

    lit = body = ""
    for i, (name, pct) in enumerate(rows):
        other = name == "Outras"
        y = y0 + i * step
        by = y + 14 if compact else y
        body += text(name, SANS(600), 22, pad, y + (4 if compact else 17), TEXT if not other else MUTED)
        body += text(f"{pct}%", UB(700), 21 if compact else 22, W - pad, y + (4 if compact else 18), TEXT if not other else MUTED, "end")
        body += f'<rect x="{num(mx)}" y="{by}" width="{num(period * 100)}" height="{bh}" fill="url(#off)"/>'
        lit += f'<rect x="{num(mx)}" y="{by}" width="{num(period * pct)}" height="{bh}" fill="url(#{"mut" if other else "on"})"/>'
        if not other:
            lit += (f'<rect class="tip" x="{num(mx + period * (pct - 1))}" y="{by}" width="{num(period * .7)}" height="{bh}" rx="1.5" '
                    f'fill="#fff" style="animation-delay:-{i * .4:.1f}s"/>')
    # um segmento = 1%
    pats = "".join(f'<pattern id="{k}" patternUnits="userSpaceOnUse" x="{num(mx)}" y="{y0 + (14 if compact else 0)}" width="{period:.3f}" height="{step}">'
                   f'<rect width="{period * .7:.2f}" height="{bh}" rx="1.5" fill="{c}" fill-opacity="{a}"/></pattern>'
                   for k, c, a in (("on", MIKU, 1), ("mut", MUTED, .8), ("off", "#8FA3BF", .13)))
    sub = f"peso no código dos meus repositórios, sem forks · {when}"
    css = keyframes("tip", "opacity:$", [.2, .95]) + ".tip{animation:tip 1s steps(5) infinite alternate}"
    defs = panel_clip(W, H) + pats + glow("gm", MIKU, 0, 0, W * .5, .16) + glow("gt", TETO, W, H, W * .4, .16)
    head = (text("LINGUAGENS", UB(700), 26 if compact else 28, pad, 56 if compact else 74, TEXT, tracking=1.2)
            + text(sub, SANS(500), fit(sub, SANS(500), 20 if compact else 21, W - 2 * pad), pad, 87 if compact else 107, MUTED))
    foot = text(note, SANS(500), 18.5 if compact else 19, pad if compact else mx, H - 26, MUTED)
    listing = ", ".join(f"{n} {p}%" for n, p in rows)
    write(f"{'m/' if compact else ''}languages.svg",
          svg(W, H, f"Linguagens que mais uso, por volume de código: {listing}.", css, defs, panel(W, H, ["gm", "gt"]) + head + body + lit + foot))


def build_langs():
    data = json.loads((ROOT / "tools" / "languages.json").read_text(encoding="utf-8"))
    languages(data, False)
    languages(data, True)


# ── 7. rodape ─────────────────────────────────────────────────────────────
def footer(compact):
    W, H = (WC, 326) if compact else (WD, 256)
    cx = W / 2
    ch = 166 if compact else 200
    miku, mr = chibi("miku-wave", 340 if compact else 280)
    teto, tr = chibi("teto-baguette", 340 if compact else 280)
    edge = 18 if compact else 56

    def wave(amp, length, y, phase=0.0):
        pts, x = [], -length
        while x <= W + length:
            pts.append(f"{num(x)} {num(y + amp * math.sin((x / length) * 2 * math.pi + phase))}")
            x += length / 16
        return "M" + "L".join(pts)

    css = BOB_CSS + "@keyframes slide{to{transform:translateX(-320px)}}.w1{animation:slide 16s steps(160) infinite}"
    defs = (panel_clip(W, H, 26) + duo(0, W)
            + glow("gm", MIKU, 90 if compact else 150, H, 290 if compact else 400, .4)
            + glow("gt", TETO, W - (90 if compact else 150), H, 290 if compact else 400, .4))
    if compact:
        words = (text("またね！", JP(), 20, cx, 50, SOFT, "middle", 7)
                 + text("“Aprender é um", UB(600), 28, cx, 94, "url(#duo)", "middle", .4)
                 + text("processo contínuo.”", UB(600), 28, cx, 131, "url(#duo)", "middle", .4)
                 + text("obrigado", SANS(500), 21, cx, 222, SOFT, "middle") + text("pela visita ♪", SANS(500), 21, cx, 248, SOFT, "middle"))
    else:
        words = (text("またね！", JP(), 22, cx, 62, SOFT, "middle", 8)
                 + text("“Aprender é um processo contínuo.”", UB(600), 31, cx, 115, "url(#duo)", "middle", .4)
                 + text("obrigado pela visita ♪ thanks for stopping by", SANS(500), 22, cx, 156, SOFT, "middle", .2))
    body = (
        f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="26" fill="{INK}"/>'
        f'<g clip-path="url(#p)"><rect width="{W}" height="{H}" fill="url(#gm)"/><rect width="{W}" height="{H}" fill="url(#gt)"/>'
        f'<path class="w1" d="{wave(15, 320, H - 52)}" fill="none" stroke="url(#duo)" stroke-width="2.5" opacity=".55"/>'
        f'<g class="bob"><image href="{miku}" x="{edge}" y="{H - ch - 14}" width="{num(ch * mr)}" height="{ch}"/></g>'
        f'<g class="bob" style="animation-delay:-1s"><image href="{teto}" x="{num(W - edge - ch * tr)}" y="{H - ch - 14}" width="{num(ch * tr)}" height="{ch}"/></g>'
        "</g>" + words
        + f'<rect x="1.25" y="1.25" width="{W - 2.5}" height="{H - 2.5}" rx="25" fill="none" stroke="url(#duo)" stroke-width="2" stroke-opacity=".7"/>'
    )
    write(f"{'m/' if compact else ''}footer.svg", svg(W, H, "Aprender é um processo contínuo. Obrigado pela visita!", css, defs, body))


def build_hero():
    build_hero_d()
    build_hero_c()


def build_footer():
    footer(False)
    footer(True)


BUILDERS = {"hero": build_hero, "headers": build_headers, "chips": build_chips, "cards": build_cards,
            "stats": build_stats, "langs": build_langs, "footer": build_footer}

if __name__ == "__main__":
    for target in sys.argv[1:] or list(BUILDERS):
        print(f"[{target}]")
        BUILDERS[target]()
