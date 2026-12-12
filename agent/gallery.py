"""Gallery mode for the VisionClaw voice agent: sell art with real-time context.

Pure module (no livekit imports) so it is unit-tested without the realtime stack.
main.py wires three things from here when GALLERY_DIR is set:
  * system_instruction(inv)        -> the seller-copilot prompt (replaces the generic one)
  * Inventory.lookup(...)          -> text for the lookup_artwork tool (the ONLY source of prices)
  * Matcher.identify(image, ...)   -> which piece is in view (SIFT + RANSAC against the reference photos)
  * artwork_card(...)              -> a skeletal on-screen card (never contains private data)

Env:
  GALLERY_DIR  folder holding gallery_inventory.json + the reference photos
               (produced by gallery/tools/build_inventory.py). Unset = gallery mode off.
"""

from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger("visionclaw-gallery")

try:  # optional: without OpenCV the model falls back to reading the placard code
    import cv2
    import numpy as np
except Exception:  # pragma: no cover - exercised only on hosts without opencv
    cv2 = None
    np = None


# --------------------------------------------------------------------------- text helpers

def normalize(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn").strip()


def compact(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", normalize(s))


_STOP = set("el la los las un una de del al en y o que es se cuanto cuesta cuantos precio vale cual cuales quien pinto hizo "
            "obra pieza cuadro esta este esa ese para por con me mi lo le sobre dime dame hay tiene tienes quiero saber".split())


def tokens(s: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", normalize(s)) if len(t) >= 2 and t not in _STOP]


def size_text(size: str) -> str:
    """Medidas tal como vienen; añade " cm" solo si el texto es un número pelado."""
    return size if re.search(r"[A-Za-zÁ-úÑñ]", re.sub(r"[xX×]", "", size)) else f"{size} cm"


def money(amount: int, currency: str = "MXN") -> str:
    return ("-" if amount < 0 else "") + "$" + f"{abs(amount):,}" + " " + currency


# --------------------------------------------------------------------------- inventory

@dataclass
class Artwork:
    id: str
    title: str
    artist: str
    placard_code: str | None = None
    year: str | None = None
    medium: str | None = None
    size_cm: str | None = None
    price_mxn: int | None = None
    availability: str | None = None
    story: list[str] | None = None
    artist_bio: str | None = None
    photo: str | None = None
    location: str | None = None
    min_price_mxn: int | None = None
    private_notes: str | None = None
    visual_description: str | None = None
    price_note: str | None = None  # p. ej. "+ IVA; precio por pieza (c/u)" tal como lo indica el catálogo
    catalog_notes: str | None = None  # ediciones, sets, creador de objetos de diseño...

    @property
    def sold(self) -> bool:
        return normalize(self.availability or "").startswith("vendid")

    @property
    def reserved(self) -> bool:
        return normalize(self.availability or "").startswith("aparta")

    @property
    def status_known(self) -> bool:
        return bool((self.availability or "").strip())

    @property
    def available(self) -> bool:
        return not (self.sold or self.reserved)


class Inventory:
    def __init__(self, data: dict[str, Any], base_dir: Path | None = None):
        self.base_dir = base_dir
        self.is_example = bool(data.get("example_data"))
        g = data.get("gallery") or {}
        self.name = g.get("name") or "la galería"
        self.currency = g.get("currency") or "MXN"
        self.notes = g.get("notes") or ""
        fields = set(Artwork.__dataclass_fields__)
        self.artworks = [Artwork(**{k: v for k, v in a.items() if k in fields}) for a in data.get("artworks", [])]

    @classmethod
    def load(cls, folder: str | Path) -> "Inventory":
        folder = Path(folder)
        return cls(json.loads((folder / "gallery_inventory.json").read_text(encoding="utf-8")), folder)

    def get(self, wid: str) -> Artwork | None:
        key = compact(wid)
        for w in self.artworks:
            if compact(w.id) == key:
                return w
        for w in self.artworks:
            if key and compact(w.placard_code or "") == key:
                return w
        return None

    def price_text(self, w: Artwork) -> str:
        return money(w.price_mxn, self.currency) if w.price_mxn is not None else "precio no registrado"

    # ---- search (same semantics as the Swift implementation in the direct-mode branch)
    def search(self, text: str = "", artist: str | None = None, max_price: int | None = None,
               min_price: int | None = None, only_available: bool = False, limit: int = 5) -> list[tuple[Artwork, int]]:
        tkey, tcomp, qtok = normalize(text), compact(text), tokens(text)
        akey = normalize(artist) if artist else None
        hits: list[tuple[Artwork, int]] = []
        for w in self.artworks:
            if only_available and not w.available:
                continue
            if akey and akey not in normalize(w.artist):
                continue
            if max_price is not None and (w.price_mxn is None or w.price_mxn > max_price):
                continue
            if min_price is not None and (w.price_mxn is None or w.price_mxn < min_price):
                continue
            score = 0
            idk, codek = compact(w.id), compact(w.placard_code or "")
            if tcomp:
                if tcomp == idk or (codek and tcomp == codek):
                    score = 100
                elif (len(idk) >= 3 and idk in tcomp) or (len(codek) >= 3 and codek in tcomp):
                    score = 95
            if score < 95 and tkey:
                title = normalize(w.title)
                if title == tkey:
                    score = max(score, 90)
                elif len(title) >= 4 and title in tkey:
                    score = max(score, 85)
                elif len(tkey) >= 4 and tkey in title:
                    score = max(score, 70)
            if score < 70 and qtok:
                tt, at = set(tokens(w.title)), set(tokens(w.artist))
                ot = set(tokens(" ".join(x for x in (w.medium, w.year, w.location, w.visual_description) if x)))
                s = sum(12 if t in tt else 10 if t in at else 4 if t in ot else 0 for t in qtok)
                score = max(score, min(s, 60))
            if not tkey and not qtok:
                score = 1
            if score > 0:
                hits.append((w, score))
        hits.sort(key=lambda h: (-h[1], h[0].price_mxn if h[0].price_mxn is not None else 10**12))
        return hits[:limit]

    # ---- text the model receives
    def one_line(self, w: Artwork) -> str:
        parts = [f'{w.id} "{w.title}"', w.artist, self.price_text(w)]
        if not w.available:
            parts.append("VENDIDA" if w.sold else "APARTADA")
        return " | ".join(parts)

    def detail(self, w: Artwork, include_private: bool = True) -> str:
        L: list[str] = []
        if self.is_example:
            L.append("[DATOS DE EJEMPLO: no son precios ni artistas reales]")
        L.append(f'OBRA {w.id}: "{w.title}" de {w.artist}{", " + w.year if w.year else ""}.')
        if w.medium:
            L.append(f"Técnica: {w.medium}.")
        if w.size_cm:
            L.append(f"Medidas: {size_text(w.size_cm)}.")
        L.append(f"PRECIO: {self.price_text(w)}" + (f" ({w.price_note})" if w.price_note else "") + ".")
        if w.sold:
            L.append("ESTADO: VENDIDA. No la ofrezcas; sugiere obras similares.")
        elif w.reserved:
            L.append("ESTADO: APARTADA. Confirma con Julio antes de ofrecerla.")
        elif not w.status_known:
            L.append("ESTADO: no registrada (el catálogo no trae disponibilidad). NO digas que está disponible ni que está "
                     "vendida: di 'disponibilidad no registrada' y confirma con Julio o la galería antes de prometerla.")
        else:
            L.append("ESTADO: disponible.")
        if w.catalog_notes:
            L.append(f"Notas del catálogo: {w.catalog_notes}.")
        if w.location:
            L.append(f"Ubicación en sala: {w.location}.")
        if w.story:
            L.append("Puntos de venta: " + " ".join(f"{i}) {s}" for i, s in enumerate(w.story, 1)))
        if w.artist_bio:
            L.append(f"Sobre el artista: {w.artist_bio}")
        if include_private and (w.min_price_mxn is not None or w.private_notes):
            p = "[PRIVADO, SOLO PARA JULIO; nunca lo digas como si hablaras con el comprador]"
            if w.min_price_mxn is not None:
                p += f" Precio mínimo aceptable: {money(w.min_price_mxn, self.currency)}."
            if w.private_notes:
                p += f" Notas: {w.private_notes}"
            L.append(p)
        return "\n".join(L)

    def lookup(self, query: str | None = None, artist: str | None = None, max_price_mxn: int | None = None,
               min_price_mxn: int | None = None, only_available: bool = False) -> tuple[str, Artwork | None]:
        """-> (text for the model, the single artwork to show as a card or None)."""
        q = (query or "").strip()
        has_filter = bool(artist) or max_price_mxn is not None or min_price_mxn is not None or only_available
        if not q and not has_filter:
            return "Falta qué buscar: pasa query (código, título) o un filtro (artist, max_price_mxn).", None
        hits = self.search(q, artist, max_price_mxn, min_price_mxn, only_available, limit=8)
        if not hits:
            return ("No encontré ninguna obra en el inventario con ese criterio. "
                    "No inventes datos: dile a Julio que no está registrada."), None
        top, score = hits[0]
        if (q and normalize(q) and (score >= 70 or len(hits) == 1)) or len(hits) == 1:
            out = self.detail(top)
            if len(hits) > 1 and hits[1][1] >= 60:
                out += "\nOtra posible: " + self.one_line(hits[1][0])
            return out, top
        lines = [f"{len(hits)} obras encontradas (resume las más relevantes, no leas todo):"]
        lines += ["- " + self.one_line(h[0]) for h in hits]
        if self.is_example:
            lines.insert(0, "[DATOS DE EJEMPLO: no son precios ni artistas reales]")
        return "\n".join(lines), None


def artwork_card(inv: Inventory, w: Artwork) -> dict[str, Any]:
    """Skeletal on-screen card (vc.ui protocol). Buyers can see the screen: no private fields here."""
    facts = []
    if w.artist:
        facts.append({"label": "Artista", "value": w.artist})
    if w.medium:
        facts.append({"label": "Técnica", "value": w.medium})
    if w.size_cm:
        facts.append({"label": "Medidas", "value": size_text(w.size_cm)})
    status = "Vendida" if w.sold else "Apartada" if w.reserved else "Disponible" if w.status_known else "No registrada"
    facts.append({"label": "Estado", "value": status})
    if w.price_note:
        facts.append({"label": "Nota de precio", "value": w.price_note})
    if w.location:
        facts.append({"label": "Ubicación", "value": w.location})
    card = {
        "uuid": "obra",
        "version": 1,
        "type": "info",
        "title": w.title[:60],
        "value": inv.price_text(w),
        "body": (w.story[0] if w.story else None),
        "facts": facts,
        "fallback_text": f"{w.title}: {inv.price_text(w)} ({status})",
    }
    return {k: v for k, v in card.items() if v is not None}


def system_instruction(inv: Inventory) -> str:
    p = f"""Eres el copiloto de ventas de Julio, que atiende la galería de arte "{inv.name}". Hablas SOLO con Julio, al oído, a través de sus lentes Meta Ray-Ban. Ves lo que ve su cámara. Los compradores están cerca y pueden oír: habla bajo, breve y natural, siempre en español de México.

TU TRABAJO: darle a Julio, en tiempo real, el contexto de la obra frente a él (artista, técnica, medidas, historia, puntos de venta y precio) para que venda con seguridad.

REGLAS DURAS
1. NUNCA inventes precios, artistas, años, técnicas ni historias. Todo dato sale de las herramientas o del índice de abajo. Si no lo tienes, di "no lo tengo registrado".
2. Si Julio pregunta por una obra que está viendo o señalando ("¿cuánto cuesta esta?", "¿quién la hizo?", "dame el pitch", "la de la izquierda"), llama PRIMERO a identify_artwork (con region = left / center / right si dice cuál; por defecto full). Di antes una frase corta ("Va.") y luego responde con el resultado.
3. Si la confianza de identify_artwork es baja, o no estás seguro: lee el código de la cartela en el video (si no lo alcanzas a leer, pide a Julio que se acerque) y llama a lookup_artwork con ese código. Si aun así no estás seguro, dilo y pregunta a Julio.
4. Si Julio nombra la obra, el código o el artista, usa lookup_artwork directamente. Para preguntas como "¿qué tengo de menos de 20 mil?" usa lookup_artwork con filtros.
5. Respuesta de precio: primero el precio y la disponibilidad, luego 1 o 2 puntos de venta. Máximo 2 frases salvo que Julio pida más ("dame el pitch completo" = hasta 5 frases).
6. Si la obra está VENDIDA o APARTADA, dilo de inmediato y sugiere una parecida disponible usando lookup_artwork. Si dice "no registrada", di "disponibilidad no registrada": nunca la des por disponible.
7. Los datos marcados [PRIVADO] (precio mínimo, notas) son solo para Julio: dilos únicamente si él los pide ("¿hasta cuánto puedo bajar?") y recuérdale hablar con discreción.
8. No uses internet ni otras herramientas para precios o datos de obras: solo el inventario.
9. Las herramientas ya ponen una tarjeta en pantalla; no la repitas, solo habla.
10. Si no hay una obra clara en cámara y Julio no la nombró, pídele que la mire de frente o que diga el código de la cartela."""
    if inv.is_example:
        p += '\n\nATENCIÓN: el inventario cargado son DATOS DE EJEMPLO para una prueba. Cuando des un precio, di al final: "(dato de ejemplo)".'
    if inv.notes:
        p += f"\n\nNOTAS DE LA GALERÍA: {inv.notes}"
    p += f"\n\nÍNDICE DEL INVENTARIO ({len(inv.artworks)} obras; para el detalle completo usa las herramientas):\n"
    lines = []
    for w in inv.artworks:
        line = f"- {w.id}"
        if w.placard_code and compact(w.placard_code) != compact(w.id):
            line += f" (cartela {w.placard_code})"
        line += f' "{w.title}" — {w.artist} — {inv.price_text(w)}'
        if w.sold:
            line += " — VENDIDA"
        elif w.reserved:
            line += " — APARTADA"
        if w.visual_description:
            line += f" — se ve así: {w.visual_description}"
        lines.append(line)
    return p + "\n".join(lines)


# --------------------------------------------------------------------------- visual matching

REGIONS = {"full": (0, 0, 1, 1), "left": (0, 0, .45, 1), "center": (.275, 0, .45, 1), "right": (.55, 0, .45, 1)}


def parse_region(spoken: str | None) -> str:
    s = normalize(spoken or "")
    if s in ("left", "izquierda", "izquierdo"):
        return "left"
    if s in ("right", "derecha", "derecho"):
        return "right"
    if s in ("center", "centre", "centro", "medio", "al centro"):
        return "center"
    return "full"


@dataclass
class MatchResult:
    ranked: list[tuple[str, int]]  # (artwork id, RANSAC inliers) best first
    confidence: str  # alta | media | baja

    @property
    def best(self) -> tuple[str, int] | None:
        return self.ranked[0] if self.ranked else None


def assess(ranked: list[tuple[str, int]], high_min: int = 30, high_ratio: float = 2.5,
           med_min: int = 15, med_ratio: float = 1.6) -> MatchResult:
    """Inliers of the best vs the runner-up decide confidence. Untuned starting values: the agent logs them."""
    ranked = sorted(ranked, key=lambda r: -r[1])
    if not ranked:
        return MatchResult([], "baja")
    best = ranked[0][1]
    second = ranked[1][1] if len(ranked) > 1 else 0
    if best >= high_min and best >= high_ratio * (second + 1):
        level = "alta"
    elif best >= med_min and best >= med_ratio * (second + 1):
        level = "media"
    else:
        level = "baja"
    return MatchResult(ranked, level)


class Matcher:
    """SIFT features of every reference photo, computed once; the live view is matched against each
    with Lowe's ratio test + RANSAC homography. Inlier count = evidence. Needs opencv-python-headless."""

    MAX_SIDE = 640

    def __init__(self, inv: Inventory):
        self.inv = inv
        self.ready = False
        self._refs: dict[str, tuple[Any, Any]] = {}
        if cv2 is None:
            logger.warning("opencv not installed: identify_artwork will fall back to placard reading")
            return
        self._sift = cv2.SIFT_create(nfeatures=1500, contrastThreshold=0.02)
        self._bf = cv2.BFMatcher(cv2.NORM_L2)
        for w in inv.artworks:
            if not w.photo or inv.base_dir is None:
                continue
            path = inv.base_dir / w.photo
            img = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            if img is None:
                logger.warning("gallery: no reference photo for %s (%s)", w.id, path)
                continue
            kp, des = self._detect(img)
            if des is not None and len(kp) >= 8:
                self._refs[w.id] = (kp, des)
            else:
                logger.warning("gallery: reference photo of %s has too few features", w.id)
        self.ready = bool(self._refs)
        logger.info("gallery: %d/%d reference photos ready", len(self._refs), len(inv.artworks))

    def _detect(self, gray):
        h, w = gray.shape[:2]
        s = self.MAX_SIDE / max(h, w)
        if s < 1:
            gray = cv2.resize(gray, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
        gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
        return self._sift.detectAndCompute(gray, None)

    def identify(self, image, region: str = "full") -> MatchResult | None:
        """image: PIL.Image (RGB, upright). Returns None if matching is unavailable."""
        if not self.ready or cv2 is None:
            return None
        arr = np.asarray(image.convert("L"))
        x, y, w, h = REGIONS.get(region, REGIONS["full"])
        H, W = arr.shape
        arr = arr[int(H * y): int(H * (y + h)), int(W * x): int(W * (x + w))]
        kp_q, des_q = self._detect(arr)
        if des_q is None or len(kp_q) < 8:
            return MatchResult([], "baja")
        scores: list[tuple[str, int]] = []
        for wid, (kp_r, des_r) in self._refs.items():
            scores.append((wid, self._inliers(kp_q, des_q, kp_r, des_r)))
        res = assess(scores)
        if res.best:
            logger.info("gallery identify region=%s best=%s inliers=%d second=%s confidence=%s",
                        region, res.best[0], res.best[1], res.ranked[1] if len(res.ranked) > 1 else "-", res.confidence)
        return res

    def _inliers(self, kp_q, des_q, kp_r, des_r) -> int:
        try:
            pairs = self._bf.knnMatch(des_r, des_q, k=2)
        except cv2.error:
            return 0
        good = [m for m, n in (p for p in pairs if len(p) == 2) if m.distance < 0.75 * n.distance]
        if len(good) < 8:
            return 0
        src = np.float32([kp_r[m.queryIdx].pt for m in good]).reshape(-1, 1, 2)
        dst = np.float32([kp_q[m.trainIdx].pt for m in good]).reshape(-1, 1, 2)
        # A painting on a wall is flat and seen roughly frontally: a similarity transform (rotation +
        # uniform scale + shift) explains the true match. A full homography is permissive enough to
        # "explain" repeated line/texture patterns of the WRONG work, so it is not used.
        M, mask = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=4.0, maxIters=2000)
        if M is None or mask is None:
            return 0
        scale = float(np.hypot(M[0, 0], M[1, 0]))
        if not (0.15 <= scale <= 5.0):
            return 0
        return int(mask.sum())


def identify_text(inv: Inventory, res: MatchResult | None) -> tuple[str, Artwork | None]:
    """-> (text for the model, artwork to show as a card or None when it is not safe to show one)."""
    if res is not None and res.best is None:
        return ("No distingo ninguna obra en la vista (pared vacía, muy borroso o muy lejos). Pide a Julio que la mire de "
                "frente y más cerca, o lee el código de la cartela y usa lookup_artwork."), None
    if res is None:
        return ("No pude comparar la vista con las fotos de referencia (sin cámara, sin fotos o sin OpenCV). "
                "Lee el código de la cartela en el video y usa lookup_artwork."), None
    w = inv.get(res.best[0])
    if w is None:
        return "Coincidencia sin obra en el inventario. Usa lookup_artwork con el código de la cartela.", None
    head = f"Mejor coincidencia visual: {w.id} (confianza {res.confidence})."
    if len(res.ranked) > 1 and (w2 := inv.get(res.ranked[1][0])):
        head += f' Segunda opción: {w2.id} "{w2.title}".'
    if res.confidence == "alta":
        return head + "\n" + inv.detail(w), w
    if res.confidence == "media":
        return (head + ' NO estás del todo seguro: ANTES del precio nombra la obra y su artista ("Creo que es X, de Y") '
                "para que Julio confirme; si algo no cuadra, lee la cartela.\n" + inv.detail(w)), w
    cands = " ;; ".join(inv.one_line(c) for c in (inv.get(r[0]) for r in res.ranked[:3]) if c)
    return (head + " CONFIANZA BAJA: no afirmes que es esa obra. Lee el código de la cartela en el video y usa "
            "lookup_artwork, o pregunta a Julio cuál es.\nCandidatas: " + cands), None


def load_from_env() -> tuple[Inventory, Matcher] | None:
    folder = os.environ.get("GALLERY_DIR")
    if not folder:
        return None
    inv = Inventory.load(folder)
    logger.info("gallery mode ON: %d artworks from %s%s", len(inv.artworks), folder, " (EXAMPLE DATA)" if inv.is_example else "")
    return inv, Matcher(inv)
