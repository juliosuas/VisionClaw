#!/usr/bin/env python3
"""Genera 8 imágenes abstractas SINTÉTICAS (marcadas EJEMPLO) para probar el modo galería.
No son obras ni artistas reales. Determinista (semilla fija)."""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "inventario" / "fotos_ejemplo")
OUT.mkdir(parents=True, exist_ok=True)

SIZES = {  # (ancho, alto): distintas proporciones, como obras reales
    "EJ-01": (900, 1200), "EJ-02": (1200, 900), "EJ-03": (1000, 1000), "EJ-04": (800, 1200),
    "EJ-05": (1200, 800), "EJ-06": (900, 900), "EJ-07": (900, 1200), "EJ-08": (1200, 900),
}


def canvas(w, h, c0, c1, vertical=True):
    n = h if vertical else w
    t = np.linspace(0, 1, n)
    a = np.array(c0, float)
    b = np.array(c1, float)
    line = a[None, :] + (b - a)[None, :] * t[:, None]  # (n, 3)
    if vertical:
        arr = np.broadcast_to(line[:, None, :], (h, w, 3))
    else:
        arr = np.broadcast_to(line[None, :, :], (h, w, 3))
    return Image.fromarray(arr.astype("uint8"))


def make(i, key, w, h):
    rng = np.random.default_rng(1000 + i)
    palettes = [
        ((10, 40, 120), (120, 200, 230)), ((200, 60, 30), (250, 210, 90)), ((20, 90, 50), (190, 230, 120)),
        ((70, 20, 90), (240, 150, 200)), ((230, 230, 225), (40, 40, 45)), ((250, 180, 40), (30, 120, 160)),
        ((120, 30, 30), (20, 20, 30)), ((60, 140, 140), (250, 240, 200)),
    ]
    c0, c1 = palettes[i]
    img = canvas(w, h, c0, c1, vertical=(i % 2 == 0))
    d = ImageDraw.Draw(img)
    kind = i % 4
    for _ in range(14):
        col = tuple(int(x) for x in rng.integers(0, 255, 3))
        x0, y0 = int(rng.integers(0, w)), int(rng.integers(0, h))
        s = int(rng.integers(w // 12, w // 3))
        if kind == 0:
            d.ellipse([x0, y0, x0 + s, y0 + s], fill=col)
        elif kind == 1:
            d.rectangle([x0, y0, x0 + s, y0 + s // 2], fill=col)
        elif kind == 2:
            d.line([x0, y0, int(rng.integers(0, w)), int(rng.integers(0, h))], fill=col, width=s // 8 + 2)
        else:
            d.polygon([(x0, y0), (x0 + s, y0 + s // 3), (x0 + s // 2, y0 + s)], fill=col)
    d.text((12, h - 24), "EJEMPLO - imagen sintetica, no es una obra real", fill=(255, 255, 255))
    img.save(OUT / f"{key}.jpg", quality=90)


for i, (key, (w, h)) in enumerate(SIZES.items()):
    make(i, key, w, h)
print(f"{len(SIZES)} imágenes de ejemplo en {OUT}")
