#!/usr/bin/env python3
"""Simulación en la caja: cuadro de cámara -> reconocimiento (SIFT real del agente) -> texto que recibe el modelo.

Lo REAL: agent/gallery.py (búsqueda, tarjetas, ranking SIFT+RANSAC, textos). Lo SIMULADO: la cámara (cuadros
sintéticos con pared, marco, rotación, brillo y desenfoque). NO incluye voz, Gemini Live ni los lentes.
Uso:  python3 gallery/tools/simulate_demo.py   (necesita opencv-python-headless, numpy, pillow)
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "agent"))
sys.path.insert(0, str(Path(__file__).parent))
import framesim  # noqa: E402
import gallery as G  # noqa: E402
import build_inventory as bi  # noqa: E402

bi.build(REPO / "gallery/inventario/inventario_ejemplo.csv", REPO / "gallery/inventario/fotos_ejemplo",
         REPO / "gallery/data_ejemplo", "Galería de EJEMPLO", "", True)
inv = G.Inventory.load(REPO / "gallery/data_ejemplo")
m = G.Matcher(inv)
art = {w.id: Image.open(inv.base_dir / w.photo).convert("RGB") for w in inv.artworks}

print("=== 1) Julio mira UNA obra y pregunta '¿cuánto cuesta esta?' -> identify_artwork ===")
frame = framesim.place(framesim.wall(seed=11), art["EJ-07"], cx=360, height=820, rot=-3, bright=0.9, blur=0.8)
text, w = G.identify_text(inv, m.identify(frame, "full"))
print(text, "\n-> tarjeta en pantalla:", json.dumps(G.artwork_card(inv, w), ensure_ascii=False) if w else "(ninguna)")

print("\n=== 2) Dos obras en vista: 'la de la izquierda' / 'la de la derecha' ===")
two = framesim.place(framesim.place(framesim.wall(1280, 720, seed=3), art["EJ-02"], 300, 480), art["EJ-08"], 980, 480)
for region in ("left", "right"):
    r = m.identify(two, region)
    print(f"region={region}: {r.best} confianza={r.confidence}")

print("\n=== 3) Pared vacía / obra que no está en el inventario: NO debe afirmar nada ===")
for label, f in (("pared vacía", framesim.wall(seed=2)),):
    print(label, "->", G.identify_text(inv, m.identify(f, "full"))[0])

print("\n=== 4) Consultas por voz -> lookup_artwork ===")
for q in ({"query": "cuánto cuesta Ámbar"}, {"max_price_mxn": 15000, "only_available": True}, {"query": "EJ-05"}, {"query": "Picasso"}):
    print("\n>", json.dumps(q, ensure_ascii=False))
    print(inv.lookup(**q)[0])
