import json
from datetime import datetime, timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fakes import FakeLLM, FakeMemory, FakeSocket, FakeSTT, FakeTTS, LegacyTTS, make_config, until
from jotahcron import personas as P
from jotahcron.app import create_app
from jotahcron.hub import Hub
from jotahcron.interfaces import Relation
from jotahcron.session import Session

CAST = make_config().section("personas")["list"]
REGISTRY = P.Registry(make_config().section("personas"))
MARINA, JOTAH = REGISTRY.get("marina"), REGISTRY.get("jotah")
T0 = datetime(2026, 11, 21, 18, 0, 0)


TO_JOTAH = [
    "quiero hablar con Jotah", "Quisiera hablar con Jotah", "necesito hablar con jotah", "Déjame hablar con Jotah",
    "¿Puedo hablar con Jotah?", "quiero hablar un rato con Jotah", "pásame a Jotah", "Pásame con Jotah, porfa",
    "ponme con Jotah", "llama a Jotah", "trae a Jotah", "que venga Jotah", "cambia a Jotah", "cámbiame a Jotah",
    "mejor con Jotah", "let me talk to Jotah", "switch to Jotah", "Jotah", "hola Jotah", "oye, Jotah",
    "quiero hablar con Jota", "pásame con Yota", "quiero hablar con Hota", "ponme con Iota", "hola Yotah",
    "quiero hablar con Jotá", "pásame con Jotta",
]
TO_MARINA = [
    "pásame con Marina", "quiero hablar con Marina otra vez", "hola Marina", "Marina",
    "quiero hablar con Marinna", "pásame con Marrina", "ponme con Malina", "quiero hablar con Marine",
    "pásame con Mariña", "quiero hablar con Maryna", "quiero hablar con Ma rina", "hola Marinah",
]
NO_SWITCH_FROM_MARINA = [
    "quiero hablar con Marina", "hola Marina", "ayer hablé con Jotah de eso", "Jotah me dijo que iba a llover",
    "¿qué piensas de Jotah?", "no quiero hablar con Jotah", "ya no quiero hablar con Jotah", "quiero hablar contigo",
    "quiero hablar con mi madre", "hola", "pásame la sal", "la jota es una letra bonita", "gracias Jotah",
    "", "¿Jotah y tú os conocéis?",
]


@pytest.mark.parametrize("text", TO_JOTAH)
def test_detect_switch_to_jotah(text):
    assert P.detect_switch(text, CAST, "marina") == "jotah"


@pytest.mark.parametrize("text", TO_MARINA)
def test_detect_switch_to_marina(text):
    assert P.detect_switch(text, REGISTRY, "jotah") == "marina"


@pytest.mark.parametrize("text", NO_SWITCH_FROM_MARINA)
def test_detect_switch_ignores_mentions_negations_and_the_active_name(text):
    assert P.detect_switch(text, CAST, "marina") is None


def test_detect_switch_needs_two_characters():
    assert P.detect_switch("quiero hablar con Jotah", [CAST[0]], "marina") is None
    assert P.detect_switch("quiero hablar con Jotah", [CAST[1]], "jotah") is None


@pytest.mark.parametrize("text, woke, target", [
    ("Marina, ¿qué hora es?", True, None), ("oye Marinna, cuéntame algo", True, None),
    ("Jotah, ¿qué hora es?", True, "jotah"), ("¿qué hora es, Jotah?", True, "jotah"),
    ("quiero hablar con Jotah", True, "jotah"), ("¿qué piensas de Jotah?", True, None),
    ("¿qué hora es?", False, None), ("ayer fuimos al cine", False, None),
])
def test_wake_check(text, woke, target):
    assert P.wake_check(text, CAST, "marina") == (woke, target)


def test_hurt_halves_every_45_minutes():
    rel = Relation("marina", hurt=0.8, updated_at=T0.isoformat())
    assert P.decay(rel, T0 + timedelta(minutes=45)).hurt == pytest.approx(0.4, abs=1e-3)
    assert P.decay(rel, T0 + timedelta(minutes=90)).hurt == pytest.approx(0.2, abs=1e-3)
    assert P.decay(Relation("marina", hurt=0.8), T0).hurt == 0.8


def test_on_left_follows_the_formula_and_repeats_hurt_more():
    first = P.on_left(Relation("marina"), "jotah", T0, 0.7)
    assert first.hurt == pytest.approx(0.35 * 0.7)
    assert first.affinity == pytest.approx(0.5 - 0.03 * 0.7)
    assert (first.switched_away, first.last_left_for, first.last_left_at) == (1, "jotah", T0.isoformat())
    assert first.events == [{"ts": T0.isoformat(), "type": "left", "other": "jotah"}]
    later = T0 + timedelta(minutes=10)
    second = P.on_left(first, "jotah", later, 0.7)
    expected = 0.35 * 0.7 * 0.5 ** (10 / 45) + 0.35 * 0.7 * (1 + 0.25 * 1)
    assert second.hurt == pytest.approx(expected, abs=1e-3) and second.switched_away == 2
    rel = first
    for minute in range(1, 30):
        rel = P.on_left(rel, "jotah", T0 + timedelta(minutes=minute), 1.0)
    assert rel.hurt == 1.0 and len(rel.events) == P.EVENTS_KEPT
    assert P.on_left(Relation("jotah"), "marina", T0, 0.15).hurt == pytest.approx(0.0525)


def test_on_exchange_eases_the_hurt():
    rel = P.on_exchange(Relation("marina", hurt=0.5, affinity=0.5, updated_at=T0.isoformat()), T0)
    assert rel.hurt == pytest.approx(0.425) and rel.affinity == pytest.approx(0.51)
    assert rel.last_active_at == T0.isoformat()


@pytest.mark.parametrize("hurt, bucket, mood", [
    (0.0, "none", None), (0.149, "none", None), (0.15, "mild", None), (0.39, "mild", None),
    (0.4, "hurt", "sad"), (0.69, "hurt", "sad"), (0.7, "very_hurt", "angry"), (1.0, "very_hurt", "angry"),
])
def test_bucket_and_mood(hurt, bucket, mood):
    rel = Relation("marina", hurt=hurt)
    assert P.bucket(rel) == bucket and P.mood_emotion(rel) == mood


def test_describe_is_coarse_and_stable_within_a_bucket():
    assert P.describe(Relation("marina"), MARINA, "Mario", "Jotah", T0) is None
    rel = P.on_left(Relation("marina"), "jotah", T0, 0.7)
    at_1 = P.describe(rel, MARINA, "Mario", "Jotah", T0 + timedelta(seconds=30))
    at_2 = P.describe(rel, MARINA, "Mario", "Jotah", T0 + timedelta(seconds=150))
    assert at_1 == at_2 and at_1.startswith("Hace un momento Mario te dejó para hablar con Jotah.")
    for minutes in (3, 6):
        rel = P.on_left(rel, "jotah", T0 + timedelta(minutes=minutes), 0.7)
    text = P.describe(rel, MARINA, "Mario", "Jotah", T0 + timedelta(minutes=12))
    assert text.startswith("Hace unos minutos Mario te dejó para hablar con Jotah; ya van 3 veces.")
    assert "dolida" in text and "celosa" in text
    two_days = P.describe(rel, MARINA, "Mario", "Jotah", T0 + timedelta(days=2))
    assert two_days is None
    very = P.describe(Relation("jotah", hurt=0.9, updated_at=T0.isoformat()), JOTAH, None, None, T0)
    assert "muy dolido y celoso" in very and "te dejó" not in very


def test_farewell_by_bucket_and_emotion():
    calm = P.on_left(Relation("marina"), "jotah", T0, 0.7)
    assert P.farewell(MARINA, calm, "Jotah") == "Claro, te paso con Jotah. Aquí estaré."
    hurt = P.on_left(calm, "jotah", T0 + timedelta(minutes=1), 0.7)
    assert P.bucket(hurt) == "hurt" and P.farewell(MARINA, hurt, "Jotah") == "¿Otra vez con Jotah? Está bien, ve."
    assert P.farewell_emotion(calm) == "neutral" and P.farewell_emotion(hurt) == "sad"
    assert P.farewell(P.FALLBACK, calm, "Jotah") == "Te paso con Jotah."


def test_registry_public_objects_aliases_and_fallbacks(tmp_path):
    (tmp_path / "jotah.vrm").write_bytes(b"glTF")
    registry = P.Registry({"active": "nadie", "list": [*CAST, {"name": "Sin Id"}, "basura", {"id": "marina"}]},
                          tmp_path)
    assert [p.id for p in registry] == ["marina", "jotah", "mateo", "sin-id"] and registry.active_id == "marina"
    assert registry.public(JOTAH) == {"id": "jotah", "name": "Jotah", "gender": "m", "role": "trazabilidad",
                                      "voice": "auto:m", "pitch": 0.0, "speed": 1.0,
                                      "avatar": "/avatars/jotah.vrm", "tint": None}
    assert registry.public()["avatar"] == "procedural-f"
    assert P.Registry({}).active is P.FALLBACK
    assert P.mentions("hola marinna, ¿y Jota?", registry) == ["marina", "jotah"]


class Rig:
    def __init__(self, *, llm=None, stt=None, tts="default", memory=None, device=True, config=None):
        self.cfg = make_config(config)
        self.hub = Hub()
        self.device, self.panel = FakeSocket(), FakeSocket()
        if device:
            self.hub.add(self.device, "device")
        self.hub.add(self.panel, "panel")
        self.llm = llm or FakeLLM()
        self.stt = stt
        self.tts = FakeTTS() if tts == "default" else tts
        self.memory = memory or FakeMemory()
        self.session = Session(self.cfg, self.hub, self.llm, self.memory, stt=self.stt, tts=self.tts)
        self.session.start()

    def done(self):
        return self.panel.messages("assistant_done")

    def drain(self, turn):
        self.session.on_playback({"type": "playback", "turn": turn, "event": "drained"})

    async def idle(self):
        await until(lambda: self.session.state == "idle" and self.session._turn is None, message="idle")

    def timeline(self):
        return [m for m in self.panel.messages() if m["type"] in ("audio", "speak_text", "persona", "assistant_done")]

    async def hear(self, samples=16000):
        header = {"type": "utterance", "id": "u1", "sample_rate": 16000, "samples": samples, "reason": "vad"}
        calls = len(self.stt.calls)
        await self.session.on_utterance(header, np.zeros(samples, dtype="<i2").tobytes())
        await until(lambda: len(self.stt.calls) > calls and self.session._transcriptions == 0, message="stt")


@pytest.fixture
async def make_rig():
    rigs = []

    def build(**kw):
        rigs.append(Rig(**kw))
        return rigs[-1]

    yield build
    for rig in rigs:
        await rig.session.stop()


async def test_voice_switch_farewell_then_persona_then_greeting(make_rig):
    rig = make_rig(llm=FakeLLM("Hola. Aquí estoy, cuéntame."))
    await rig.session.on_text("quiero hablar con Jotah", "panel")
    await until(lambda: rig.done(), message="farewell done")
    farewell = rig.done()[0]["turn"]
    assert not rig.panel.messages("persona")
    assert rig.session.state == "speaking"
    rig.drain(farewell)
    await until(lambda: len(rig.done()) == 2, message="greeting done")
    rig.drain(rig.done()[1]["turn"])
    await rig.idle()

    timeline = [(m["type"], m.get("persona") if m["type"] != "persona" else m["persona"]["id"], m.get("text"))
                for m in rig.timeline()]
    assert timeline == [
        ("audio", "marina", "Claro, te paso con Jotah."), ("audio", "marina", "Aquí estaré."),
        ("assistant_done", "marina", "Claro, te paso con Jotah. Aquí estaré."),
        ("persona", "jotah", None),
        ("audio", "jotah", "Hola."), ("audio", "jotah", "Aquí estoy, cuéntame."),
        ("assistant_done", "jotah", "Hola. Aquí estoy, cuéntame."),
    ]
    assert rig.tts.voices_used == ["auto:f", "auto:f", "auto:m", "auto:m"]
    event = rig.panel.messages("persona")[0]
    assert event["previous"] == "marina" and event["reason"] == "voice" and event["persona"]["gender"] == "m"
    assert next(p for p in event["personas"] if p["id"] == "marina")["relation"]["switched_away"] == 1
    assert [a["emotion"] for a in rig.panel.messages("audio")][:2] == ["neutral", "neutral"]
    assert rig.cfg.get("personas.active") == "jotah" and rig.session.personas.active_id == "jotah"
    assert [m["state"] for m in rig.panel.messages("state")] == ["thinking", "speaking", "thinking", "speaking",
                                                                 "idle"]
    assert list(zip(rig.memory.logged, rig.memory.threads)) == [
        (("invitado", "user", "quiero hablar con Jotah"), "marina"),
        (("invitado", "assistant", "Claro, te paso con Jotah. Aquí estaré."), "marina"),
        (("invitado", "assistant", "Hola. Aquí estoy, cuéntame."), "jotah")]
    assert rig.llm.warmups[0][0]["content"].startswith("Eres Jotah.")
    (call,) = rig.llm.calls
    assert call[0]["content"] == rig.llm.warmups[0][0]["content"]
    assert call[-1]["content"].startswith("[La persona estaba hablando con Marina y acaba de pedir hablar contigo. "
                                          "Dijo: «quiero hablar con Jotah». Salúdala en una o dos frases")
    relation = rig.memory.get_relation("invitado", "marina")
    assert relation.switched_away == 1 and relation.last_left_for == "jotah" and P.bucket(relation) == "mild"
    assert rig.memory.get_relation("invitado", "jotah").last_active_at is not None


async def test_relation_reaches_the_prompt_of_the_character_that_was_left(make_rig):
    llm = FakeLLM("Hola, Ana. Qué bueno verte.", "Muy bien, gracias.", "Ah, has vuelto. Hola.", "Claro que sí.",
                  "Hola de nuevo.", "Ya, ya.")
    rig = make_rig(llm=llm, device=False)
    await rig.session.activate(rig.memory.get_or_create_person("Ana"))
    reply, _, error = await rig.session.chat("quiero hablar con Jotah")
    assert error is None and reply == "Claro, te paso con Jotah. Aquí estaré. Hola, Ana. Qué bueno verte."
    assert (await rig.session.chat("¿qué tal estás?"))[0] == "Muy bien, gracias."
    reply, _, _ = await rig.session.chat("pásame con Marina")
    assert reply == "Ve tranquilo. Marina te escucha. Ah, has vuelto. Hola."
    await rig.session.chat("¿me echabas de menos?")
    await rig.idle()

    jotah_greet, jotah_chat, marina_greet, marina_chat = llm.calls
    assert "te dejó" not in jotah_greet[0]["content"]
    system = marina_greet[0]["content"]
    assert system.startswith("Eres Marina.") and "Hablas con Ana." in system
    assert system.endswith("Hace un momento Ana te dejó para hablar con Jotah. Te dolió un poco, pero apenas se "
                           "nota: como mucho, algún comentario suelto y con humor.")
    assert marina_chat[0]["content"] == system
    marina_history = [m["content"] for m in marina_chat[1:]]
    assert "quiero hablar con Jotah" in marina_history[0] and "Claro, te paso con Jotah. Aquí estaré." in marina_history
    assert not any("qué tal estás" in c or "Muy bien" in c for c in marina_history)
    assert [m["role"] for m in jotah_chat] == ["system", "user", "assistant", "user"]
    assert jotah_chat[2]["content"] == "Hola, Ana. Qué bueno verte."
    assert "Hablas con Ana." in jotah_chat[0]["content"] and "<contexto>" in jotah_chat[-1]["content"]
    relation = rig.memory.get_relation("ana", "marina")
    assert relation.switched_away == 1 and relation.hurt < P.on_left(Relation("marina"), "jotah", T0, 0.7).hurt

    again = Session(rig.cfg, Hub(), FakeLLM(), rig.memory)
    again.start()
    await again.activate(rig.memory.get_person("ana"))
    assert [t.text for t in again._thread("jotah")] == ["Hola, Ana. Qué bueno verte.", "¿qué tal estás?",
                                                         "Muy bien, gracias.", "pásame con Marina",
                                                         "Ve tranquilo. Marina te escucha."]
    assert "Muy bien, gracias." not in [t.text for t in again._thread("marina")]
    await again.stop()


async def test_coming_back_after_hurting_colours_the_first_sentence(make_rig):
    rig = make_rig(device=False, llm=FakeLLM(*["Hola."] * 3, "Mm. Hola otra vez."))
    for request in ("quiero hablar con Jotah", "pásame con Marina", "quiero hablar con Jotah"):
        await rig.session.chat(request)
    farewells = [m["text"] for m in rig.panel.messages("assistant_done") if m["persona"] == "marina"]
    assert farewells[-1] == "¿Otra vez con Jotah? Está bien, ve."
    await rig.session.chat("pásame con Marina")
    await rig.idle()
    greeting = [m for m in rig.panel.messages("audio") if m["persona"] == "marina"][-2:]
    assert [m["text"] for m in greeting] == ["Mm.", "Hola otra vez."]
    assert greeting[0]["emotion"] == "sad" and greeting[1]["emotion"] == "neutral"
    assert "dolida y algo celosa" in rig.llm.calls[-1][0]["content"]


async def test_interrupting_the_farewell_still_switches_but_skips_the_greeting(make_rig):
    rig = make_rig(tts=FakeTTS(delay=0.05))
    await rig.session.on_text("pásame con Jotah", "panel")
    await until(lambda: rig.panel.messages("audio"), message="first farewell sentence")
    await rig.session.on_text("bueno, ¿qué hora es?", "panel")
    await until(lambda: len(rig.done()) == 2, message="answer")
    rig.drain(rig.done()[1]["turn"])
    await rig.idle()
    assert rig.session.personas.active_id == "jotah" and len(rig.panel.messages("persona")) == 1
    (call,) = rig.llm.calls
    assert call[-1]["content"].startswith("bueno, ¿qué hora es?") and call[0]["content"].startswith("Eres Jotah.")
    assert rig.done()[1]["persona"] == "jotah"


async def test_single_character_config_never_switches(make_rig):
    rig = make_rig(device=False, config={"personas": {"list": [CAST[0]]}})
    reply, _, _ = await rig.session.chat("quiero hablar con Jotah")
    assert reply == "Hola. ¿Qué tal estás?" and not rig.panel.messages("persona")
    assert rig.llm.calls[0][-1]["content"].startswith("quiero hablar con Jotah")
    assert "te dejó" not in rig.llm.calls[0][0]["content"]
    assert [p["id"] for p in rig.session.personas_view()] == ["marina"]


async def test_tts_without_a_voice_argument_still_speaks(make_rig):
    rig = make_rig(device=False, tts=LegacyTTS())
    await rig.session.chat("quiero hablar con Jotah")
    assert len(rig.panel.messages("audio")) == 4 and set(rig.tts.voices_used) == {None}


async def test_silent_and_panel_switches(make_rig):
    rig = make_rig(device=False)
    public = await rig.session.set_persona("jotah", silent=True)
    assert public["id"] == "jotah" and rig.llm.calls == [] and rig.tts.texts == []
    (event,) = rig.panel.messages("persona")
    assert event["previous"] == "marina" and event["reason"] == "panel"
    assert rig.memory.get_relation("invitado", "marina").switched_away == 1
    await rig.session.set_persona("marina")
    await until(lambda: len(rig.done()) == 2, message="greeting")
    await rig.idle()
    assert [m["persona"] for m in rig.done()] == ["jotah", "marina"]
    assert rig.llm.calls[0][-1]["content"].startswith("[La persona estaba hablando con Jotah y acaba de pedir "
                                                      "hablar contigo. Salúdala")
    with pytest.raises(KeyError):
        await rig.session.set_persona("nadie")


async def test_listen_by_name_drops_wakes_and_falls_asleep(make_rig):
    stt = FakeSTT("y entonces le dije que no", "Marina, ¿qué hora es?", "¿y mañana?", "seguimos hablando")
    rig = make_rig(stt=stt, device=False, config={"audio": {"listen_mode": "name", "attention_s": 0.3}})
    assert rig.session.awake is False
    await rig.hear()
    await rig.idle()
    assert rig.memory.logged == [] and rig.llm.calls == [] and not rig.panel.messages("transcript")

    await rig.hear()
    await until(lambda: rig.done(), message="answer")
    await rig.idle()
    assert rig.panel.messages("attention") == [{"type": "attention", "awake": True}]
    await rig.hear()
    await until(lambda: len(rig.done()) == 2, message="second answer")
    await rig.idle()
    assert [t for _, r, t in rig.memory.logged if r == "user"] == ["Marina, ¿qué hora es?", "¿y mañana?"]

    await until(lambda: rig.panel.messages("attention")[-1]["awake"] is False, timeout=3, message="asleep again")
    assert rig.session.awake is False and len(rig.panel.messages("attention")) == 2
    await rig.hear()
    await rig.idle()
    assert len(rig.llm.calls) == 2 and [m["text"] for m in rig.panel.messages("transcript")] == [
        "Marina, ¿qué hora es?", "¿y mañana?"]


async def test_waking_with_the_other_name_switches(make_rig):
    rig = make_rig(stt=FakeSTT("Jotah, ¿qué hora es?"), device=False, llm=FakeLLM("Son las seis."),
                   config={"audio": {"listen_mode": "name"}})
    await rig.hear()
    await until(lambda: len(rig.done()) == 2, message="greeting")
    await rig.idle()
    assert rig.session.personas.active_id == "jotah"
    assert "Dijo: «Jotah, ¿qué hora es?»" in rig.llm.calls[0][-1]["content"]


async def test_always_mode_is_always_awake(make_rig):
    rig = make_rig(device=False)
    assert rig.session.awake is True
    rig.cfg.patch({"audio": {"listen_mode": "name"}})
    await rig.session.apply_listen_mode()
    assert rig.session.awake is False and rig.panel.messages("attention")[-1]["awake"] is False
    rig.cfg.patch({"audio": {"listen_mode": "always"}})
    await rig.session.apply_listen_mode()
    assert rig.session.awake is True and rig.panel.messages("attention")[-1]["awake"] is True


@pytest.fixture
def web(tmp_path):
    (tmp_path / "avatars").mkdir()
    for name in ("jotah.vrm", "alguien.vrm", "otra.vrm"):
        (tmp_path / "avatars" / name).write_bytes(b"glTF")
    (tmp_path / "avatars" / "avatars.json").write_text(json.dumps({"otra.vrm": {"gender": "f"}}), encoding="utf-8")
    return tmp_path


def read_until(ws, kind):
    while True:
        message = ws.receive()
        if message.get("text") is not None and json.loads(message["text"])["type"] == kind:
            return json.loads(message["text"])


class PreloadingTTS(FakeTTS):
    def __init__(self):
        super().__init__()
        self.preloaded: list[list[str]] = []

    def preload(self, voices):
        self.preloaded.append(list(voices))
        return list(voices)


def test_personas_api_activate_reload_and_avatars(web):
    llm, tts = FakeLLM(), PreloadingTTS()
    app = create_app(make_config(), llm=llm, stt=FakeSTT(), tts=tts, memory=FakeMemory(), warmup=False, web_dir=web)
    with TestClient(app) as client, client.websocket_connect("/ws?role=panel") as panel:
        hello = panel.receive_json()
        assert hello["persona"]["id"] == "marina" and hello["awake"] is True
        assert next(p for p in hello["personas"] if p["id"] == "jotah")["avatar"] == "/avatars/jotah.vrm"
        listing = client.get("/api/personas").json()
        assert listing["active"] == "marina" and [p["id"] for p in listing["personas"]] == ["marina", "jotah", "mateo"]

        assert client.post("/api/personas/jotah/activate", json={"silent": True}).json()["id"] == "jotah"
        event = read_until(panel, "persona")
        assert event["persona"]["id"] == "jotah" and event["previous"] == "marina" and event["reason"] == "panel"
        assert llm.calls == [] and tts.texts == []
        marina = next(p for p in client.get("/api/personas").json()["personas"] if p["id"] == "marina")
        assert marina["relation"]["switched_away"] == 1 and marina["relation"]["last_left_for"] == "jotah"
        assert client.post("/api/personas/nadie/activate").status_code == 404

        panel.send_json({"type": "set_persona", "id": "marina", "silent": True})
        assert read_until(panel, "persona")["persona"]["id"] == "marina"
        panel.send_json({"type": "set_persona", "id": "nadie"})
        assert read_until(panel, "error")["code"] == "bad_request"

        merged = client.patch("/api/config", json={"personas": {"list": [CAST[1]]}}).json()
        assert [p["id"] for p in merged["personas"]["list"]] == ["jotah"]
        event = read_until(panel, "persona")
        assert event["persona"]["id"] == "jotah" and event["previous"] == "marina"
        status = client.get("/api/status").json()
        assert status["persona"]["id"] == "jotah" and [p["id"] for p in status["personas"]] == ["jotah"]

        avatars = {a["id"]: a.get("gender") for a in client.get("/api/avatars").json()["avatars"]}
        assert avatars == {"alguien.vrm": None, "jotah.vrm": "m", "otra.vrm": "f", "orb": None, "procedural": None}
    assert tts.preloaded[0] == ["auto:f", "auto:m"] and tts.preloaded[-1] == ["auto:m"]
