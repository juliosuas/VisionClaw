#!/usr/bin/env python3
"""CSV de inventario + fotos  ->  gallery_inventory.json + fotos reducidas para la app.

Uso (desde la raíz del repo):
  python3 gallery/tools/build_inventory.py --csv gallery/inventario/inventario.csv \
      --photos gallery/inventario/fotos --gallery-name "Mi Galería"
  python3 gallery/tools/build_inventory.py --example      # datos de EJEMPLO

Escribe en gallery/data/ (o gallery/data_ejemplo/ con --example): esa carpeta es la que el agente lee
con GALLERY_DIR=<carpeta>.
Código de salida 1 si hay errores (precio inválido, id duplicado, foto faltante...): no escribe nada.
"""
import argparse
import csv
import json
import re
import shutil
import sys
import unicodedata
from pathlib import Path

from PIL import Image, ImageOps

REPO = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO / "gallery/data"
REQUIRED = ["id", "title", "artist", "price_mxn"]
AVAILABILITY = {"disponible": "disponible", "available": "disponible", "apartada": "apartada", "apartado": "apartada",
                "reservada": "apartada", "reserved": "apartada", "vendida": "vendida", "vendido": "vendida", "sold": "vendida"}


def fold(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn").strip()


def parse_price(raw):
    """'$18,500', '18 500 MXN', '18500.00' -> 18500. '' -> None. Texto raro -> ValueError."""
    raw = (raw or "").strip()
    if not raw:
        return None
    cleaned = re.sub(r"(?i)mxn|mn|pesos|\$|\s", "", raw)
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", cleaned):
        cleaned = cleaned.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", cleaned):
        cleaned = cleaned.replace(".", "")
    if not re.fullmatch(r"\d+(\.\d+)?", cleaned):
        raise ValueError(f"precio no válido: {raw!r}")
    return int(round(float(cleaned)))


def build(csv_path, photos_dir, out_dir, gallery_name="", notes="", example=False, max_side=800, extra_copy=None):
    errors, warnings = [], []
    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        headers = [h.strip() for h in (reader.fieldnames or [])]
        missing = [c for c in REQUIRED if c not in headers]
        if missing:
            return None, [f"Faltan columnas obligatorias: {', '.join(missing)}"], warnings, []
        rows = list(reader)

    artworks, seen, photos_used = [], set(), []
    no_availability = []
    for n, row in enumerate(rows, start=2):
        row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
        if not any(row.values()):
            continue
        wid = row.get("id", "")
        where = f"fila {n} ({wid or 'sin id'})"
        if not wid:
            errors.append(f"{where}: falta id")
            continue
        if fold(wid) in seen:
            errors.append(f"{where}: id duplicado")
            continue
        seen.add(fold(wid))
        for col in ("title", "artist"):
            if not row.get(col):
                errors.append(f"{where}: falta {col}")
        price = None
        try:
            price = parse_price(row.get("price_mxn", ""))
            if price is None:
                warnings.append(f"{where}: sin precio (el asistente dirá 'precio no registrado')")
        except ValueError as e:
            errors.append(f"{where}: {e}")
        floor = None
        try:
            floor = parse_price(row.get("min_price_mxn", ""))
        except ValueError as e:
            errors.append(f"{where}: min_price_mxn: {e}")
        if price is not None and floor is not None and floor > price:
            errors.append(f"{where}: el precio mínimo ({floor}) es mayor que el precio ({price})")
        # Vacío = "no registrada": NUNCA se asume "disponible" (el asistente no debe prometer una obra sin confirmar).
        availability = None
        if fold(row.get("availability", "")):
            availability = AVAILABILITY.get(fold(row["availability"]))
            if availability is None:
                errors.append(f"{where}: availability {row.get('availability')!r} no válida (disponible / apartada / vendida)")
        else:
            no_availability.append(wid)
        photo = row.get("photo", "")
        if photo:
            src = Path(photos_dir) / photo
            if not src.is_file():
                errors.append(f"{where}: foto no encontrada: {src}")
            else:
                photos_used.append((src, photo))
        else:
            warnings.append(f"{where}: sin foto (no se reconocerá visualmente; solo por cartela o por voz)")
        story = [s.strip() for s in row.get("story", "").split("|") if s.strip()]
        if not story:
            warnings.append(f"{where}: sin puntos de venta (story)")
        art = {
            "id": wid, "placard_code": row.get("placard_code") or wid, "title": row.get("title", ""),
            "artist": row.get("artist", ""), "year": row.get("year") or None, "medium": row.get("medium") or None,
            "size_cm": row.get("size_cm") or None, "price_mxn": price, "availability": availability,
            "story": story or None, "artist_bio": row.get("artist_bio") or None,
            "photo": (Path(photo).stem + ".jpg") if photo else None, "location": row.get("location") or None,
            "min_price_mxn": floor, "private_notes": row.get("private_notes") or None,
            "visual_description": row.get("visual_description") or None,
            "price_note": row.get("price_note") or None, "catalog_notes": row.get("catalog_notes") or None,
        }
        artworks.append({k: v for k, v in art.items() if v is not None})

    if no_availability:
        warnings.append(f"{len(no_availability)} obra(s) sin disponibilidad: el asistente dirá 'disponibilidad no registrada' "
                        f"(llena la columna availability: disponible / apartada / vendida)")
    if not artworks and not errors:
        errors.append("El CSV no tiene obras")
    inventory = {
        "schema": 1, "example_data": bool(example),
        "gallery": {k: v for k, v in {"name": gallery_name, "currency": "MXN", "notes": notes}.items() if v},
        "artworks": artworks,
    }
    if errors:
        return inventory, errors, warnings, []

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    jpath = out_dir / "gallery_inventory.json"
    jpath.write_text(json.dumps(inventory, ensure_ascii=False, indent=2), encoding="utf-8")
    written = [jpath]
    for src, name in photos_used:
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((max_side, max_side))
            dst = out_dir / (Path(name).stem + ".jpg")
            im.save(dst, "JPEG", quality=85)
            written.append(dst)
    if extra_copy:
        Path(extra_copy).mkdir(parents=True, exist_ok=True)
        for p in written:
            shutil.copy2(p, Path(extra_copy) / p.name)
    return inventory, errors, warnings, written


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", type=Path)
    ap.add_argument("--photos", type=Path)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--gallery-name", default="")
    ap.add_argument("--notes", default="")
    ap.add_argument("--example", action="store_true", help="usa el inventario de EJEMPLO y lo marca como tal")
    ap.add_argument("--also-copy-to", type=Path)
    a = ap.parse_args(argv)
    if a.example and a.out == DEFAULT_OUT:
        a.out = REPO / "gallery/data_ejemplo"
    if a.example:
        a.csv = a.csv or REPO / "gallery/inventario/inventario_ejemplo.csv"
        a.photos = a.photos or REPO / "gallery/inventario/fotos_ejemplo"
        a.gallery_name = a.gallery_name or "Galería de EJEMPLO"
    if not a.csv or not a.photos:
        ap.error("indica --csv y --photos (o --example)")
    inv, errors, warnings, written = build(a.csv, a.photos, a.out, a.gallery_name, a.notes, a.example,
                                           extra_copy=a.also_copy_to)
    for w in warnings:
        print("AVISO:", w)
    for e in errors:
        print("ERROR:", e)
    if errors:
        print(f"\n{len(errors)} error(es). No se escribió nada.")
        return 1
    print(f"OK: {len(inv['artworks'])} obras, {len(written) - 1} fotos -> {a.out}")
    if a.example:
        print("Son DATOS DE EJEMPLO. Para la galería real usa tu propio CSV (sin --example).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
