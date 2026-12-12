"""Cuadros de cámara SINTÉTICOS: una obra (o dos) colgada en una pared, con rotación, brillo y desenfoque."""
import numpy as np
from PIL import Image, ImageFilter


def wall(w=720, h=1280, seed=0):
    rng = np.random.default_rng(seed)
    base = np.array([232, 229, 222], float) + rng.normal(0, 2, (h, w, 3))
    base *= np.linspace(1.0, 0.9, w)[None, :, None]
    return Image.fromarray(np.clip(base, 0, 255).astype("uint8"))


def place(bg, art, cx, height, rot=0.0, bright=1.0, blur=0.0):
    art = art.convert("RGB")
    s = min(height / art.height, 0.85 * bg.width / art.width)
    art = art.resize((max(1, int(art.width * s)), max(1, int(art.height * s))))
    framed = Image.new("RGB", (art.width + 24, art.height + 24), (30, 28, 26))
    framed.paste(art, (12, 12))
    if rot:
        framed = framed.rotate(rot, expand=True, fillcolor=(232, 229, 222))
    framed = Image.fromarray(np.clip(np.asarray(framed, float) * bright, 0, 255).astype("uint8"))
    if blur:
        framed = framed.filter(ImageFilter.GaussianBlur(blur))
    bg.paste(framed, (int(cx - framed.width / 2), int((bg.height - framed.height) / 2)))
    return bg
