#!/usr/bin/env python3
"""Gera os SVGs animados do perfil (tema Hatsune Miku x Kasane Teto).

    python tools/build.py          # gera tudo em Assets/svg/
    python tools/build.py stats    # so o painel de contribuicoes (usado pelo GitHub Actions)

Como funciona
- Todo texto vira <path> (fontTools), entao nenhum SVG depende de fonte instalada.
- As artes (Assets/art/) entram embutidas em base64 dentro do SVG, com as
  animacoes (equalizador, digitacao, particulas) desenhadas por cima em CSS/SMIL.
- As fontes (OFL, Google Fonts) sao baixadas para tools/.cache/fonts na 1a execucao.

Dependencias: fonttools (sempre) e pillow (tudo menos `stats`).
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
from datetime import date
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

# ── paleta ────────────────────────────────────────────────────────────────
INK = "#080B12"        # fundo dos banners
PANEL = "#10151F"      # fundo dos paineis
PANEL_HI = "#161D2A"
LINE = "#232C3D"       # bordas
TEXT = "#F1F7F8"
SOFT = "#B7C3D2"
MUTED = "#8494A9"
MIKU, MIKU_HI, MIKU_DEEP = "#39C5BB", "#8AF2E8", "#0E5F5A"
TETO, TETO_HI, TETO_DEEP = "#E8415F", "#FF96AB", "#7A1830"
ACCENTS = {"miku": (MIKU, MIKU_HI, MIKU_DEEP), "teto": (TETO, TETO_HI, TETO_DEEP)}

GFONTS = "https://github.com/google/fonts/raw/main/ofl/"
FONT_SOURCES = {
    "Unbounded.ttf": GFONTS + "unbounded/Unbounded%5Bwght%5D.ttf",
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
                instancer.instantiateVariableFont(TTFont(src), {"wght": wght}).save(inst)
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


def UB(w=700): return face("Unbounded.ttf", w)
def MONO(w=500): return face("JetBrainsMono.ttf", w)
def JP(): return face("DelaGothicOne.ttf")


def layout(text: str, f: Face, size: float, tracking: float = 0):
    """Posiciona os glifos; cai para outra fonte quando o glifo nao existe."""
    out, x = [], 0.0
    for ch in text:
        ff = f if f.has(ch) else next((c for c in (JP(), MONO(), UB()) if c.has(ch)), None)
        if ff is None:
            raise KeyError(f"nenhuma fonte tem o glifo {ch!r}")
        g = ff.cmap[ord(ch)]
        out.append((ff, g, x))
        x += ff.hmtx[g][0] * size / ff.upm + tracking
    return out, (x - tracking if text else 0.0)


def text_d(text, f, size, x=0.0, y=0.0, anchor="start", tracking=0.0):
    """Texto -> (path d, largura)."""
    glyphs, w = layout(text, f, size, tracking)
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


def data_uri(im, fmt="WEBP", **kw) -> str:
    buf = io.BytesIO()
    im.save(buf, fmt, **kw)
    return f"data:image/{fmt.lower()};base64," + base64.b64encode(buf.getvalue()).decode()


def chibi(name: str, px: int):
    """(data URI, proporcao largura/altura) de um chibi, reduzido para `px` de altura."""
    from PIL import Image
    im = Image.open(ART / f"chibi-{name}.webp").convert("RGBA")
    ratio = im.width / im.height
    im = im.resize((round(px * ratio), px), Image.LANCZOS)
    return data_uri(im, quality=88, method=6), ratio


def icon_d(slug: str) -> str:
    svg = fetch(SIMPLE_ICONS.format(slug=slug), ICONS / f"{slug}.svg").read_text(encoding="utf-8")
    return re.search(r'<path d="([^"]+)"', svg).group(1)


REDUCED = "@media (prefers-reduced-motion:reduce){*{animation:none!important}}"


def svg(w, h, label, css, defs, body) -> str:
    label = html.escape(label, quote=True)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'role="img" aria-label="{label}">\n<title>{label}</title>\n'
        f"<style>{css}{REDUCED}</style>\n<defs>{defs}</defs>\n{body}\n</svg>\n"
    )


def write(name: str, content: str):
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    print(f"  {path.relative_to(ROOT).as_posix():38s} {path.stat().st_size / 1024:7.1f} KB")


EQ_CSS = (
    ".eq rect{transform-box:fill-box;transform-origin:50% 100%}"
    "@keyframes eqa{0%{transform:scaleY(.2)}50%{transform:scaleY(.8)}100%{transform:scaleY(1)}}"
    "@keyframes eqb{0%{transform:scaleY(.4)}40%{transform:scaleY(1)}100%{transform:scaleY(.22)}}"
    "@keyframes eqc{0%{transform:scaleY(.14)}60%{transform:scaleY(.55)}100%{transform:scaleY(.92)}}"
)


def eq_bars(rng, xs, base_y, heights, bw, rx=None, speed=1.0):
    rx = bw / 2.6 if rx is None else rx
    out = []
    for cx, h in zip(xs, heights):
        dur = (0.65 + rng.random() * 0.95) / speed
        out.append(
            f'<rect x="{num(cx - bw / 2)}" y="{num(base_y - h)}" width="{num(bw)}" height="{num(h)}" rx="{num(rx)}" '
            f'style="animation:eq{rng.choice("abc")} {dur:.2f}s {-rng.random() * 2:.2f}s ease-in-out infinite alternate"/>'
        )
    return "".join(out)


# ── 1. banner principal ───────────────────────────────────────────────────
PHRASES = [
    "Desenvolvedor de Software",
    "Bots de Discord · Web · Mobile",
    "TypeScript · Node.js · MongoDB",
    "Miku & Teto no fone de ouvido",
]


def typing(phrases, f, size, x0, y, fill, cursor_fill):
    """Efeito de digitacao em SMIL: revela cada frase com um clip que cresce em degraus."""
    TYPE, HOLD, ERASE, GAP = 0.06, 2.3, 0.028, 0.45
    t, tracks, cur = 0.0, [], [(0.0, 0.0)]
    for p in phrases:
        glyphs, w = layout(p, f, size)
        stops = [g[2] for g in glyphs[1:]] + [w]          # largura apos cada caractere
        ev = []
        for s in stops:
            t += TYPE
            ev.append((t, s))
        t += HOLD
        for s in reversed([0.0] + stops[:-1]):
            t += ERASE
            ev.append((t, s))
        t += GAP
        tracks.append(ev)
        cur += ev
    total = t

    def anim(attr, events, offset=0.0, first=0.0):
        kt = ";".join(["0"] + [f"{e[0] / total:.5f}" for e in events])
        vals = ";".join([num(first + offset)] + [num(e[1] + offset) for e in events])
        return (f'<animate attributeName="{attr}" dur="{total:.2f}s" repeatCount="indefinite" '
                f'calcMode="discrete" keyTimes="{kt}" values="{vals}"/>')

    defs, body = "", ""
    for i, (p, ev) in enumerate(zip(phrases, tracks)):
        defs += (f'<clipPath id="ty{i}"><rect x="{num(x0 - 2)}" y="{num(y - size)}" width="0" '
                 f'height="{num(size * 1.5)}">{anim("width", ev, 2)}</rect></clipPath>')
        body += f'<g clip-path="url(#ty{i})">{text(p, f, size, x0, y, fill)}</g>'
    body += (f'<rect class="cur" x="{num(x0 + 3)}" y="{num(y - size * 0.86)}" width="{num(size * 0.5)}" '
             f'height="{num(size * 1.08)}" rx="2" fill="{cursor_fill}">{anim("x", cur[1:], x0 + 3)}</rect>')
    return defs, body


def vertical_tag(chars, code, x, y, accent, hi):
    """Etiqueta vertical no estilo poster japones."""
    size, step = 22, 27
    h = len(chars) * step + 22
    out = (f'<rect x="{x - 19}" y="{y}" width="38" height="{h}" rx="19" fill="{INK}" fill-opacity=".62" '
           f'stroke="{accent}" stroke-opacity=".75" stroke-width="1.5"/>')
    for i, ch in enumerate(chars):
        out += text(ch, JP(), size, x, y + 34 + i * step, hi, "middle")
    out += text(code, MONO(700), 14.5, x, y + h + 22, hi, "middle", 1.5)
    return out


def build_hero():
    from PIL import Image
    W, H = 1280, 520
    rng = random.Random(3901)

    # recorte da arte: leve zoom e deslocamento para centralizar o vao escuro do meio
    src = Image.open(ART / "hero-source.jpg").convert("RGB")
    zoom, ox, oy = 1.04, 45, 12
    iw = W * zoom
    ih = iw * src.height / src.width
    box = (ox / iw * src.width, oy / ih * src.height, (ox + W) / iw * src.width, (oy + H) / ih * src.height)
    art = src.crop(tuple(round(v) for v in box)).resize((1920, 780), Image.LANCZOS)
    uri = data_uri(art, quality=82, method=6)

    # bloco do titulo
    cx, tw = 640, 432
    ub = UB(900)
    s1 = 100 * tw / width("SAMMY", ub, 100, 2)
    s2 = 100 * tw / width("KUNIMATSU", ub, 100, 1)
    block = 30 + ub.cap * s1 + 16 + ub.cap * s2 + 28 + 46      # kicker + linhas + pilula
    top = (H - 46 - block) / 2 + 6                               # 46 = faixa do equalizador
    y_kick = top + 14
    y1 = top + 30 + ub.cap * s1
    y2 = y1 + 16 + ub.cap * s2
    y_pill = y2 + 28
    d1, _ = text_d("SAMMY", ub, s1, cx, y1, "middle", 2 * s1 / 100)
    d2, _ = text_d("KUNIMATSU", ub, s2, cx, y2, "middle", 1 * s2 / 100)
    name = d1 + d2

    kick_d, kick_w = text_d("サミー・クニマツ", JP(), 18, cx, y_kick, "middle", 9)
    kl = cx - kick_w / 2 - 18
    kr = cx + kick_w / 2 + 18

    pill_w = 468
    px = cx - pill_w / 2
    ty_defs, ty_body = typing(PHRASES, MONO(500), 19, px + 50, y_pill + 30, TEXT, TETO_HI)

    n = 66
    pitch = (W - 72) / n
    xs = [36 + pitch * (i + 0.5) for i in range(n)]
    hs = [(26 + 44 * abs(x - cx) / 604) * (0.5 + 0.5 * rng.random()) for x in xs]
    bars = eq_bars(rng, xs, H, hs, 8)

    dots = ""
    for i in range(26):
        left = i % 2 == 0
        x = rng.uniform(24, 440) if left else rng.uniform(850, 1256)
        dots += (f'<circle cx="{num(x)}" cy="{num(rng.uniform(150, 500))}" r="{num(rng.uniform(1.2, 3.3))}" '
                 f'fill="{MIKU_HI if left else TETO_HI}" style="animation:rise {rng.uniform(4.5, 9):.1f}s '
                 f'{-rng.uniform(0, 9):.1f}s linear infinite"/>')
    notes = ""
    for ch, x, y, s, col, dur, dl in [("♪", 372, 196, 30, MIKU_HI, 7.5, 0), ("♫", 424, 404, 24, MIKU_HI, 9, -4),
                                       ("♫", 904, 180, 28, TETO_HI, 8, -2), ("♪", 874, 414, 24, TETO_HI, 9.5, -6)]:
        notes += f'<g style="animation:note {dur}s {dl}s ease-in-out infinite">{text(ch, JP(), s, x, y, col)}</g>'

    css = (
        EQ_CSS
        + "@keyframes rise{0%{transform:translateY(0);opacity:0}15%{opacity:.9}100%{transform:translateY(-110px);opacity:0}}"
        "@keyframes note{0%{transform:translate(0,10px);opacity:0}20%{opacity:.85}80%{opacity:.6}100%{transform:translate(14px,-58px);opacity:0}}"
        "@keyframes breathe{0%{opacity:.25}100%{opacity:.6}}"
        "@keyframes shine{0%,62%{transform:translateX(0)}100%{transform:translateX(900px)}}"
        "@keyframes blink{0%,49%{opacity:1}50%,100%{opacity:0}}"
        "@keyframes intro{0%{opacity:0;transform:translateY(14px)}100%{opacity:1;transform:translateY(0)}}"
        "@keyframes grow{0%{transform:scaleX(0)}100%{transform:scaleX(1)}}"
        ".cur{animation:blink 1s linear infinite}"
        ".gl{animation:breathe 4.5s ease-in-out infinite alternate}"
        ".sh{animation:shine 6.5s ease-in-out infinite}"
        ".in{animation:intro 1s cubic-bezier(.2,.8,.2,1) both}"
        ".kl{transform-box:fill-box;animation:grow 1.2s .35s cubic-bezier(.2,.8,.2,1) both}"
    )
    defs = (
        f'<clipPath id="card"><rect width="{W}" height="{H}" rx="28"/></clipPath>'
        f'<clipPath id="nc"><path d="{name}"/></clipPath>'
        f'<linearGradient id="ng" gradientUnits="userSpaceOnUse" x1="{cx - tw / 2}" x2="{cx + tw / 2}">'
        f'<stop offset="0" stop-color="{MIKU_HI}"/><stop offset=".42" stop-color="#FAFFFF"/>'
        f'<stop offset=".58" stop-color="#FFF8FA"/><stop offset="1" stop-color="{TETO_HI}"/></linearGradient>'
        f'<linearGradient id="duo" gradientUnits="userSpaceOnUse" x1="0" x2="{W}">'
        f'<stop offset="0" stop-color="{MIKU}"/><stop offset=".5" stop-color="#C9D6E4"/>'
        f'<stop offset="1" stop-color="{TETO}"/></linearGradient>'
        f'<linearGradient id="fade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{INK}" stop-opacity="0"/>'
        f'<stop offset="1" stop-color="{INK}" stop-opacity=".88"/></linearGradient>'
        f'<radialGradient id="scrim"><stop offset="0" stop-color="{INK}" stop-opacity=".78"/>'
        f'<stop offset=".6" stop-color="{INK}" stop-opacity=".45"/><stop offset="1" stop-color="{INK}" stop-opacity="0"/></radialGradient>'
        f'<radialGradient id="gm"><stop offset="0" stop-color="{MIKU}" stop-opacity=".55"/><stop offset="1" stop-color="{MIKU}" stop-opacity="0"/></radialGradient>'
        f'<radialGradient id="gt"><stop offset="0" stop-color="{TETO}" stop-opacity=".55"/><stop offset="1" stop-color="{TETO}" stop-opacity="0"/></radialGradient>'
        f'<linearGradient id="shg"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" stop-opacity=".85"/>'
        f'<stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>'
        f'<linearGradient id="kg1"><stop offset="0" stop-color="{MIKU}" stop-opacity="0"/><stop offset="1" stop-color="{MIKU_HI}"/></linearGradient>'
        f'<linearGradient id="kg2"><stop offset="0" stop-color="{TETO_HI}"/><stop offset="1" stop-color="{TETO}" stop-opacity="0"/></linearGradient>'
        '<filter id="glow" x="-30%" y="-60%" width="160%" height="220%"><feGaussianBlur stdDeviation="16"/></filter>'
        '<filter id="shadow" x="-20%" y="-40%" width="140%" height="180%"><feGaussianBlur stdDeviation="7"/></filter>'
        + ty_defs
    )
    body = (
        '<g clip-path="url(#card)">'
        # fundo vetorial (aparece se o navegador nao carregar a arte embutida)
        f'<rect width="{W}" height="{H}" fill="{INK}"/>'
        f'<ellipse cx="170" cy="250" rx="420" ry="330" fill="url(#gm)" opacity=".5"/>'
        f'<ellipse cx="1110" cy="250" rx="420" ry="330" fill="url(#gt)" opacity=".5"/>'
        f'<image href="{uri}" width="{W}" height="{H}" preserveAspectRatio="xMidYMid slice"/>'
        f'<ellipse class="gl" cx="150" cy="300" rx="330" ry="260" fill="url(#gm)"/>'
        f'<ellipse class="gl" cx="1130" cy="300" rx="330" ry="260" fill="url(#gt)" style="animation-delay:-2.2s"/>'
        f'<ellipse cx="{cx}" cy="{num(top + block / 2)}" rx="372" ry="212" fill="url(#scrim)"/>'
        f'<rect y="{H - 170}" width="{W}" height="170" fill="url(#fade)"/>'
        f"{dots}{notes}"
        f'<g class="eq" fill="url(#duo)" opacity=".62">{bars}</g>'
        # titulo
        '<g class="in">'
        f'<rect class="kl" x="{num(kl - 74)}" y="{num(y_kick - 7.5)}" width="74" height="2" rx="1" fill="url(#kg1)" style="transform-origin:100% 50%"/>'
        f'<rect class="kl" x="{num(kr)}" y="{num(y_kick - 7.5)}" width="74" height="2" rx="1" fill="url(#kg2)" style="transform-origin:0 50%"/>'
        f'<path d="{kick_d}" fill="{SOFT}"/>'
        f'<path d="{name}" fill="#04060A" opacity=".7" filter="url(#shadow)" transform="translate(0 5)"/>'
        f'<path d="{name}" fill="url(#ng)" opacity=".5" filter="url(#glow)"/>'
        f'<path d="{name}" fill="url(#ng)"/>'
        f'<g clip-path="url(#nc)"><g transform="skewX(-20)"><rect class="sh" x="{num(cx - tw / 2 - 40)}" y="{num(y1 - ub.cap * s1 - 10)}" '
        f'width="110" height="{num(y2 - y1 + ub.cap * s1 + 20)}" fill="url(#shg)"/></g></g>'
        "</g>"
        # pilula com o efeito de digitacao
        '<g class="in" style="animation-delay:.25s">'
        f'<rect x="{num(px)}" y="{num(y_pill)}" width="{pill_w}" height="46" rx="23" fill="{INK}" fill-opacity=".72" stroke="url(#duo)" stroke-opacity=".55" stroke-width="1.5"/>'
        f'<path d="M{num(px + 24)} {num(y_pill + 15)}l8 8-8 8" fill="none" stroke="{MIKU_HI}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>'
        f"{ty_body}</g>"
        + vertical_tag("初音ミク", "CV01", 44, 34, MIKU, MIKU_HI)
        + vertical_tag("重音テト", "0401", W - 44, 34, TETO, TETO_HI)
        + "</g>"
        f'<rect x="1.25" y="1.25" width="{W - 2.5}" height="{H - 2.5}" rx="27" fill="none" stroke="url(#duo)" stroke-width="2.5" stroke-opacity=".8"/>'
    )
    write("hero.svg", svg(W, H, "Sammy Kunimatsu — Desenvolvedor de Software. Banner com Hatsune Miku e Kasane Teto.", css, defs, body))


# ── 2. cabecalhos de secao ────────────────────────────────────────────────
SECTIONS = [
    ("01", "about", "SOBRE MIM", "about me · quem está por trás do código", "自己紹介", "miku", "miku-wave"),
    ("02", "stack", "STACK", "tecnologias & ferramentas · tech stack", "技術スタック", "teto", "teto-laptop"),
    ("03", "projects", "PROJETOS", "em destaque · featured projects", "プロジェクト", "miku", "miku-sing"),
    ("04", "stats", "ESTATÍSTICAS", "atividade no GitHub · activity", "コントリビューション", "teto", "teto-peace"),
]


def build_headers():
    W, H, top, ph = 1280, 116, 30, 80
    for i, (no, slug, title, sub, jp, who, art) in enumerate(SECTIONS):
        accent, hi, deep = ACCENTS[who]
        rng = random.Random(100 + i)
        uri, ratio = chibi(art, 240)
        ch_h = 112
        ch_w = ch_h * ratio
        ch_x = W - 26 - ch_w
        mid = top + ph / 2

        title_d, title_w = text_d(title, UB(700), 30, 148, top + 41, tracking=1.5)
        sub_d, sub_w = text_d(sub, MONO(500), 16.5, 149, top + 64)
        jp_d, jp_w = text_d(jp, JP(), 21, ch_x - 20, top + 48, "end", 2)

        # forma de onda entre o titulo e a etiqueta japonesa
        wx0 = 148 + max(title_w, sub_w) + 44
        wx1 = ch_x - 20 - jp_w - 34
        nb = max(int((wx1 - wx0) / 7), 0)
        wave, phase = "", rng.uniform(0, 6)
        for k in range(nb):
            a = 0.5 + 0.5 * math.sin(k * 0.33 + phase) * math.sin(k * 0.071 + phase * 2)
            hgt = 4 + 30 * (0.25 + 0.75 * abs(a)) * (0.55 + 0.45 * rng.random())
            wave += f'<rect x="{num(wx0 + k * 7)}" y="{num(mid - hgt / 2)}" width="3" height="{num(hgt)}" rx="1.5"/>'
        span = max(nb * 7, 1)
        dur = 9 + i

        css = (
            "@keyframes bob{0%{transform:translateY(0)}100%{transform:translateY(-5px)}}"
            "@keyframes pulse{0%,100%{opacity:.35}50%{opacity:1}}"
            ".bob{animation:bob 1.9s ease-in-out infinite alternate}"
            ".dot{animation:pulse 1.6s ease-in-out infinite}"
        )
        defs = (
            f'<clipPath id="p"><rect x="1" y="{top}" width="{W - 2}" height="{ph}" rx="20"/></clipPath>'
            f'<radialGradient id="g" gradientUnits="userSpaceOnUse" cx="40" cy="{mid}" r="330">'
            f'<stop offset="0" stop-color="{accent}" stop-opacity=".34"/><stop offset="1" stop-color="{accent}" stop-opacity="0"/></radialGradient>'
            f'<radialGradient id="g2" gradientUnits="userSpaceOnUse" cx="{num(ch_x + ch_w / 2)}" cy="{top + ph}" r="210">'
            f'<stop offset="0" stop-color="{accent}" stop-opacity=".3"/><stop offset="1" stop-color="{accent}" stop-opacity="0"/></radialGradient>'
            f'<clipPath id="played"><rect x="{num(wx0)}" y="{top}" width="0" height="{ph}">'
            f'<animate attributeName="width" values="0;{num(span)};{num(span)}" keyTimes="0;.9;1" dur="{dur}s" begin="-{i * 2}s" repeatCount="indefinite"/></rect></clipPath>'
        )
        body = (
            f'<rect x="1" y="{top}" width="{W - 2}" height="{ph}" rx="20" fill="{PANEL}"/>'
            f'<g clip-path="url(#p)"><rect y="{top}" width="{W}" height="{ph}" fill="url(#g)"/>'
            f'<rect y="{top}" width="{W}" height="{ph}" fill="url(#g2)"/>'
            f'<rect x="1" y="{top}" width="7" height="{ph}" fill="{accent}"/></g>'
            f'<rect x="1" y="{top}" width="{W - 2}" height="{ph}" rx="20" fill="none" stroke="{LINE}" stroke-width="1.5"/>'
            + text("TRACK", MONO(700), 12.5, 36, top + 27, hi, tracking=4.5)
            + text(no, UB(900), 33, 34, top + 63, accent)
            + f'<rect x="122" y="{top + 18}" width="1.5" height="{ph - 36}" fill="{LINE}"/>'
            f'<path d="{title_d}" fill="{TEXT}"/><path d="{sub_d}" fill="{MUTED}"/>'
            f'<g fill="{accent}" opacity=".26">{wave}</g>'
            f'<g fill="{hi}" clip-path="url(#played)">{wave}</g>'
            f'<circle class="dot" cx="{num(wx1 + 14)}" cy="{mid}" r="3.5" fill="{hi}"/>'
            f'<path d="{jp_d}" fill="{hi}" opacity=".92"/>'
            f'<g class="bob"><image href="{uri}" x="{num(ch_x)}" y="{num(top + ph - ch_h + 8)}" width="{num(ch_w)}" height="{ch_h}"/></g>'
        )
        write(f"header-{slug}.svg", svg(W, H, f"Track {no} — {title.title()}", css, defs, body))


# ── 3. chips (stack e links) ──────────────────────────────────────────────
TERMINAL_D = "M3 4h18a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zm3.3 4.3L5 9.6 7.6 12 5 14.4l1.3 1.3L10 12zM11 14.5v1.8h6v-1.8z"
FOLDER_D = "M2 5a2 2 0 0 1 2-2h5.2l2.4 2.6H20a2 2 0 0 1 2 2V19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2zm2 4.4V19h16V9.4z"

STACK = [  # (arquivo, rotulo, icone simple-icons ou path, lado)
    ("typescript", "TypeScript", "typescript", "miku"),
    ("javascript", "JavaScript", "javascript", "miku"),
    ("nodejs", "Node.js", "nodedotjs", "miku"),
    ("react", "React", "react", "miku"),
    ("react-native", "React Native", "react", "miku"),
    ("electron", "Electron", "electron", "miku"),
    ("python", "Python", "python", "miku"),
    ("java", "Java", "openjdk", "miku"),
    ("kotlin", "Kotlin", "kotlin", "miku"),
    ("flutter", "Flutter", "flutter", "miku"),
    ("mongodb", "MongoDB", "mongodb", "teto"),
    ("discord-api", "Discord API", "discord", "teto"),
    ("git", "Git", "git", "teto"),
    ("vscode", "VS Code", "visualstudiocode", "teto"),
    ("antigravity", "Antigravity", "google", "teto"),
    ("opencode", "OpenCode", TERMINAL_D, "teto"),
]
LINKS = [  # chips solidos do topo
    ("link-github", "GitHub", "github", "miku"),
    ("link-discord", "Discord", "discord", "teto"),
    ("link-repos", "Repositórios", FOLDER_D, "ghost"),
]


def build_chips():
    H = 56
    for file, label, icon, who in STACK + LINKS:
        d = icon if icon.startswith("M") else icon_d(icon)
        solid = file.startswith("link-") and who != "ghost"
        accent, hi, deep = ACCENTS.get(who, (SOFT, TEXT, LINE))
        f = UB(600 if solid else 500)
        lab_d, lw = text_d(label, f, 18.5, 56, 35.5, tracking=0.4)
        W = math.ceil(56 + lw + 24)
        if solid:
            fg = INK if who == "miku" else "#FFFFFF"
            defs = (f'<linearGradient id="b" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{hi if who == "miku" else accent}"/>'
                    f'<stop offset="1" stop-color="{accent if who == "miku" else "#B92745"}"/></linearGradient>')
            shell = f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="16" fill="url(#b)"/>'
            ic, tx = fg, fg
        else:
            defs = ""
            shell = (f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="16" fill="{PANEL}" stroke="{LINE}" stroke-width="1.5"/>'
                     + (f'<rect x="22" y="{H - 5}" width="{W - 44}" height="2.5" rx="1.25" fill="{accent}" opacity=".85"/>' if who != "ghost" else ""))
            ic, tx = hi, TEXT
        body = (shell + f'<path d="{d}" fill="{ic}" transform="translate(20 16) scale(1)"/>'
                + f'<path d="{lab_d}" fill="{tx}"/>')
        write(f"chips/{file}.svg", svg(W, H, label, "", defs, body))


# ── 4. projetos (linhas de playlist) ──────────────────────────────────────
KEYBOARD = ('<rect x="-30" y="-19" width="60" height="38" rx="7" fill="none" stroke="{c}" stroke-width="4"/>'
            + "".join(f'<rect x="{x}" y="{y}" width="7" height="6" rx="1.5" fill="{{c}}"/>'
                      for y in (-11, -2) for x in (-22, -10.5, 1, 12.5))
            + '<rect x="-15" y="7" width="30" height="5" rx="2" fill="{c}"/>')
PROJECTS = [
    dict(file="inputrix", no="01", who="miku", title="Inputrix", repo="SammyKunimatsu/Inputrix",
         lines=["Console de automação de teclado & mouse em baixo nível para Windows:",
                "emula sinais reais de hardware (SendInput + ScanCode) que jogos não ignoram."],
         tags=["Electron", "TypeScript", "Win32", "Python"], art="keyboard"),
    dict(file="discord-template", no="02", who="teto", title="Bot Template v14", repo="SammyKunimatsu/Template-Discord-Bot-v14",
         lines=["Template pronto de bot para Discord.js v14 em TypeScript, com MongoDB",
                "e sistema de idiomas embutido (pt-br · en · es). Clone e saia codando."],
         tags=["TypeScript", "discord.js v14", "MongoDB", "i18n"], art="discord"),
]


def build_projects():
    W, H = 1280, 168
    for i, p in enumerate(PROJECTS):
        accent, hi, deep = ACCENTS[p["who"]]
        rng = random.Random(40 + i)
        sx, sy, ss = 26, 30, 108                      # capa
        dcx, dcy, dr = sx + ss + 6, sy + ss / 2, 47   # disco saindo da capa
        tx = 216
        title_d, tw = text_d(p["title"], UB(700), 29, tx, 59, tracking=0.6)
        if p["art"] == "keyboard":
            cover = f'<g transform="translate({sx + ss / 2} {sy + ss / 2})">{KEYBOARD.format(c=INK)}</g>'
        else:
            cover = f'<path d="{icon_d("discord")}" fill="{INK}" transform="translate({sx + ss / 2 - 30} {sy + ss / 2 - 30}) scale(2.5)"/>'

        tags, x = "", tx
        for t in p["tags"]:
            d, w = text_d(t, MONO(700), 13.5, x + 12, 144.5, tracking=0.3)
            tags += (f'<rect x="{num(x)}" y="127" width="{num(w + 24)}" height="26" rx="13" fill="{accent}" fill-opacity=".12" '
                     f'stroke="{accent}" stroke-opacity=".5"/><path d="{d}" fill="{hi}"/>')
            x += w + 24 + 10

        ex = W - 172
        xs = [ex + 10 + k * 13 for k in range(9)]
        hs = [14 + 34 * rng.random() for _ in xs]
        open_d, ow = text_d("abrir repo", MONO(700), 13.5, 0, 0, tracking=0.6)
        css = (EQ_CSS + "@keyframes spin{to{transform:rotate(360deg)}}"
               ".disc{transform-box:fill-box;transform-origin:50% 50%;animation:spin 9s linear infinite}")
        defs = (
            f'<clipPath id="p"><rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="22"/></clipPath>'
            f'<linearGradient id="cv" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{hi}"/><stop offset="1" stop-color="{accent}"/></linearGradient>'
            f'<radialGradient id="g" gradientUnits="userSpaceOnUse" cx="80" cy="{H / 2}" r="460"><stop offset="0" stop-color="{accent}" stop-opacity=".22"/>'
            f'<stop offset="1" stop-color="{accent}" stop-opacity="0"/></radialGradient>'
            f'<linearGradient id="eqg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{hi}"/><stop offset="1" stop-color="{accent}"/></linearGradient>'
        )
        disc = (
            f'<g class="disc"><circle cx="{dcx}" cy="{dcy}" r="{dr}" fill="#05070C" stroke="{LINE}" stroke-width="1.5"/>'
            + "".join(f'<circle cx="{dcx}" cy="{dcy}" r="{r}" fill="none" stroke="#fff" stroke-opacity=".07"/>' for r in (40, 34, 28, 22))
            + f'<path d="M{dcx} {dcy - 42}a42 42 0 0 1 36.4 21" fill="none" stroke="#fff" stroke-opacity=".28" stroke-width="3" stroke-linecap="round"/>'
            f'<path d="M{dcx} {dcy + 42}a42 42 0 0 1-36.4-21" fill="none" stroke="#fff" stroke-opacity=".16" stroke-width="3" stroke-linecap="round"/>'
            f'<circle cx="{dcx}" cy="{dcy}" r="15" fill="{accent}"/><circle cx="{dcx}" cy="{dcy}" r="3.5" fill="#05070C"/></g>'
        )
        body = (
            f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="22" fill="{PANEL}"/>'
            f'<g clip-path="url(#p)"><rect width="{W}" height="{H}" fill="url(#g)"/></g>'
            f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="22" fill="none" stroke="{LINE}" stroke-width="1.5"/>'
            + disc
            + f'<rect x="{sx}" y="{sy}" width="{ss}" height="{ss}" rx="16" fill="url(#cv)"/>'
            f'<rect x="{sx}" y="{sy}" width="{ss}" height="{ss}" rx="16" fill="none" stroke="#fff" stroke-opacity=".35" stroke-width="1.5"/>'
            + cover
            + f'<path d="{title_d}" fill="{TEXT}"/>'
            + text(p["repo"], MONO(500), 15, tx + tw + 18, 58, MUTED)
            + "".join(text(line, MONO(500), 16.5, tx, 87 + k * 23, SOFT) for k, line in enumerate(p["lines"]))
            + tags
            + text(p["no"], UB(900), 46, W - 34, 62, "none", "end", 1, f'stroke="{accent}" stroke-width="1.6" stroke-opacity=".8"')
            + f'<g class="eq" fill="url(#eqg)" opacity=".9">{eq_bars(rng, xs, 112, hs, 7)}</g>'
            f'<g transform="translate({num(W - 34 - ow - 22)} 145)"><path d="{open_d}" fill="{hi}"/>'
            f'<path d="M{num(ow + 8)} -9l5 4.5-5 4.5" fill="none" stroke="{hi}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></g>'
        )
        write(f"project-{p['file']}.svg", svg(W, H, f"{p['title']} — {' '.join(p['lines'])}", css, defs, body))


# ── 5. painel de contribuicoes (equalizador) ──────────────────────────────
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


def stats_d(cal):
    weeks = [(w["contributionDays"][0]["date"], sum(d["contributionCount"] for d in w["contributionDays"]))
             for w in cal["weeks"]]
    total = cal["totalContributions"]
    vals = [v for _, v in weeks]
    peak = max(vals) or 1
    active = sum(1 for v in vals if v)
    best = vals.index(max(vals))

    W, H = 1280, 372
    L, R, base, maxh = 44, 44, 300, 150
    n = len(weeks)
    pitch = (W - L - R) / n
    bw = min(pitch * 0.62, 15)

    bars, caps, labels, last_month = "", "", "", None
    for i, (start, v) in enumerate(weeks):
        cx = L + pitch * (i + 0.5)
        h = 5 if v == 0 else 9 + (maxh - 9) * math.sqrt(v / peak)       # escala raiz: semanas fracas continuam visiveis
        delay = -(n - i) * 0.07
        op = "" if v else ' opacity=".28"'
        bars += (f'<rect x="{num(cx - bw / 2)}" y="{num(base - h)}" width="{num(bw)}" height="{num(h)}" rx="{num(bw / 2.4)}"{op} '
                 f'style="animation-delay:{delay:.2f}s"/>')
        if v:
            caps += (f'<rect x="{num(cx - bw / 2)}" y="{num(base - h - 8)}" width="{num(bw)}" height="3" rx="1.5" '
                     f'style="animation-delay:{delay:.2f}s"/>')
        _, m, d = (int(p) for p in start.split("-"))
        if m != last_month and d <= 7:
            labels += text(MONTHS[m - 1], MONO(500), 13.5, cx - bw / 2, base + 27, MUTED)
            last_month = m
    bx = L + pitch * (best + 0.5)
    by = base - maxh - 18
    peak_lbl = text(str(vals[best]), MONO(700), 15, bx, by, TEXT, "middle")

    def stat(x, value, label, color):
        return text(value, UB(800), 29, x, 71, color) + text(label, MONO(500), 13.5, x, 93, MUTED, tracking=0.4)

    today = date.today()
    sx = W - R
    stats = ""
    for value, label, color in reversed([(str(total), "contribuições / ano", "url(#duo)"),
                                         (str(vals[best]), "melhor semana", MIKU_HI),
                                         (f"{active}/{n}", "semanas ativas", TETO_HI)]):
        w = max(width(value, UB(800), 29), width(label, MONO(500), 13.5, 0.4))
        sx -= w
        stats += stat(sx, value, label, color)
        sx -= 44

    css = (
        "@keyframes wave{0%,100%{transform:scaleY(1)}50%{transform:scaleY(.86)}}"
        "@keyframes cap{0%,100%{transform:translateY(0)}50%{transform:translateY(-7px)}}"
        ".b rect{transform-box:fill-box;transform-origin:50% 100%;animation:wave 3.7s ease-in-out infinite}"
        ".c rect{animation:cap 3.7s ease-in-out infinite}"
    )
    defs = (
        f'<clipPath id="p"><rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="24"/></clipPath>'
        f'<linearGradient id="duo" gradientUnits="userSpaceOnUse" x1="{L}" x2="{W - R}"><stop offset="0" stop-color="{MIKU}"/>'
        f'<stop offset=".5" stop-color="#B9C8DA"/><stop offset="1" stop-color="{TETO}"/></linearGradient>'
        f'<linearGradient id="duohi" gradientUnits="userSpaceOnUse" x1="{L}" x2="{W - R}"><stop offset="0" stop-color="{MIKU_HI}"/>'
        f'<stop offset=".5" stop-color="#FFFFFF"/><stop offset="1" stop-color="{TETO_HI}"/></linearGradient>'
        f'<radialGradient id="gm" gradientUnits="userSpaceOnUse" cx="0" cy="{H}" r="520"><stop offset="0" stop-color="{MIKU}" stop-opacity=".2"/>'
        f'<stop offset="1" stop-color="{MIKU}" stop-opacity="0"/></radialGradient>'
        f'<radialGradient id="gt" gradientUnits="userSpaceOnUse" cx="{W}" cy="{H}" r="520"><stop offset="0" stop-color="{TETO}" stop-opacity=".22"/>'
        f'<stop offset="1" stop-color="{TETO}" stop-opacity="0"/></radialGradient>'
    )
    grid = "".join(f'<rect x="{L}" y="{num(base - maxh * k)}" width="{W - L - R}" height="1" fill="{LINE}" opacity=".7"/>'
                   for k in (0.25, 0.5, 0.75, 1))
    body = (
        f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="24" fill="{PANEL}"/>'
        f'<g clip-path="url(#p)"><rect width="{W}" height="{H}" fill="url(#gm)"/><rect width="{W}" height="{H}" fill="url(#gt)"/></g>'
        f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="24" fill="none" stroke="{LINE}" stroke-width="1.5"/>'
        + text("CONTRIBUIÇÕES", UB(700), 22, L, 60, TEXT, tracking=1.2)
        + text("últimas 53 semanas · uma barra por semana", MONO(500), 14.5, L, 87, MUTED)
        + stats + grid
        + f'<rect x="{L}" y="{base}" width="{W - L - R}" height="1.5" fill="{LINE}"/>'
        f'<g class="b" fill="url(#duo)">{bars}</g><g class="c" fill="url(#duohi)">{caps}</g>'
        + peak_lbl + labels
        + text(f"atualizado em {today:%d/%m/%Y} · altura em escala √", MONO(500), 12.5, W - R, H - 22, MUTED, "end", 0.3, 'opacity=".8"')
    )
    write("contributions.svg", svg(
        W, H, f"Contribuições no GitHub: {total} no último ano, melhor semana com {vals[best]}, {active} de {n} semanas ativas.",
        css, defs, body))


# ── 6. rodape ─────────────────────────────────────────────────────────────
def build_footer():
    W, H = 1280, 250
    cx = W / 2
    miku, mr = chibi("miku-wave", 400)
    teto, tr = chibi("teto-baguette", 400)
    ch = 196

    def wave(amp, length, y, phase=0.0):
        pts, x = [], -length
        while x <= W + length:
            pts.append(f"{num(x)} {num(y + amp * math.sin((x / length) * 2 * math.pi + phase))}")
            x += length / 16
        return "M" + "L".join(pts)

    css = (
        "@keyframes bob{0%{transform:translateY(0)}100%{transform:translateY(-7px)}}"
        "@keyframes slide{to{transform:translateX(-320px)}}@keyframes slide2{to{transform:translateX(-440px)}}"
        ".bob{animation:bob 2.1s ease-in-out infinite alternate}"
        ".w1{animation:slide 7s linear infinite}.w2{animation:slide2 11s linear infinite}"
    )
    defs = (
        f'<clipPath id="p"><rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="26"/></clipPath>'
        f'<linearGradient id="duo" gradientUnits="userSpaceOnUse" x1="0" x2="{W}"><stop offset="0" stop-color="{MIKU}"/>'
        f'<stop offset=".5" stop-color="#C9D6E4"/><stop offset="1" stop-color="{TETO}"/></linearGradient>'
        f'<radialGradient id="gm" gradientUnits="userSpaceOnUse" cx="150" cy="{H}" r="400"><stop offset="0" stop-color="{MIKU}" stop-opacity=".4"/>'
        f'<stop offset="1" stop-color="{MIKU}" stop-opacity="0"/></radialGradient>'
        f'<radialGradient id="gt" gradientUnits="userSpaceOnUse" cx="{W - 150}" cy="{H}" r="400"><stop offset="0" stop-color="{TETO}" stop-opacity=".4"/>'
        f'<stop offset="1" stop-color="{TETO}" stop-opacity="0"/></radialGradient>'
    )
    body = (
        f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="26" fill="{INK}"/>'
        f'<g clip-path="url(#p)"><rect width="{W}" height="{H}" fill="url(#gm)"/><rect width="{W}" height="{H}" fill="url(#gt)"/>'
        f'<path class="w1" d="{wave(15, 320, 196)}" fill="none" stroke="url(#duo)" stroke-width="2.5" opacity=".55"/>'
        f'<path class="w2" d="{wave(22, 440, 204, 1.4)}" fill="none" stroke="url(#duo)" stroke-width="1.5" opacity=".3"/>'
        f'<g class="bob"><image href="{miku}" x="{num(56)}" y="{num(H - ch - 14)}" width="{num(ch * mr)}" height="{ch}"/></g>'
        f'<g class="bob" style="animation-delay:-1.05s"><image href="{teto}" x="{num(W - 56 - ch * tr)}" y="{num(H - ch - 14)}" width="{num(ch * tr)}" height="{ch}"/></g>'
        "</g>"
        + text("またね！", JP(), 19, cx, 62, SOFT, "middle", 7)
        + text("“Aprender é um processo contínuo.”", UB(600), 27, cx, 110, "url(#duo)", "middle", 0.4)
        + text("obrigado pela visita ♪ thanks for stopping by", MONO(500), 16.5, cx, 146, MUTED, "middle", 0.3)
        + f'<rect x="1.25" y="1.25" width="{W - 2.5}" height="{H - 2.5}" rx="25" fill="none" stroke="url(#duo)" stroke-width="2" stroke-opacity=".7"/>'
    )
    write("footer.svg", svg(W, H, "Aprender é um processo contínuo. Obrigado pela visita!", css, defs, body))


# ── 7. variantes compactas (telas estreitas) ──────────────────────────────
# O README troca para estas versoes com <picture><source media="(max-width: 640px)">.
MW = 560


def wrap(s: str, n: int):
    lines, cur = [], ""
    for w in s.split():
        if cur and len(cur) + 1 + len(w) > n:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return lines + ([cur] if cur else [])


def build_hero_m():
    from PIL import Image
    W, H = MW, 500
    rng = random.Random(3902)

    # junta os dois lados da arte, sem o vao escuro do meio, para os rostos ficarem maiores
    src = Image.open(ART / "hero-source.jpg").convert("RGB")
    lw, rw = round(src.width * 0.40), round(src.width * 0.34)
    strip = Image.new("RGB", (lw + rw, src.height))
    strip.paste(src.crop((0, 0, lw, src.height)), (0, 0))
    strip.paste(src.crop((src.width - rw, 0, src.width, src.height)), (lw, 0))
    ah = W * strip.height / strip.width
    seam = W * lw / (lw + rw)
    uri = data_uri(strip.resize((W * 2, round(ah * 2)), Image.LANCZOS), quality=82, method=6)

    cx, tw = W / 2, 388
    ub = UB(900)
    s1 = 100 * tw / width("SAMMY", ub, 100, 2)
    s2 = 100 * tw / width("KUNIMATSU", ub, 100, 1)
    y_kick = 232
    y1 = y_kick + 20 + ub.cap * s1
    y2 = y1 + 14 + ub.cap * s2
    y_pill = y2 + 24
    d1, _ = text_d("SAMMY", ub, s1, cx, y1, "middle", 2 * s1 / 100)
    d2, _ = text_d("KUNIMATSU", ub, s2, cx, y2, "middle", 1 * s2 / 100)
    name = d1 + d2
    kick_d, kick_w = text_d("サミー・クニマツ", JP(), 17, cx, y_kick, "middle", 8)
    pill_w = 420
    px = cx - pill_w / 2
    ty_defs, ty_body = typing(PHRASES, MONO(500), 18.5, px + 46, y_pill + 28.5, TEXT, TETO_HI)

    n = 34
    pitch = (W - 40) / n
    xs = [20 + pitch * (i + 0.5) for i in range(n)]
    hs = [(14 + 24 * abs(x - cx) / 260) * (0.5 + 0.5 * rng.random()) for x in xs]

    css = (
        EQ_CSS
        + "@keyframes shine{0%,62%{transform:translateX(0)}100%{transform:translateX(760px)}}"
        "@keyframes blink{0%,49%{opacity:1}50%,100%{opacity:0}}"
        ".cur{animation:blink 1s linear infinite}.sh{animation:shine 6.5s ease-in-out infinite}"
    )
    defs = (
        f'<clipPath id="card"><rect width="{W}" height="{H}" rx="26"/></clipPath>'
        f'<clipPath id="nc"><path d="{name}"/></clipPath>'
        f'<linearGradient id="ng" gradientUnits="userSpaceOnUse" x1="{cx - tw / 2}" x2="{cx + tw / 2}">'
        f'<stop offset="0" stop-color="{MIKU_HI}"/><stop offset=".42" stop-color="#FAFFFF"/>'
        f'<stop offset=".58" stop-color="#FFF8FA"/><stop offset="1" stop-color="{TETO_HI}"/></linearGradient>'
        f'<linearGradient id="duo" gradientUnits="userSpaceOnUse" x1="0" x2="{W}"><stop offset="0" stop-color="{MIKU}"/>'
        f'<stop offset=".5" stop-color="#C9D6E4"/><stop offset="1" stop-color="{TETO}"/></linearGradient>'
        f'<linearGradient id="fade" gradientUnits="userSpaceOnUse" x1="0" y1="150" x2="0" y2="{num(ah - 20)}">'
        f'<stop offset="0" stop-color="{INK}" stop-opacity="0"/><stop offset=".55" stop-color="{INK}" stop-opacity=".8"/>'
        f'<stop offset="1" stop-color="{INK}"/></linearGradient>'
        f'<linearGradient id="seam" gradientUnits="userSpaceOnUse" x1="{num(seam - 46)}" x2="{num(seam + 46)}">'
        f'<stop offset="0" stop-color="{INK}" stop-opacity="0"/><stop offset=".5" stop-color="{INK}" stop-opacity=".96"/>'
        f'<stop offset="1" stop-color="{INK}" stop-opacity="0"/></linearGradient>'
        f'<linearGradient id="shg"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" stop-opacity=".85"/>'
        f'<stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>'
        '<filter id="glow" x="-30%" y="-60%" width="160%" height="220%"><feGaussianBlur stdDeviation="14"/></filter>'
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
        f'<rect x="{num(cx - kick_w / 2 - 62)}" y="{y_kick - 7}" width="48" height="2" rx="1" fill="{MIKU_HI}" opacity=".8"/>'
        f'<rect x="{num(cx + kick_w / 2 + 14)}" y="{y_kick - 7}" width="48" height="2" rx="1" fill="{TETO_HI}" opacity=".8"/>'
        f'<path d="{name}" fill="url(#ng)" opacity=".45" filter="url(#glow)"/>'
        f'<path d="{name}" fill="url(#ng)"/>'
        f'<g clip-path="url(#nc)"><g transform="skewX(-20)"><rect class="sh" x="{num(cx - tw / 2 - 20)}" y="{num(y1 - ub.cap * s1 - 10)}" '
        f'width="96" height="{num(y2 - y1 + ub.cap * s1 + 20)}" fill="url(#shg)"/></g></g>'
        f'<rect x="{num(px)}" y="{num(y_pill)}" width="{pill_w}" height="44" rx="22" fill="{INK}" fill-opacity=".72" stroke="url(#duo)" stroke-opacity=".55" stroke-width="1.5"/>'
        f'<path d="M{num(px + 22)} {num(y_pill + 14)}l8 8-8 8" fill="none" stroke="{MIKU_HI}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>'
        f"{ty_body}</g>"
        f'<rect x="1.25" y="1.25" width="{W - 2.5}" height="{H - 2.5}" rx="25" fill="none" stroke="url(#duo)" stroke-width="2.5" stroke-opacity=".8"/>'
    )
    write("m/hero.svg", svg(W, H, "Sammy Kunimatsu — Desenvolvedor de Software. Banner com Hatsune Miku e Kasane Teto.", css, defs, body))


def build_headers_m():
    W, H, top, ph = MW, 122, 38, 76
    for i, (no, slug, title, sub, jp, who, art) in enumerate(SECTIONS):
        accent, hi, deep = ACCENTS[who]
        uri, ratio = chibi(art, 240)
        ch_h = 112
        ch_w = ch_h * ratio
        ch_x = W - 18 - ch_w
        mid = top + ph / 2
        css = ("@keyframes bob{0%{transform:translateY(0)}100%{transform:translateY(-5px)}}"
               ".bob{animation:bob 1.9s ease-in-out infinite alternate}")
        defs = (
            f'<clipPath id="p"><rect x="1" y="{top}" width="{W - 2}" height="{ph}" rx="18"/></clipPath>'
            f'<radialGradient id="g" gradientUnits="userSpaceOnUse" cx="30" cy="{mid}" r="250">'
            f'<stop offset="0" stop-color="{accent}" stop-opacity=".34"/><stop offset="1" stop-color="{accent}" stop-opacity="0"/></radialGradient>'
            f'<radialGradient id="g2" gradientUnits="userSpaceOnUse" cx="{num(ch_x + ch_w / 2)}" cy="{top + ph}" r="170">'
            f'<stop offset="0" stop-color="{accent}" stop-opacity=".3"/><stop offset="1" stop-color="{accent}" stop-opacity="0"/></radialGradient>'
        )
        body = (
            f'<rect x="1" y="{top}" width="{W - 2}" height="{ph}" rx="18" fill="{PANEL}"/>'
            f'<g clip-path="url(#p)"><rect y="{top}" width="{W}" height="{ph}" fill="url(#g)"/>'
            f'<rect y="{top}" width="{W}" height="{ph}" fill="url(#g2)"/>'
            f'<rect x="1" y="{top}" width="7" height="{ph}" fill="{accent}"/></g>'
            f'<rect x="1" y="{top}" width="{W - 2}" height="{ph}" rx="18" fill="none" stroke="{LINE}" stroke-width="1.5"/>'
            + text("TRACK", MONO(700), 12, 28, top + 26, hi, tracking=4)
            + text(no, UB(900), 30, 26, top + 59, accent)
            + f'<rect x="104" y="{top + 16}" width="1.5" height="{ph - 32}" fill="{LINE}"/>'
            + text(title, UB(700), 27, 122, top + 39, TEXT, tracking=1.2)
            + text(sub.split(" · ")[0], MONO(500), 15.5, 123, top + 61, MUTED)
            + f'<g class="bob"><image href="{uri}" x="{num(ch_x)}" y="{num(top + ph - ch_h + 8)}" width="{num(ch_w)}" height="{ch_h}"/></g>'
        )
        write(f"m/header-{slug}.svg", svg(W, H, f"Track {no} — {title.title()}", css, defs, body))


def build_projects_m():
    W = MW
    for i, p in enumerate(PROJECTS):
        accent, hi, deep = ACCENTS[p["who"]]
        lines = wrap(" ".join(p["lines"]), 47)
        sx, sy, ss = 24, 24, 88
        dcx, dcy, dr = sx + ss + 4, sy + ss / 2, 38
        tx = 164
        y_desc = 150
        y_tags = y_desc + len(lines) * 26 + 2
        H = y_tags + 26 + 24
        if p["art"] == "keyboard":
            cover = f'<g transform="translate({sx + ss / 2} {sy + ss / 2}) scale(.84)">{KEYBOARD.format(c=INK)}</g>'
        else:
            cover = f'<path d="{icon_d("discord")}" fill="{INK}" transform="translate({sx + ss / 2 - 25} {sy + ss / 2 - 25}) scale(2.08)"/>'
        tags, x = "", 24
        for t in p["tags"]:
            d, w = text_d(t, MONO(700), 14, x + 12, y_tags + 18, tracking=0.3)
            tags += (f'<rect x="{num(x)}" y="{y_tags}" width="{num(w + 24)}" height="27" rx="13.5" fill="{accent}" fill-opacity=".12" '
                     f'stroke="{accent}" stroke-opacity=".5"/><path d="{d}" fill="{hi}"/>')
            x += w + 24 + 8
        css = ("@keyframes spin{to{transform:rotate(360deg)}}"
               ".disc{transform-box:fill-box;transform-origin:50% 50%;animation:spin 9s linear infinite}")
        defs = (
            f'<clipPath id="p"><rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="22"/></clipPath>'
            f'<linearGradient id="cv" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{hi}"/><stop offset="1" stop-color="{accent}"/></linearGradient>'
            f'<radialGradient id="g" gradientUnits="userSpaceOnUse" cx="60" cy="60" r="380"><stop offset="0" stop-color="{accent}" stop-opacity=".22"/>'
            f'<stop offset="1" stop-color="{accent}" stop-opacity="0"/></radialGradient>'
        )
        disc = (
            f'<g class="disc"><circle cx="{dcx}" cy="{dcy}" r="{dr}" fill="#05070C" stroke="{LINE}" stroke-width="1.5"/>'
            + "".join(f'<circle cx="{dcx}" cy="{dcy}" r="{r}" fill="none" stroke="#fff" stroke-opacity=".07"/>' for r in (32, 26, 20))
            + f'<path d="M{dcx} {dcy - 34}a34 34 0 0 1 29.4 17" fill="none" stroke="#fff" stroke-opacity=".28" stroke-width="3" stroke-linecap="round"/>'
            f'<circle cx="{dcx}" cy="{dcy}" r="12" fill="{accent}"/><circle cx="{dcx}" cy="{dcy}" r="3" fill="#05070C"/></g>'
        )
        body = (
            f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="22" fill="{PANEL}"/>'
            f'<g clip-path="url(#p)"><rect width="{W}" height="{H}" fill="url(#g)"/></g>'
            f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="22" fill="none" stroke="{LINE}" stroke-width="1.5"/>'
            + disc
            + f'<rect x="{sx}" y="{sy}" width="{ss}" height="{ss}" rx="14" fill="url(#cv)"/>'
            f'<rect x="{sx}" y="{sy}" width="{ss}" height="{ss}" rx="14" fill="none" stroke="#fff" stroke-opacity=".35" stroke-width="1.5"/>'
            + cover
            + text(p["title"], UB(700), 27, tx, 62, TEXT, tracking=0.5)
            + text(p["repo"].split("/")[1], MONO(500), 14.5, tx, 88, MUTED)
            + text(p["no"], UB(900), 30, W - 24, y_tags + 24, "none", "end", 1, f'stroke="{accent}" stroke-width="1.5" stroke-opacity=".8"')
            + "".join(text(line, MONO(500), 17.5, 24, y_desc + k * 26, SOFT) for k, line in enumerate(lines))
            + tags
        )
        write(f"m/project-{p['file']}.svg", svg(W, H, f"{p['title']} — {' '.join(p['lines'])}", css, defs, body))


def stats_m(cal):
    weeks = [(w["contributionDays"][0]["date"], sum(d["contributionCount"] for d in w["contributionDays"]))
             for w in cal["weeks"]]
    total = cal["totalContributions"]
    year = [v for _, v in weeks]
    shown = weeks[-26:]
    vals = [v for _, v in shown]
    peak = max(vals) or 1
    best = vals.index(max(vals))

    W, H = MW, 392
    L, R, base, maxh = 28, 28, 322, 124
    n = len(shown)
    pitch = (W - L - R) / n
    bw = 12
    bars, caps, labels, last_month = "", "", "", None
    for i, (start, v) in enumerate(shown):
        cx = L + pitch * (i + 0.5)
        h = 5 if v == 0 else 9 + (maxh - 9) * math.sqrt(v / peak)
        delay = -(n - i) * 0.09
        op = "" if v else ' opacity=".28"'
        bars += (f'<rect x="{num(cx - bw / 2)}" y="{num(base - h)}" width="{bw}" height="{num(h)}" rx="5"{op} '
                 f'style="animation-delay:{delay:.2f}s"/>')
        if v:
            caps += f'<rect x="{num(cx - bw / 2)}" y="{num(base - h - 8)}" width="{bw}" height="3" rx="1.5" style="animation-delay:{delay:.2f}s"/>'
        _, m, d = (int(p) for p in start.split("-"))
        if m != last_month and d <= 7:
            labels += text(MONTHS[m - 1], MONO(500), 14, cx - bw / 2, base + 26, MUTED)
            last_month = m
    stats = ""
    for x, value, label, color in [(L, str(total), "no ano", "url(#duo)"),
                                   (206, str(max(year)), "melhor semana", MIKU_HI),
                                   (386, f"{sum(1 for v in year if v)}/{len(year)}", "semanas ativas", TETO_HI)]:
        stats += text(value, UB(800), 28, x, 132, color) + text(label, MONO(500), 14, x, 154, MUTED, tracking=0.3)
    css = (
        "@keyframes wave{0%,100%{transform:scaleY(1)}50%{transform:scaleY(.86)}}"
        "@keyframes cap{0%,100%{transform:translateY(0)}50%{transform:translateY(-7px)}}"
        ".b rect{transform-box:fill-box;transform-origin:50% 100%;animation:wave 3.7s ease-in-out infinite}"
        ".c rect{animation:cap 3.7s ease-in-out infinite}"
    )
    defs = (
        f'<clipPath id="p"><rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="22"/></clipPath>'
        f'<linearGradient id="duo" gradientUnits="userSpaceOnUse" x1="{L}" x2="{W - R}"><stop offset="0" stop-color="{MIKU}"/>'
        f'<stop offset=".5" stop-color="#B9C8DA"/><stop offset="1" stop-color="{TETO}"/></linearGradient>'
        f'<linearGradient id="duohi" gradientUnits="userSpaceOnUse" x1="{L}" x2="{W - R}"><stop offset="0" stop-color="{MIKU_HI}"/>'
        f'<stop offset=".5" stop-color="#FFFFFF"/><stop offset="1" stop-color="{TETO_HI}"/></linearGradient>'
        f'<radialGradient id="gm" gradientUnits="userSpaceOnUse" cx="0" cy="{H}" r="330"><stop offset="0" stop-color="{MIKU}" stop-opacity=".2"/>'
        f'<stop offset="1" stop-color="{MIKU}" stop-opacity="0"/></radialGradient>'
        f'<radialGradient id="gt" gradientUnits="userSpaceOnUse" cx="{W}" cy="{H}" r="330"><stop offset="0" stop-color="{TETO}" stop-opacity=".22"/>'
        f'<stop offset="1" stop-color="{TETO}" stop-opacity="0"/></radialGradient>'
    )
    body = (
        f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="22" fill="{PANEL}"/>'
        f'<g clip-path="url(#p)"><rect width="{W}" height="{H}" fill="url(#gm)"/><rect width="{W}" height="{H}" fill="url(#gt)"/></g>'
        f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="22" fill="none" stroke="{LINE}" stroke-width="1.5"/>'
        + text("CONTRIBUIÇÕES", UB(700), 23, L, 52, TEXT, tracking=1.2)
        + text("gráfico: últimas 26 semanas", MONO(500), 14.5, L, 78, MUTED)
        + stats
        + f'<rect x="{L}" y="{base}" width="{W - L - R}" height="1.5" fill="{LINE}"/>'
        f'<g class="b" fill="url(#duo)">{bars}</g><g class="c" fill="url(#duohi)">{caps}</g>'
        + text(str(vals[best]), MONO(700), 15, L + pitch * (best + 0.5), base - maxh - 16, TEXT, "middle")
        + labels
        + text(f"atualizado em {date.today():%d/%m/%Y}", MONO(500), 12.5, W - R, H - 18, MUTED, "end", 0.3, 'opacity=".8"')
    )
    write("m/contributions.svg", svg(W, H, f"Contribuições no GitHub: {total} no último ano.", css, defs, body))


def build_footer_m():
    W, H = MW, 310
    cx = W / 2
    miku, mr = chibi("miku-wave", 320)
    teto, tr = chibi("teto-baguette", 320)
    ch = 158
    pts = " ".join(f"{num(x)} {num(262 + 12 * math.sin(x / 240 * 2 * math.pi))}" for x in range(-240, W + 260, 15))
    css = (
        "@keyframes bob{0%{transform:translateY(0)}100%{transform:translateY(-6px)}}"
        "@keyframes slide{to{transform:translateX(-240px)}}"
        ".bob{animation:bob 2.1s ease-in-out infinite alternate}.w1{animation:slide 7s linear infinite}"
    )
    defs = (
        f'<clipPath id="p"><rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="24"/></clipPath>'
        f'<linearGradient id="duo" gradientUnits="userSpaceOnUse" x1="0" x2="{W}"><stop offset="0" stop-color="{MIKU}"/>'
        f'<stop offset=".5" stop-color="#C9D6E4"/><stop offset="1" stop-color="{TETO}"/></linearGradient>'
        f'<radialGradient id="gm" gradientUnits="userSpaceOnUse" cx="90" cy="{H}" r="290"><stop offset="0" stop-color="{MIKU}" stop-opacity=".4"/>'
        f'<stop offset="1" stop-color="{MIKU}" stop-opacity="0"/></radialGradient>'
        f'<radialGradient id="gt" gradientUnits="userSpaceOnUse" cx="{W - 90}" cy="{H}" r="290"><stop offset="0" stop-color="{TETO}" stop-opacity=".4"/>'
        f'<stop offset="1" stop-color="{TETO}" stop-opacity="0"/></radialGradient>'
    )
    body = (
        f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="24" fill="{INK}"/>'
        f'<g clip-path="url(#p)"><rect width="{W}" height="{H}" fill="url(#gm)"/><rect width="{W}" height="{H}" fill="url(#gt)"/>'
        f'<polyline class="w1" points="{pts}" fill="none" stroke="url(#duo)" stroke-width="2.5" opacity=".5"/>'
        f'<g class="bob"><image href="{miku}" x="20" y="{H - ch - 12}" width="{num(ch * mr)}" height="{ch}"/></g>'
        f'<g class="bob" style="animation-delay:-1.05s"><image href="{teto}" x="{num(W - 20 - ch * tr)}" y="{H - ch - 12}" width="{num(ch * tr)}" height="{ch}"/></g>'
        "</g>"
        + text("またね！", JP(), 18, cx, 46, SOFT, "middle", 7)
        + text("“Aprender é um", UB(600), 26, cx, 86, "url(#duo)", "middle", 0.4)
        + text("processo contínuo.”", UB(600), 26, cx, 120, "url(#duo)", "middle", 0.4)
        + text("obrigado", MONO(500), 16, cx, 196, MUTED, "middle", 0.3)
        + text("pela visita ♪", MONO(500), 16, cx, 218, MUTED, "middle", 0.3)
        + f'<rect x="1.25" y="1.25" width="{W - 2.5}" height="{H - 2.5}" rx="23" fill="none" stroke="url(#duo)" stroke-width="2" stroke-opacity=".7"/>'
    )
    write("m/footer.svg", svg(W, H, "Aprender é um processo contínuo. Obrigado pela visita!", css, defs, body))


def build_stats():
    cal = fetch_calendar()
    stats_d(cal)
    stats_m(cal)


def both(*fns):
    return lambda: [f() for f in fns]


BUILDERS = {"hero": both(build_hero, build_hero_m), "headers": both(build_headers, build_headers_m),
            "chips": build_chips, "projects": both(build_projects, build_projects_m),
            "stats": build_stats, "footer": both(build_footer, build_footer_m)}

if __name__ == "__main__":
    targets = sys.argv[1:] or list(BUILDERS)
    for t in targets:
        print(f"[{t}]")
        BUILDERS[t]()
