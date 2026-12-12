#!/usr/bin/env python3
"""Simulación con el inventario REAL: las fotos del catálogo como cuadros de cámara + perturbaciones.

Variantes por obra (sobre una pared sintética 720x1280, como un video vertical de teléfono):
  suave   : rotación ±5°, brillo 0.85-1.15, blur leve
  recorte : se ve solo una parte (recorte del 12-20% por lado)
  dura    : rotación ±15°, luz baja (0.65-0.8), blur 1.5, ruido
  lejos   : la obra a ~35% del alto del cuadro, luz alta, ruido
Además: paredes vacías y obras "fuera de inventario" (se quita la obra del índice y se mira su foto).
Mide: acierto (mejor coincidencia = la obra correcta), % que dice alta / media / baja, errores con confianza alta.
Uso: python3 gallery/tools/simulate_real.py [--data gallery/data] [--workers 4] [--json out.json]
"""
import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from PIL import Image

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "agent"))
sys.path.insert(0, str(Path(__file__).parent))
import framesim  # noqa: E402
import gallery as G  # noqa: E402

VARIANTS = ("suave", "recorte", "dura", "lejos")
_inv = _m = None


def noise(img, sigma, rng):
    a = np.asarray(img, float) + rng.normal(0, sigma, (img.height, img.width, 1))
    return Image.fromarray(np.clip(a, 0, 255).astype("uint8"))


def make_frame(art, variant, seed):
    rng = np.random.default_rng(seed)
    bg = framesim.wall(seed=seed)
    if variant == "suave":
        return framesim.place(bg, art, 360, 820, rot=float(rng.uniform(-5, 5)), bright=float(rng.uniform(0.85, 1.15)), blur=0.8)
    if variant == "recorte":
        w, h = art.size
        l, r, t, b = (rng.uniform(0.12, 0.20) for _ in range(4))
        part = art.crop((int(w * l), int(h * t), int(w * (1 - r)), int(h * (1 - b))))
        return framesim.place(bg, part, 360, 820, rot=float(rng.uniform(-3, 3)), bright=float(rng.uniform(0.9, 1.1)), blur=0.8)
    if variant == "dura":
        f = framesim.place(bg, art, 360, 760, rot=float(rng.choice([-1, 1]) * rng.uniform(10, 15)), bright=float(rng.uniform(0.65, 0.8)), blur=1.5)
        return noise(f, 6, rng)
    f = framesim.place(bg, art, 360, 450, rot=float(rng.uniform(-6, 6)), bright=float(rng.uniform(1.05, 1.2)), blur=0.8)
    return noise(f, 5, rng)


def init(data):
    global _inv, _m
    _inv = G.Inventory.load(data)
    _m = G.Matcher(_inv)


def work(args):
    wid, photo = args
    art = Image.open(_inv.base_dir / photo).convert("RGB")
    out = []
    for i, v in enumerate(VARIANTS):
        res = _m.identify(make_frame(art, v, seed=1000 + i), "full")
        best = res.best[0] if res and res.best else None
        out.append(dict(id=wid, variant=v, best=best, inl=res.best[1] if res and res.best else 0,
                        second=res.ranked[1] if res and len(res.ranked) > 1 else None, conf=res.confidence if res else "baja"))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=REPO / "gallery/data")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--holdout", type=int, default=12)
    a = ap.parse_args()
    inv = G.Inventory.load(a.data)
    jobs = [(w.id, w.photo) for w in inv.artworks if w.photo]
    t0 = time.time()
    with Pool(a.workers, initializer=init, initargs=(a.data,)) as p:
        rows = [r for chunk in p.map(work, jobs, chunksize=4) for r in chunk]
    print(f"{len(jobs)} obras x {len(VARIANTS)} variantes = {len(rows)} cuadros en {time.time() - t0:.0f}s")

    def ok(r):
        return r["best"] == r["id"]

    def summary(rs, label):
        n = len(rs)
        c = Counter((r["conf"], ok(r)) for r in rs)
        hit = sum(ok(r) for r in rs)
        unsure = sum(1 for r in rs if r["conf"] != "alta")
        print(f"{label:9s} n={n:4d} acierto top1={hit / n:6.1%} | alta: {c[('alta', True)]} ok/{c[('alta', False)]} mal | "
              f"media: {c[('media', True)]} ok/{c[('media', False)]} mal | baja: {c[('baja', True)]} ok/{c[('baja', False)]} mal | "
              f"dice 'no seguro' (media+baja)={unsure / n:5.1%}")

    summary(rows, "TOTAL")
    for v in VARIANTS:
        summary([r for r in rows if r["variant"] == v], v)
    # lo que importa en venta: ¿se equivoca con confianza alta?
    wrong_hi = [r for r in rows if r["conf"] == "alta" and not ok(r)]
    print(f"\nERRORES CON CONFIANZA ALTA: {len(wrong_hi)}")
    for r in wrong_hi[:15]:
        print("  ", r["id"], r["variant"], "->", r["best"], r["inl"], "2da:", r["second"])
    wrong_all = [r for r in rows if not ok(r)]
    print(f"Errores (cualquier confianza): {len(wrong_all)}; por obra:", dict(Counter(r["id"] for r in wrong_all).most_common(12)))

    # obras casi idénticas entre sí (pares que se confunden)
    conf_pairs = Counter((r["id"], r["best"]) for r in wrong_all if r["best"])
    print("pares más confundidos:", conf_pairs.most_common(8))

    # negativos: pared vacía
    m = G.Matcher(inv)
    neg = [m.identify(framesim.wall(seed=s), "full") for s in range(20, 30)]
    neg_conf = Counter(r.confidence for r in neg)
    print("\nPared vacía x10:", dict(neg_conf))

    # fuera de inventario: se quita la obra del índice y se mira su foto
    rng = np.random.default_rng(7)
    hold = [w for w in inv.artworks if w.photo]
    hold = [hold[i] for i in rng.choice(len(hold), a.holdout, replace=False)]
    ids = {w.id for w in hold}
    sub = G.Inventory({"gallery": {"name": inv.name}, "artworks": [w.__dict__ for w in inv.artworks if w.id not in ids]}, inv.base_dir)
    ms = G.Matcher(sub)
    c2 = Counter()
    bad = []
    for w in hold:
        res = ms.identify(make_frame(Image.open(inv.base_dir / w.photo).convert("RGB"), "suave", 5), "full")
        c2[res.confidence] += 1
        if res.confidence == "alta":
            bad.append((w.id, res.best))
    print(f"Obra FUERA de inventario x{len(hold)} (debería ser baja/media, nunca alta):", dict(c2), "alta=", bad)
    if a.json:
        a.json.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
