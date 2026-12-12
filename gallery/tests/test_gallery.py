"""Pruebas del modo galería (agent/gallery.py + gallery/tools). Corre con:
    gallery/tests/run_tests.sh      (usa un venv con opencv; los tests visuales se omiten si no hay cv2)
"""
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageFilter

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "agent"))
sys.path.insert(0, str(REPO / "gallery/tools"))

import build_inventory as bi  # noqa: E402
import framesim  # noqa: E402
import gallery as G  # noqa: E402

EXAMPLE = REPO / "gallery/data_ejemplo"


@pytest.fixture(scope="module")
def inv():
    bi.build(REPO / "gallery/inventario/inventario_ejemplo.csv", REPO / "gallery/inventario/fotos_ejemplo",
             EXAMPLE, "Galería de EJEMPLO", "", True)
    return G.Inventory.load(EXAMPLE)


# ---------------------------------------------------------------- inventario / búsqueda
def test_loads_example(inv):
    assert len(inv.artworks) == 8 and inv.is_example
    assert inv.get("ej 01").title.startswith("Marea azul")
    assert inv.get("ej-03").reserved and inv.get("EJ-05").sold


def test_money():
    assert G.money(18500) == "$18,500 MXN" and G.money(950) == "$950 MXN" and G.money(1234567) == "$1,234,567 MXN"


@pytest.mark.parametrize("q", ["EJ-02", "ej 02", "ej02", "la EJ 02 por favor"])
def test_code_variants(inv, q):
    assert inv.search(q)[0][0].id == "EJ-02"


def test_title_accent_insensitive(inv):
    assert inv.search("ambar")[0][0].id == "EJ-02"
    assert inv.search("cuanto cuesta bosque quieto")[0][0].id == "EJ-03"


def test_filters(inv):
    ids = {w.id for w, _ in inv.search("", max_price=15000, only_available=True, limit=20)}
    assert ids == {"EJ-04", "EJ-07", "EJ-08"}
    assert {w.id for w, _ in inv.search("", artist="ejemplo c", limit=20)} == {"EJ-05", "EJ-06"}


def test_unknown_not_invented(inv):
    text, card = inv.lookup("Picasso")
    assert "No encontré" in text and card is None


def test_lookup_has_price_example_flag_and_private_block(inv):
    text, w = inv.lookup("EJ-01")
    assert "$18,500 MXN" in text and "DATOS DE EJEMPLO" in text and "[PRIVADO" in text and "$15,000 MXN" in text
    assert w.id == "EJ-01"


def test_sold_reserved_flagged(inv):
    assert "VENDIDA" in inv.lookup("EJ-05")[0] and "APARTADA" in inv.lookup("EJ-03")[0]


def test_lookup_needs_something(inv):
    assert inv.lookup()[1] is None and "Falta" in inv.lookup()[0]


def test_filter_only_lists_not_card(inv):
    text, w = inv.lookup(max_price_mxn=15000, only_available=True)
    assert w is None and text.count("\n- ") == 3


def test_card_never_leaks_private(inv):
    w = inv.get("EJ-01")
    s = json.dumps(G.artwork_card(inv, w), ensure_ascii=False)
    assert "$18,500 MXN" in s and "15000" not in s and "15,000" not in s and "privad" not in s.lower()
    assert len(s) < 16_000


def test_prompt(inv):
    p = G.system_instruction(inv)
    assert "NUNCA inventes precios" in p and "$18,500 MXN" in p and "VENDIDA" in p and "DATOS DE EJEMPLO" in p
    assert "$15,000" not in p  # el precio mínimo nunca va en el prompt permanente


def test_region_parse():
    assert [G.parse_region(x) for x in ("izquierda", "Derecha", "center", None, "xx")] == ["left", "right", "center", "full", "full"]


def test_assess_confidence():
    assert G.assess([("A", 80), ("B", 5)]).confidence == "alta"
    assert G.assess([("A", 25), ("B", 10)]).confidence == "media"
    assert G.assess([("A", 40), ("B", 38)]).confidence == "baja"
    assert G.assess([("A", 3), ("B", 1)]).confidence == "baja"
    assert G.assess([]).confidence == "baja"


def test_identify_text_low_confidence_shows_no_price_card(inv):
    text, card = G.identify_text(inv, G.MatchResult([("EJ-06", 12), ("EJ-01", 11)], "baja"))
    assert card is None and "CONFIANZA BAJA" in text and "PRECIO:" not in text


def test_identify_text_unavailable(inv):
    text, card = G.identify_text(inv, None)
    assert card is None and "cartela" in text


def test_identify_text_high(inv):
    text, card = G.identify_text(inv, G.MatchResult([("EJ-06", 80), ("EJ-01", 4)], "alta"))
    assert card.id == "EJ-06" and "$27,500 MXN" in text


# ---------------------------------------------------------------- build_inventory
def test_build_rejects_bad_rows(tmp_path):
    csv = tmp_path / "i.csv"
    csv.write_text("id,title,artist,price_mxn,availability,photo\n"
                   "A1,T,X,abc,disponible,\nA1,T2,X,100,disponible,\nA3,T3,X,100,regalada,\nA4,T4,X,500,disponible,nada.jpg\n",
                   encoding="utf-8")
    _, errors, _, written = bi.build(csv, tmp_path, tmp_path / "out")
    assert written == [] and not (tmp_path / "out").exists()
    joined = "\n".join(errors)
    assert "precio no válido" in joined and "duplicado" in joined and "availability" in joined and "foto no encontrada" in joined


def test_build_accepts_price_formats():
    assert [bi.parse_price(x) for x in ("$18,500", "18 500 MXN", "18500.00", "18.500", "")] == [18500, 18500, 18500, 18500, None]


def test_build_min_price_above_price_is_error(tmp_path):
    csv = tmp_path / "i.csv"
    csv.write_text("id,title,artist,price_mxn,min_price_mxn\nA1,T,X,100,200\n", encoding="utf-8")
    assert any("mínimo" in e for e in bi.build(csv, tmp_path, tmp_path / "o")[1])


# ---------------------------------------------------------------- reconocimiento visual (SIFT real)
cv = pytest.mark.skipif(G.cv2 is None, reason="opencv no instalado")


@pytest.fixture(scope="module")
def matcher(inv):
    return G.Matcher(inv)


def refs(inv):
    return {w.id: Image.open(EXAMPLE / w.photo).convert("RGB") for w in inv.artworks}


@cv
def test_one_work_per_frame_never_wrong_when_confident(inv, matcher):
    rng = np.random.default_rng(7)
    ok = total = 0
    for wid, art in refs(inv).items():
        for _ in range(3):
            frame = framesim.place(framesim.wall(seed=int(rng.integers(1e6))), art, cx=int(rng.integers(300, 420)),
                                   height=int(rng.integers(600, 980)), rot=float(rng.uniform(-6, 6)),
                                   bright=float(rng.uniform(0.7, 1.15)), blur=float(rng.uniform(0, 1.6)))
            r = matcher.identify(frame, "full")
            total += 1
            good = r.best is not None and r.best[0] == wid
            ok += good
            assert good or r.confidence == "baja", f"error con confianza {r.confidence}: esperado {wid}, obtuvo {r.best}"
    assert ok / total >= 0.7, f"{ok}/{total}"  # las fallas deben ser "baja" (obras de ejemplo muy lisas)


@cv
def test_left_right_regions(inv, matcher):
    R = refs(inv)
    for L, Rr in [("EJ-01", "EJ-06"), ("EJ-02", "EJ-04"), ("EJ-07", "EJ-08")]:
        frame = framesim.wall(1280, 720, seed=3)
        frame = framesim.place(frame, R[L], cx=300, height=480, rot=2, bright=0.95)
        frame = framesim.place(frame, R[Rr], cx=980, height=480, rot=-2, bright=0.9)
        assert matcher.identify(frame, "left").best[0] == L
        assert matcher.identify(frame, "right").best[0] == Rr


@cv
def test_stranger_artwork_is_not_confident(inv, matcher):
    stranger = Image.fromarray((np.random.default_rng(99).random((900, 700, 3)) * 255).astype("uint8")).filter(ImageFilter.GaussianBlur(25))
    frame = framesim.place(framesim.wall(seed=5), stranger, cx=360, height=800)
    assert matcher.identify(frame, "full").confidence == "baja"


@cv
def test_empty_wall_is_not_confident(inv, matcher):
    assert matcher.identify(framesim.wall(seed=9), "full").confidence == "baja"


# ---------------------------------------------------------------- disponibilidad vacía = "no registrada"
def test_empty_availability_is_not_registered(tmp_path):
    csv = tmp_path / "i.csv"
    csv.write_text("id,title,artist,price_mxn,availability,size_cm,price_note\n"
                   "N1,Obra N1,Artista X,1000,,20 x 30,+ IVA; precio por pieza (c/u)\n"
                   "N2,Obra N2,Artista X,2000,vendida,Papel: 80 x 75 cm,\n", encoding="utf-8")
    out = tmp_path / "out"
    _, errors, warnings, _ = bi.build(csv, tmp_path, out, "Galería Test")
    assert not errors
    assert any("sin disponibilidad" in w for w in warnings)
    data = json.loads((out / "gallery_inventory.json").read_text(encoding="utf-8"))
    n1 = next(a for a in data["artworks"] if a["id"] == "N1")
    assert "availability" not in n1  # no se inventa "disponible"
    inv = G.Inventory.load(out)
    w = inv.get("N1")
    text = inv.detail(w)
    assert not w.status_known and w.availability is None
    assert "no registrada" in text and "ESTADO: disponible" not in text
    assert "(+ IVA; precio por pieza (c/u))" in text and "Medidas: 20 x 30 cm." in text
    card = G.artwork_card(inv, w)
    assert {"label": "Estado", "value": "No registrada"} in card["facts"]
    assert "Disponible" not in json.dumps(card, ensure_ascii=False)
    assert "no registrada" in G.system_instruction(inv)
    assert inv.get("N2").sold and "Medidas: Papel: 80 x 75 cm." in inv.detail(inv.get("N2"))
