"""Recorta a folha de chibis (fundo chroma-key verde) em PNGs transparentes.

    python tools/cut_stickers.py

Entrada : Assets/art/stickers-source.jpg  (grade 3x2 gerada no Gemini)
Saida   : Assets/art/chibi-*.webp         (um WebP com alfa por sticker)
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
ART = ROOT / "Assets" / "art"
NAMES = [["miku-wave", "miku-laptop", "miku-sing"],
         ["teto-baguette", "teto-laptop", "teto-peace"]]
MAX_SIDE = 512  # lado maior do WebP final


def bands(profile, min_gap=12):
    """Faixas contiguas onde ha conteudo, separadas por vaos vazios."""
    on = profile > 0
    out, start, gap = [], None, 0
    for i, v in enumerate(on):
        if v:
            if start is None:
                start = i
            gap = 0
        elif start is not None:
            gap += 1
            if gap >= min_gap:
                out.append((start, i - gap + 1))
                start, gap = None, 0
    if start is not None:
        out.append((start, len(on)))
    return out


def main():
    src = Image.open(ART / "stickers-source.jpg").convert("RGB")
    px = np.asarray(src).astype(np.float32)
    r, g, b = px[..., 0], px[..., 1], px[..., 2]

    # cor real do fundo: mediana dos pixels claramente verdes
    green = g - np.maximum(r, b)
    bg = np.median(px[green > 120], axis=0)
    g0 = bg[1] - max(bg[0], bg[2])

    # matte suave: 0 = fundo, 1 = sticker
    alpha = 1.0 - np.clip((green - 0.10 * g0) / (0.72 * g0), 0, 1)

    # remove a mistura com o verde nas bordas (unmix) e limita o spill
    a = np.clip(alpha, 0.05, 1)[..., None]
    fg = np.clip((px - (1 - a) * bg) / a, 0, 255)
    near_edge = np.asarray(
        Image.fromarray((alpha < 0.98).astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(9))
    ) > 0
    lim = np.maximum(fg[..., 0], fg[..., 2])
    fg[..., 1] = np.where(near_edge, np.minimum(fg[..., 1], lim), fg[..., 1])

    # encolhe 1px o alfa para tirar a franja do JPEG e suaviza
    am = Image.fromarray((alpha * 255).astype(np.uint8))
    am = am.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.7))
    rgba = np.dstack([fg, np.asarray(am, dtype=np.float32)]).astype(np.uint8)

    solid = (np.asarray(am) > 128).astype(np.uint8)
    rows = [bd for bd in bands(solid.sum(axis=1)) if bd[1] - bd[0] > 200]
    assert len(rows) == 2, rows
    for ri, (y0, y1) in enumerate(rows):
        cols = [bd for bd in bands(solid[y0:y1].sum(axis=0), min_gap=40) if bd[1] - bd[0] > 200]
        assert len(cols) == 3, cols
        for ci, (x0, x1) in enumerate(cols):
            cell = solid[y0:y1, x0:x1]
            ys = np.where(cell.sum(axis=1) > 0)[0]
            pad = 10
            box = (max(x0 - pad, 0), max(y0 + ys[0] - pad, 0),
                   min(x1 + pad, src.width), min(y0 + ys[-1] + pad, src.height))
            im = Image.fromarray(rgba, "RGBA").crop(box)
            s = MAX_SIDE / max(im.size)
            if s < 1:
                im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
            out = ART / f"chibi-{NAMES[ri][ci]}.webp"
            im.save(out, "WEBP", quality=92, method=6, exact=False)
            print(out.name, im.size, f"{out.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
