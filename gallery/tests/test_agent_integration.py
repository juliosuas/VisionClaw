"""Humo de integración: agent/main.py con el SDK real de LiveKit (livekit-agents) en modo galería.

Simula: cuadro de cámara (rtc.VideoFrame) -> identify_artwork / lookup_artwork (tools reales del agente)
-> texto para el modelo + tarjeta publicada en el cuarto (vc.ui). NO prueba voz, Gemini Live ni la red.
Requiere el venv del agente:  uv pip install -r agent/requirements.txt pytest
"""
import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
os.environ.setdefault("GALLERY_DIR", str(REPO / "gallery/data_ejemplo"))
os.environ.setdefault("GOOGLE_API_KEY", "test-not-used")
sys.path.insert(0, str(REPO / "agent"))
sys.path.insert(0, str(REPO / "gallery/tools"))

rtc = pytest.importorskip("livekit.rtc")
main = pytest.importorskip("main")
import framesim  # noqa: E402
from PIL import Image  # noqa: E402


class FakeLocal:
    def __init__(self):
        self.sent = []

    async def send_text(self, payload, topic=None):
        self.sent.append((topic, json.loads(payload)))


class FakeRoom:
    def __init__(self):
        self.local_participant = FakeLocal()


class FakeTracer:
    def __init__(self):
        self.events = []

    def emit(self, kind, **kw):
        self.events.append((kind, kw))


def make_ctx(frame_img):
    holder = main.FrameHolder()
    if frame_img is not None:
        import cv2
        import numpy as np

        rgb = frame_img.convert("RGB")  # WebRTC delivers I420; the agent converts it to RGBA itself
        w, h = rgb.width - rgb.width % 2, rgb.height - rgb.height % 2
        yuv = cv2.cvtColor(np.asarray(rgb)[:h, :w], cv2.COLOR_RGB2YUV_I420)
        holder.frame = rtc.VideoFrame(w, h, rtc.VideoBufferType.I420, yuv.tobytes())
    ud = main.Userdata(user_id="julio", frames=holder, tracer=FakeTracer(), room=FakeRoom())
    ud.gallery = main._gallery()
    assert ud.gallery is not None, "GALLERY_DIR no cargó"

    class Ctx:
        userdata = ud

    return Ctx(), ud


def call(tool, ctx, **kw):
    return asyncio.run(tool._func(ctx, **kw))


def example_art(wid):
    return Image.open(Path(os.environ["GALLERY_DIR"]) / f"{wid}.jpg").convert("RGB")


def test_identify_from_camera_frame_shows_card_with_price():
    frame = framesim.place(framesim.wall(seed=1), example_art("EJ-07"), cx=360, height=800, rot=3, bright=0.9)
    ctx, ud = make_ctx(frame)
    text = call(main.identify_artwork, ctx, region="full")
    assert "EJ-07" in text and "$12,900 MXN" in text
    topic, card = ud.room.local_participant.sent[-1]
    assert topic == "vc.ui" and card["value"] == "$12,900 MXN"
    assert "10500" not in json.dumps(card) and "10,500" not in json.dumps(card)  # precio mínimo nunca en pantalla


def test_identify_left_region():
    frame = framesim.wall(1280, 720, seed=3)
    frame = framesim.place(frame, example_art("EJ-07"), cx=300, height=480)
    frame = framesim.place(frame, example_art("EJ-08"), cx=980, height=480)
    ctx, _ = make_ctx(frame)
    assert "EJ-07" in call(main.identify_artwork, ctx, region="izquierda").split("\n")[0]


def test_identify_without_camera_frame_falls_back_to_placard():
    ctx, ud = make_ctx(None)
    text = call(main.identify_artwork, ctx)
    assert "cartela" in text and ud.room.local_participant.sent == []


def test_identify_low_confidence_shows_no_card():
    ctx, ud = make_ctx(framesim.wall(seed=2))
    text = call(main.identify_artwork, ctx)
    assert "No distingo" in text and ud.room.local_participant.sent == []


def test_lookup_by_voice_query_and_card():
    ctx, ud = make_ctx(None)
    text = call(main.lookup_artwork, ctx, query="cuánto cuesta Ámbar")
    assert "$24,000 MXN" in text
    assert ud.room.local_participant.sent[-1][1]["title"].startswith("Ámbar")


def test_lookup_filter_lists_without_card():
    ctx, ud = make_ctx(None)
    text = call(main.lookup_artwork, ctx, max_price_mxn=15000, only_available=True)
    assert "EJ-04" in text and "EJ-05" not in text and ud.room.local_participant.sent == []
