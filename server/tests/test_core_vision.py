import asyncio
import base64
import json
import logging
import tempfile

import httpx
import pytest
from fastapi.testclient import TestClient

from fakes import FakeLLM, FakeMemory, FakeSocket, FakeSTT, FakeTTS, make_config, until
from jotahcron import session as session_module
from jotahcron import vision
from jotahcron.__main__ import NoFrameDumps
from jotahcron.app import create_app
from jotahcron.hub import Hub
from jotahcron.llm import LLMError, OllamaClient
from jotahcron.memory import build_memory
from jotahcron.memory.memfile import CATEGORIES
from jotahcron.prompts import BLIND_LINE, SEEING_LINE, build_messages
from jotahcron.interfaces import Person, Turn
from jotahcron.session import Session

FILLERS = ["Déjame ver…", "A ver, miro.", "Un segundo, te miro."]
MARKER = b"VISION-SECRET-PIXELS"
FRAME = b"\xff\xd8\xff\xe0" + MARKER * 40 + b"\xff\xd9"
FRAME_B64 = base64.b64encode(FRAME).decode()
VISION_ON = {"vision": {"enabled": True}}


POSITIVES = [
    "¿Qué ves?", "Marina, ¿qué ves?", "¿Qué estás viendo ahora?", "¿Me ves?", "¿Puedes verme?", "¿Cómo me veo?",
    "¿Qué tal me queda esta camisa?", "¿Qué tengo en la mano?", "Mira esto", "¡Mira!", "Mírame bien",
    "Fíjate en esto", "¿Cuántos dedos tengo levantados?", "¿De qué color es mi camisa?", "¿Qué llevo puesto?",
    "Échale un vistazo", "Dime qué ves", "¿Qué hay detrás de mí?", "¿Qué es esto?", "Mira mi camisa nueva",
    "¿Ves esto?", "Oye, mira lo que compré", "Describe lo que ves", "What do you see?", "Can you see me?",
    "How do I look?", "Look at this", "What am I holding?",
]
NEGATIVES = [
    "Ya veo", "Nos vemos mañana", "A ver si puedo", "Mira, te cuento lo que pasó", "¿Cómo lo ves?", "¿Lo ves?",
    "Veremos qué pasa", "Te veo luego", "Ayer vi una película", "¿Viste el partido?", "Fíjate que ayer llovió",
    "Mira que eres terco", "Quiero ver una película", "No veo la hora de irme", "¿Qué te parece mi idea?",
    "¿Cómo estoy?", "¿Puedes ver si mañana llueve?", "Veo que estás contenta", "¿Ves lo que quiero decir?",
    "¿De qué color es el cielo?", "Mira mi idea es vender café en la playa todos los días",
    "Échale un vistazo a mi plan de negocio", "¿Me ves capaz de hacerlo?", "¿Lo ves bien?",
    "Lo vi por la cámara de seguridad", "Dime qué hay de nuevo", "A ver, cuéntame", "Vamos a ver", "I see",
    "See you later", "Let's see", "Look, I'm tired", "",
]


@pytest.mark.parametrize("text", POSITIVES)
def test_gate_fires_on_questions_that_need_eyes(text):
    assert vision.is_visual_request(text)


@pytest.mark.parametrize("text", NEGATIVES)
def test_gate_ignores_ordinary_talk(text):
    assert not vision.is_visual_request(text)


def test_the_table_is_big_enough():
    assert len(POSITIVES) >= 15 and len(NEGATIVES) >= 15


def test_frames_are_checked_before_anyone_uses_them():
    header = {"type": "frame", "id": "k1", "mime": "image/jpeg", "bytes": len(FRAME), "width": 382, "height": 512}
    good = vision.Look.from_frame(header, FRAME)
    assert good.ok and good.size == "382x512" and good.base64() == FRAME_B64
    assert MARKER.decode() not in repr(good)
    assert vision.Look.from_frame({**header, "bytes": 5}, FRAME).reason == "bad_frame"
    assert vision.Look.from_frame(header, b"\x00" * len(FRAME)).reason == "bad_frame"
    assert vision.Look.from_frame({**header, "mime": "text/plain"}, FRAME).reason == "bad_frame"
    assert vision.Look.from_frame({"id": "k1", "error": "no_camera"}, None).reason == "no_camera"
    assert vision.Look.from_frame({"id": "k1", "error": "denied"}, None).reason == "denied"


def test_fillers_do_not_repeat_the_last_one():
    for _ in range(20):
        assert vision.pick_filler(FILLERS, last="Déjame ver…") != "Déjame ver…"
    assert vision.pick_filler([]) in vision.DEFAULT_FILLERS and vision.pick_filler(None) in vision.DEFAULT_FILLERS


def test_the_frame_rides_on_the_last_message_only():
    history = [Turn("1", "", "user", "hola"), Turn("2", "", "assistant", "Hola."), Turn("3", "", "user", "¿qué ves?")]
    from datetime import datetime
    messages = build_messages("sistema", history, ["Le gusta el té."], datetime(2026, 11, 22, 12, 0),
                              images=[FRAME_B64])
    assert [("images" in m) for m in messages] == [False, False, False, True]
    assert messages[-1]["images"] == [FRAME_B64] and SEEING_LINE in messages[-1]["content"]
    plain = build_messages("sistema", history, [], datetime(2026, 11, 22, 12, 0))
    assert "images" not in plain[-1] and SEEING_LINE not in plain[-1]["content"]


def test_debug_logging_never_dumps_websocket_frames():
    keep = logging.LogRecord("uvicorn.error", logging.DEBUG, "", 0, "= connection is OPEN", (), None)
    dump = logging.LogRecord("uvicorn.error", logging.DEBUG, "", 0, "< %s", ("BINARY ff d8 ff e0 [9 bytes]",), None)
    assert NoFrameDumps().filter(keep) and not NoFrameDumps().filter(dump)


class CameraSocket(FakeSocket):

    def __init__(self, answer="frame", payload=FRAME, delay=0.02):
        super().__init__()
        self.answer, self.payload, self.delay = answer, payload, delay
        self.session = None
        self.looks: list[dict] = []

    async def send_text(self, text):
        await super().send_text(text)
        message = json.loads(text)
        if message["type"] != "look":
            return
        self.looks.append(message)
        if self.answer == "frame":
            header = {"type": "frame", "id": message["id"], "mime": "image/jpeg", "bytes": len(self.payload),
                      "width": 382, "height": 512}
            asyncio.get_running_loop().call_later(self.delay, self.session.on_frame, header, self.payload)
        elif self.answer == "error":
            asyncio.get_running_loop().call_later(self.delay, self.session.on_frame,
                                                  {"type": "frame", "id": message["id"], "error": "no_camera"}, None)


class Rig:
    def __init__(self, *, config=None, camera=True, answer="frame", payload=FRAME, llm=None, memory=None, tts=None):
        self.cfg = make_config({"vision": {"fillers": FILLERS}, **(config or {})})
        self.hub = Hub()
        self.device, self.panel = CameraSocket(answer, payload), FakeSocket()
        self.device_conn = self.hub.add(self.device, "device")
        self.device_conn.camera = camera
        self.hub.add(self.panel, "panel")
        self.llm = llm or FakeLLM("Veo a un hombre con barba y una camisa de cuadros.")
        self.tts = tts or FakeTTS()
        self.memory = memory or FakeMemory()
        self.session = Session(self.cfg, self.hub, self.llm, self.memory, tts=self.tts)
        self.device.session = self.session
        self.session.start()

    def chunks(self):
        return [m for m in self.panel.messages() if m["type"] in ("audio", "speak_text")]

    async def finish(self, count=1):
        await until(lambda: len(self.panel.messages("assistant_done")) >= count, message="assistant_done")
        turn = self.panel.messages("assistant_done")[count - 1]["turn"]
        self.session.on_playback({"type": "playback", "turn": turn, "event": "drained"})
        await until(lambda: self.session.state == "idle" and self.session._turn is None, message="idle")


@pytest.fixture
async def make_rig():
    rigs = []

    def build(**kw):
        rigs.append(Rig(**kw))
        return rigs[-1]

    yield build
    for rig in rigs:
        await rig.session.stop()


async def test_a_look_says_a_filler_first_and_sends_the_frame_with_that_request_only(make_rig):
    rig = make_rig(config=VISION_ON)
    await rig.session.on_text("¿Qué ves?", "panel")
    await rig.finish()

    chunks = rig.chunks()
    assert chunks[0]["text"] in FILLERS and chunks[0]["seq"] == 0 and chunks[0]["last"] is False
    assert " ".join(c["text"] for c in chunks[1:]) == "Veo a un hombre con barba y una camisa de cuadros."
    assert [m["type"] for m in rig.device.messages() if m["type"] == "look"] == ["look"]
    look = rig.device.looks[0]
    assert look["max_side"] == 512 and look["jpeg_quality"] == 0.8
    assert not rig.panel.messages("look")
    (call,) = rig.llm.calls
    assert call[-1]["images"] == [FRAME_B64] and SEEING_LINE in call[-1]["content"]
    assert all("images" not in m for m in call[:-1])
    assert rig.llm.options[0]["role"] == "vision" and rig.llm.options[0]["model"] == "fake-vision"
    assert rig.memory.logged == [("invitado", "user", "¿Qué ves? [miró por la cámara]"),
                                 ("invitado", "assistant", "Veo a un hombre con barba y una camisa de cuadros.")]
    states = [m["state"] for m in rig.panel.messages("state")]
    assert states == ["thinking", "speaking", "thinking", "speaking", "idle"]
    (metrics,) = rig.panel.messages("metrics")
    assert metrics["looked"] is True and metrics["vision_model"] == "fake-vision"
    assert metrics["frame_bytes"] == len(FRAME) and metrics["frame_size"] == "382x512"
    assert 0 <= metrics["filler_ms"] <= metrics["answer_first_audio_ms"] and metrics["look_ms"] >= 0
    assert metrics["to_first_audio_ms"] == metrics["filler_ms"]

    await rig.session.on_text("Gracias", "panel")
    await rig.finish(2)
    follow_up = rig.llm.calls[1]
    assert all("images" not in m for m in follow_up)
    assert any(m["content"].startswith("¿Qué ves? [miró por la cámara]") for m in follow_up)
    assert rig.llm.options[1]["role"] == "chat"
    assert rig.session._looks == {}


async def test_the_filler_uses_the_characters_voice_and_pitch(make_rig, monkeypatch):
    shifted = []

    def fake_shift(audio, semitones):
        shifted.append(semitones)
        return audio

    monkeypatch.setattr(session_module, "_shift_audio", fake_shift)
    rig = make_rig(config={**VISION_ON, "personas": {"active": "mateo"}})
    await rig.session.on_text("¿Cómo me veo?", "panel")
    await rig.finish()
    assert rig.tts.texts[0] in FILLERS
    assert rig.tts.voices_used[0] == "auto:m" and shifted[0] == -3.0
    assert rig.chunks()[0]["persona"] == "mateo"


@pytest.mark.parametrize("answer, payload, line", [
    (None, FRAME, vision.NO_FRAME_LINE),
    ("error", FRAME, vision.NO_CAMERA_LINE),
    ("frame", b"\x00" * 64, vision.UNREADABLE_LINE),
])
async def test_without_a_frame_the_character_says_it_cannot_see(make_rig, monkeypatch, answer, payload, line):
    monkeypatch.setattr(vision, "LOOK_TIMEOUT_S", 0.2)
    rig = make_rig(config=VISION_ON, answer=answer, payload=payload)
    await rig.session.on_text("¿Qué tengo en la mano?", "panel")
    await rig.finish()
    texts = [c["text"] for c in rig.chunks()]
    assert texts[0] in FILLERS and " ".join(texts[1:]) == line
    assert rig.llm.calls == []
    assert rig.memory.logged == [("invitado", "user", "¿Qué tengo en la mano?"), ("invitado", "assistant", line)]


async def test_closing_the_camera_ends_a_pending_look_at_once(make_rig):
    rig = make_rig(config=VISION_ON, answer=None)
    await rig.session.on_text("¿Qué ves?", "panel")
    await until(lambda: rig.device.looks, message="look")
    rig.device_conn.camera = False
    rig.session.on_camera_change()
    await rig.finish()
    assert rig.chunks()[-1]["text"] == vision.NO_CAMERA_LINE
    assert rig.panel.messages("metrics")[0]["look_ms"] < 1000


@pytest.mark.parametrize("config, camera", [({}, True), (VISION_ON, False)])
async def test_the_gate_needs_vision_on_and_an_open_camera(make_rig, config, camera):
    rig = make_rig(config=config, camera=camera)
    await rig.session.on_text("¿Qué ves?", "panel")
    await rig.finish()
    assert rig.device.looks == [] and rig.chunks()[0]["text"] not in FILLERS
    assert rig.llm.options[0]["role"] == "chat" and "images" not in rig.llm.calls[0][-1]
    assert BLIND_LINE in rig.llm.calls[0][-1]["content"]


async def test_ordinary_talk_never_looks(make_rig):
    rig = make_rig(config=VISION_ON)
    await rig.session.on_text("Ya veo, nos vemos mañana", "panel")
    await rig.finish()
    assert rig.device.looks == [] and rig.llm.options[0]["role"] == "chat"
    last = rig.llm.calls[0][-1]["content"]
    assert BLIND_LINE not in last and SEEING_LINE not in last


async def test_without_a_vision_model_it_says_so_and_never_asks_for_a_frame(make_rig):
    llm = FakeLLM()
    llm.vision = LLMError("Ningún modelo local de Ollama entiende imágenes.")
    rig = make_rig(config=VISION_ON, llm=llm)
    await rig.session.on_text("¿Qué ves?", "panel")
    await rig.finish()
    assert rig.device.looks == [] and llm.calls == []
    assert [c["text"] for c in rig.chunks()] == [vision.NO_MODEL_LINE]


async def test_late_and_unknown_frames_are_dropped(make_rig):
    rig = make_rig(config=VISION_ON)
    header = {"type": "frame", "id": "k99", "mime": "image/jpeg", "bytes": len(FRAME), "width": 1, "height": 1}
    rig.session.on_frame(header, FRAME)
    assert rig.session._looks == {}


class KbLLM(FakeLLM):

    async def embed(self, texts):
        return [[1.0] + [0.0] * 7 for _ in texts]

    async def chat_json(self, messages, schema, **kw):
        return {category: [] for category in CATEGORIES}


async def test_a_frame_never_reaches_disk_a_log_or_the_history(make_rig, tmp_path, monkeypatch, caplog):
    spool = tmp_path / "temp"
    spool.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(spool))
    caplog.set_level(logging.DEBUG)
    llm = KbLLM("Veo una camisa de cuadros.")
    rig = make_rig(config={**VISION_ON, "memory": {"kb_dir": str(tmp_path / "kb")}}, llm=llm)
    rig.session.memory = build_memory(rig.cfg, llm)
    rig.session.start()
    await rig.session.on_text("Me llamo Ana. ¿Qué ves?", "panel")
    await rig.finish()
    await rig.session.consolidate_now(rig.session.person.id)
    assert llm.calls and llm.calls[0][-1]["images"] == [FRAME_B64]

    written = [p for p in (tmp_path / "kb").rglob("*") if p.is_file()]
    assert written, "the knowledge base should hold the conversation"
    for path in written:
        data = path.read_bytes()
        assert MARKER not in data and FRAME_B64[:40].encode() not in data and b"\xff\xd8\xff" not in data, path
    assert list(spool.iterdir()) == []
    logged = "\n".join(f"{r.getMessage()} {r.args!r}" for r in caplog.records)
    assert MARKER.decode() not in logged and FRAME_B64[:40] not in logged
    for thread in rig.session._histories.values():
        assert all(FRAME_B64[:40] not in t.text for t in thread)
    turns = rig.session.memory.recent_turns(rig.session.person.id, limit=10)
    assert [t.text for t in turns][0].endswith(vision.LOOKED_NOTE)
    assert rig.session._looks == {}
    assert not any(isinstance(v, (bytes, bytearray)) for v in vars(rig.session).values())


TAGS = {"models": [
    {"name": "gemma4:e2b-it-q4_K_M", "size": 4_587_156_505},
    {"name": "gemma3:4b", "size": 3_350_272_403},
    {"name": "gemma3:1b", "size": 806_067_407},
    {"name": "embeddinggemma:latest", "size": 621_875_917},
    {"name": "gemma4:31b-cloud", "size": 312, "remote_host": "https://ollama.com"},
]}
CAPS = {"gemma4:e2b-it-q4_K_M": ["completion", "vision", "audio", "thinking"], "gemma3:4b": ["completion", "vision"],
        "gemma3:1b": ["completion"], "embeddinggemma:latest": ["embedding"],
        "gemma4:31b-cloud": ["completion", "vision", "thinking"]}


def ollama(config=None, requests=None):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        if requests is not None:
            requests.append((request.url.path, body))
        if request.url.path == "/api/tags":
            return httpx.Response(200, json=TAGS)
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": CAPS.get(body["model"], [])})
        if request.url.path == "/api/chat":
            return httpx.Response(200, content=json.dumps({"message": {"content": "Veo algo."}, "done": True}) + "\n")
        return httpx.Response(404, json={"error": "no"})

    client = OllamaClient(make_config(config))
    client._http = httpx.AsyncClient(base_url="http://ollama.test", transport=httpx.MockTransport(handler))
    return client


@pytest.mark.parametrize("config, expected", [
    ({}, "gemma4:e2b-it-q4_K_M"),
    ({"llm": {"chat_profile": "fast"}}, "gemma3:4b"),
    ({"llm": {"chat_model": "gemma3:4b"}}, "gemma3:4b"),
    ({"llm": {"prefer_cloud": True, "cloud_model": "gemma4:31b-cloud"}}, "gemma4:e2b-it-q4_K_M"),
    ({"llm": {"chat_model": "gemma4:31b-cloud"}}, "gemma4:e2b-it-q4_K_M"),
    ({"vision": {"model": "gemma3:4b"}}, "gemma3:4b"),
])
async def test_the_vision_model_is_always_local(config, expected):
    client = ollama(config)
    assert await client.resolve("vision") == expected
    await client.aclose()


@pytest.mark.parametrize("model, reason", [
    ("gemma4:31b-cloud", "nube"), ("gemma3:1b", "no entiende imágenes"), ("llava:7b", "no está instalado")])
async def test_a_cloud_or_blind_vision_model_is_refused(model, reason):
    client = ollama({"vision": {"model": model}})
    with pytest.raises(LLMError, match=reason):
        await client.resolve("vision")
    await client.aclose()


async def test_images_never_go_to_a_cloud_model_and_num_ctx_stays_the_same():
    requests = []
    client = ollama(requests=requests)
    with_image = [{"role": "user", "content": "¿qué ves?", "images": [FRAME_B64]}]
    with pytest.raises(LLMError, match="nube"):
        await client.chat(with_image, model="gemma4:31b-cloud")
    assert not any(path == "/api/chat" for path, _ in requests)
    assert await client.chat(with_image, role="vision") == "Veo algo."
    assert await client.chat([{"role": "user", "content": "hola"}], role="chat") == "Veo algo."
    chats = [body for path, body in requests if path == "/api/chat"]
    assert [c["model"] for c in chats] == ["gemma4:e2b-it-q4_K_M"] * 2
    assert chats[0]["messages"][0]["images"] == [FRAME_B64] and "images" not in chats[1]["messages"][0]
    assert chats[0]["options"]["num_ctx"] == chats[1]["options"]["num_ctx"] == 4096
    await client.aclose()


@pytest.fixture
def app_parts(tmp_path):
    parts = {"llm": FakeLLM("Veo una camisa de cuadros."), "stt": FakeSTT(), "tts": FakeTTS(), "memory": FakeMemory()}
    return create_app(make_config(), warmup=False, web_dir=tmp_path, **parts), parts


def read_until(ws, kind, frames=None):
    frames = [] if frames is None else frames
    while True:
        message = ws.receive()
        if message.get("bytes") is not None:
            frames.append(message["bytes"])
            continue
        frames.append(json.loads(message["text"]))
        if frames[-1]["type"] == kind:
            return frames


def test_status_and_hello_carry_the_vision_block(app_parts):
    app, _ = app_parts
    with TestClient(app) as client:
        status = client.get("/api/status").json()
        assert status["vision"] == {"enabled": False, "available": True, "model": "fake-vision", "reason": None,
                                    "camera": False, "max_side": 512, "jpeg_quality": 0.8}
        with client.websocket_connect("/ws?role=panel") as panel:
            assert panel.receive_json()["vision"] == status["vision"]


def test_an_unavailable_vision_model_gives_its_reason(app_parts):
    app, parts = app_parts
    parts["llm"].vision = LLMError("La cámara nunca usa un modelo en la nube (x-cloud): elige uno local.")
    with TestClient(app) as client:
        block = client.get("/api/status").json()["vision"]
        assert block["available"] is False and block["model"] is None and "nube" in block["reason"]


def test_patching_vision_applies_live_and_the_camera_is_reported(app_parts):
    app, _ = app_parts
    with TestClient(app) as client, client.websocket_connect("/ws?role=device") as device, \
            client.websocket_connect("/ws?role=panel") as panel:
        device.receive_json(), panel.receive_json()
        client.patch("/api/config", json={"vision": {"enabled": True, "max_side": 384}})
        event = read_until(device, "vision")[-1]["vision"]
        assert event["enabled"] is True and event["max_side"] == 384
        assert read_until(panel, "vision")[-1]["vision"] == event
        device.send_json({"type": "camera", "on": True})
        assert read_until(panel, "vision")[-1]["vision"]["camera"] is True
        assert client.get("/api/status").json()["vision"]["camera"] is True
        device.send_json({"type": "camera", "on": False})
        assert read_until(panel, "vision")[-1]["vision"]["camera"] is False


def test_look_and_frame_over_the_websocket(app_parts):
    app, parts = app_parts
    with TestClient(app) as client, client.websocket_connect("/ws?role=device") as device, \
            client.websocket_connect("/ws?role=panel") as panel:
        device.receive_json(), panel.receive_json()
        client.patch("/api/config", json=VISION_ON)
        device.send_json({"type": "camera", "on": True})
        read_until(panel, "vision")
        panel.send_json({"type": "text", "text": "¿Qué ves?", "source": "panel"})
        look = read_until(device, "look")[-1]
        assert look["id"].startswith("k") and look["max_side"] == 512
        device.send_json({"type": "frame", "id": look["id"], "mime": "image/jpeg", "bytes": len(FRAME),
                          "width": 382, "height": 512})
        device.send_bytes(FRAME)
        frames = read_until(panel, "assistant_done")
        assert frames[-1]["text"].endswith("Veo una camisa de cuadros.")
        assert parts["llm"].calls[-1][-1]["images"] == [FRAME_B64]
        assert not any(isinstance(f, bytes) for f in read_until(panel, "metrics"))
