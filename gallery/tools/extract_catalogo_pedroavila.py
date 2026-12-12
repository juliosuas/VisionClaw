#!/usr/bin/env python3
"""Catálogo PDF de Galería Pedro Ávila ("LA MEXICANA", 138 págs, Canva) -> inventario.csv + una foto por pieza.

Uso (desde la raíz del repo):
  python3 gallery/tools/extract_catalogo_pedroavila.py --pdf gallery/pdf/catalogo.pdf
Solo usa datos impresos en el PDF. Disponibilidad, precio mínimo y notas privadas quedan vacíos.
El artista sale de la página de biografía anterior; en objetos de diseño (págs 121-138) se usa la marca o
diseñador impreso (o "sin creador indicado"). Las fotos son recortes de la página renderizada (regiones visibles).
"""
import argparse, csv, itertools, re, sys
from pathlib import Path
import cv2, numpy as np, pymupdf

REPO = Path(__file__).resolve().parents[2]
PRICE = re.compile(r"\$\s*\d")
COLUMNS = ["id", "placard_code", "title", "artist", "year", "medium", "size_cm", "price_mxn", "availability", "story",
           "artist_bio", "photo", "location", "min_price_mxn", "private_notes", "visual_description",
           "price_note", "catalog_notes"]
DESIGN_PAGES = range(121, 139)
SPLIT_X = {137: 310}                     # dos fichas lado a lado
DESC_PAGES = {59: 60, 61: 62, 63: 64, 65: 66}   # obra de Guadalupe Valdés -> página con su texto
UNION = {16, 26, 27, 31, 32, 69, 97, 100, 104, 121}  # varias fotos = una sola ficha: se recorta el conjunto
ARTIST_NAME = {102: "Luasul (Saúl Escobar y Lua)", 116: "Andy Warhol (impresiones Sunday B. Morning)"}


def page_lines(page):
    out = []
    for b in page.get_text("dict")["blocks"]:
        if b["type"] != 0:
            continue
        for l in b["lines"]:
            t = "".join(s["text"] for s in l["spans"]).strip()
            if not t:
                continue
            s = l["spans"][0]
            x0, y0, x1, y1 = l["bbox"]
            out.append(dict(t=re.sub(r"\s+", " ", t), x0=x0, y0=y0, x1=x1, y1=y1, size=s["size"], bold="Bold" in s["font"]))
    return out


def find_artists(doc):
    res = []
    for pi, page in enumerate(doc):
        L = page_lines(page)
        if not L or any(PRICE.search(l["t"]) for l in L):
            continue
        heads = [l for l in L if l["size"] >= 20]
        if not heads:
            continue
        heads.sort(key=lambda h: h["y0"])
        name = " ".join(h["t"] for h in heads)
        country, paras = "", []
        for l in sorted((l for l in L if l["size"] < 20), key=lambda l: (round(l["y0"]), l["x0"])):
            if not country and len(l["t"]) < 30 and l["y0"] < heads[0]["y1"] + 40:
                country = l["t"]
            else:
                paras.append(l["t"])
        bio = re.sub(r"^-\s*", "", " ".join(paras)).strip()
        disp = ARTIST_NAME.get(pi + 1) or name.title()
        res.append(dict(page=pi + 1, name=disp, country=country, bio=bio))
    return res


def artist_for(artists, page):
    cur = None
    for a in artists:
        if a["page"] < page:
            cur = a
    return cur


def split_groups(lines, page_no):
    lines = sorted(lines, key=lambda l: (round(l["y0"]), l["x0"]))
    cols = [lines]
    tl = [l for l in lines if l["bold"] and l["size"] >= 14.9]
    sx = SPLIT_X.get(page_no)
    for a, b in itertools.combinations(tl, 2):   # dos títulos a la misma altura = dos columnas
        if abs(a["y0"] - b["y0"]) < 8 and abs((a["x0"] + a["x1"]) / 2 - (b["x0"] + b["x1"]) / 2) > 100:
            sx = ((a["x0"] + a["x1"]) / 2 + (b["x0"] + b["x1"]) / 2) / 2
    if sx:
        cols = [[l for l in lines if (l["x0"] + l["x1"]) / 2 < sx], [l for l in lines if (l["x0"] + l["x1"]) / 2 >= sx]]
    groups = []
    for col in cols:
        cur = None
        for l in col:
            is_title = l["bold"] and l["size"] >= 14.9
            if is_title:
                if cur is None or cur["body"]:
                    cur = dict(title=[l], body=[])
                    groups.append(cur)
                else:
                    cur["title"].append(l)
            elif cur is not None:
                cur["body"].append(l)
    return groups


def parse_price(t):
    m = re.search(r"\$\s*([\d][\d,.\s]*)", t)
    raw = re.sub(r"\s", "", m.group(1))
    num = raw.replace(",", "")
    num = num.rstrip(".")
    return int(round(float(num)))


SIZE_RE = re.compile(r"\d\s*cm|\d\s*[xX×]\s*\d|^Medidas variables")
NOTE_RE = re.compile(r"edici[oó]n|^Edition|Serie limitada|Conjunto de|Set de|^Tr[ií]ptico$|^\(Tr[ií]ptico|Apto para|Pieza única|^LUASUL", re.I)


def parse_group(g, page_no):
    title = " ".join(l["t"] for l in g["title"])
    d = dict(title=title, medium=[], medium_extra=[], size=[], year="", price=None, each=False, iva=False, mxn=True,
             notes=[], brand=None, designer=None, after=[])
    state = "pre"
    seen_price = False
    for l in g["body"]:
        t = l["t"]
        if seen_price:
            if re.match(r"^\+\s*IVA", t):
                d["iva"] = True
            else:
                d["after"].append(t)
            continue
        if PRICE.search(t):
            d["price"] = parse_price(t)
            d["each"] = "c/u" in t
            d["mxn"] = "MXN" in t
            seen_price = True
            continue
        if re.match(r"^\+\s*IVA", t):
            d["iva"] = True
            continue
        if re.fullmatch(r"(19|20)\d{2}", t):
            d["year"] = t
            continue
        if re.fullmatch(r"\(\d+\.\d+\)", t):
            d["title"] += " " + t
            continue
        if t.startswith("Diseñador:"):
            d["designer"] = t.split(":", 1)[1].strip()
            continue
        if t in ("Lucie Kaas", "Norman Copenhagem"):
            d["brand"] = t
            continue
        if NOTE_RE.search(t) and not (SIZE_RE.search(t) and "Pieza" in t):
            d["notes"].append(t)
            continue
        if SIZE_RE.search(t) or (d["size"] and (t.startswith("diámetro") or d["size"][-1].endswith("en papel"))):
            if d["size"] and re.match(r"^\d", t) and d["size"][-1].rstrip().endswith("cm"):
                d["size"][-1] += ";"
            d["size"].append(re.sub(r"^Medidas:\s*", "", t))
            state = "size"
            continue
        if "Pieza única" in t:
            d["notes"].append(t)
            continue
        (d["medium_extra"] if state == "size" else d["medium"]).append(re.sub(r"^(Material|Técnica):\s*", "", t) if state != "size" else t)
    med = " ".join(d["medium"]).strip()
    if d["medium_extra"]:
        med = (med + "; " if med else "") + "; ".join(d["medium_extra"])
    d["medium"] = med
    d["size"] = " ".join(d["size"]).replace("cm cm", "cm").strip()
    return d


# --------------------------------------------------------------------------- fotos
def regions(page, z=50 / 72):
    pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
    im = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3).copy()
    for b in page.get_text("dict")["blocks"]:
        if b["type"] != 0:
            continue
        x0, y0, x1, y1 = [int(v * z) for v in b["bbox"]]
        im[max(0, y0 - 3):y1 + 3, max(0, x0 - 3):x1 + 3] = 255
    g = cv2.cvtColor(im, cv2.COLOR_RGB2GRAY)
    mask = cv2.dilate((g < 243).astype(np.uint8) * 255, np.ones((5, 5), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    out = [[x / z, y / z, (x + w) / z, (y + h) / z] for x, y, w, h, a in stats[1:] if a >= 150]
    keep = []
    for i, r in enumerate(out):   # descarta regiones contenidas en otra (marcos, paspartús)
        inside = any(j != i and o[0] <= r[0] + 3 and o[1] <= r[1] + 3 and o[2] >= r[2] - 3 and o[3] >= r[3] - 3
                     and (o[2] - o[0]) * (o[3] - o[1]) > (r[2] - r[0]) * (r[3] - r[1]) for j, o in enumerate(out))
        if not inside:
            keep.append(r)
    return keep


def cost(cap, reg):
    cy, cx = (cap[1] + cap[3]) / 2, (cap[0] + cap[2]) / 2
    ry, rx = (reg[1] + reg[3]) / 2, (reg[0] + reg[2]) / 2
    return abs(cy - ry) + 0.3 * abs(cx - rx)


def assign(caps, regs):
    """-> lista (por ficha) de regiones asignadas."""
    out = [[] for _ in caps]
    if not regs:
        return out
    if len(caps) == len(regs) and len(caps) <= 5:
        best = min(itertools.permutations(range(len(regs))), key=lambda p: sum(cost(caps[i], regs[p[i]]) for i in range(len(caps))))
        for i, j in enumerate(best):
            out[i].append(regs[j])
        return out
    for r in regs:
        i = min(range(len(caps)), key=lambda i: cost(caps[i], r))
        out[i].append(r)
    return out


def area(r):
    return (r[2] - r[0]) * (r[3] - r[1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=REPO / "gallery/inventario")
    ap.add_argument("--dpi", type=int, default=200)
    ap.add_argument("--no-photos", action="store_true")
    a = ap.parse_args()
    doc = pymupdf.open(a.pdf)
    artists = find_artists(doc)
    fotos = a.out / "fotos"
    fotos.mkdir(parents=True, exist_ok=True)
    for f in fotos.glob("*.jpg"):
        f.unlink()
    rows, report = [], []
    n = 0
    z = a.dpi / 72
    for pi, page in enumerate(doc):
        pg = pi + 1
        L = page_lines(page)
        if not any(PRICE.search(l["t"]) for l in L):
            continue
        groups = split_groups(L, pg)
        caps = [[min(l["x0"] for l in g["title"] + g["body"]), min(l["y0"] for l in g["title"] + g["body"]),
                 max(l["x1"] for l in g["title"] + g["body"]), max(l["y1"] for l in g["title"] + g["body"])] for g in groups]
        regs = [] if a.no_photos else regions(page)
        asg = assign(caps, regs)
        for g, rs in zip(groups, asg):
            n += 1
            wid = f"PA-{n:03d}"
            d = parse_group(g, pg)
            design = pg in DESIGN_PAGES
            ar = artist_for(artists, pg)
            notes = list(d["notes"])
            bio = ""
            if design:
                t = d["title"]
                if d["designer"]:
                    artist = f"{d['designer']} (diseñador impreso en el catálogo)"
                elif d["brand"]:
                    artist = f"{d['brand']} (marca impresa en el catálogo)"
                elif "by Teresa Sapey" in t:
                    artist = "Teresa Sapey (según el título impreso)"
                elif "Jaime Hayon" in t:
                    artist = "Jaime Hayon (según el título impreso)"
                else:
                    artist = "Sin creador indicado en el catálogo (objeto de diseño)"
                notes.append("Objeto de diseño: el catálogo no trae biografía del creador")
            else:
                artist = ar["name"]
                bio = (ar["country"] + ". " if ar["country"] else "") + ar["bio"]
            story = []
            if pg in DESC_PAGES:
                txt = re.sub(r"\s+", " ", doc[DESC_PAGES[pg] - 1].get_text()).strip()
                story = [s for s in re.split(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚ\"“])", txt) if s]
            elif d["after"]:
                txt = " ".join(d["after"])
                story = [s for s in re.split(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚ\"“])", txt) if s]
            pn = []
            pn.append("+ IVA" if d["iva"] else "el catálogo no indica si incluye IVA")
            if d["each"]:
                pn.append("precio por pieza (c/u)")
            if not d["mxn"]:
                pn.append("el catálogo no escribe MXN")
            photo = ""
            if rs:
                if pg in UNION:
                    r = [min(x[0] for x in rs), min(x[1] for x in rs), max(x[2] for x in rs), max(x[3] for x in rs)]
                else:
                    r = max(rs, key=area)
                pad = 3
                clip = pymupdf.Rect(max(0, r[0] - pad), max(0, r[1] - pad), min(page.rect.width, r[2] + pad), min(page.rect.height, r[3] + pad))
                page.get_pixmap(matrix=pymupdf.Matrix(z, z), clip=clip, alpha=False).save(str(fotos / f"{wid}.jpg"), jpg_quality=90)
                photo = f"{wid}.jpg"
            row = dict(id=wid, placard_code="", title=d["title"], artist=artist, year=d["year"], medium=d["medium"],
                       size_cm=d["size"], price_mxn=d["price"] if d["price"] is not None else "", availability="",
                       story=" | ".join(story), artist_bio=bio, photo=photo, location="", min_price_mxn="",
                       private_notes="", visual_description="", price_note="; ".join(pn), catalog_notes="; ".join(notes))
            rows.append(row)
            report.append((wid, pg, len(g["title"]), len(rs), photo))
    with open(a.out / "inventario.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} piezas, {sum(1 for r in rows if r['photo'])} con foto, {len(artists)} artistas -> {a.out}")
    for r in rows:
        probs = [k for k in ("title", "medium", "size_cm", "price_mxn", "year") if not r[k]]
        if probs:
            print("  sin", ",".join(probs), "|", r["id"], r["title"][:40])


if __name__ == "__main__":
    sys.exit(main())
