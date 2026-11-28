import asyncio
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fakes import FakeLLM, FakeMemory, FakeSocket, FakeSTT, FakeTTS, LegacyTTS, cast_defaults, make_config, until
from jotahcron import config as C
from jotahcron import personas as P
from jotahcron.app import create_app
from jotahcron.hub import Hub
from jotahcron.session import VOICE_SAMPLE_LINE, Session
from jotahcron.speech import catalog, sherpa_tts
from jotahcron.speech.sherpa_tts import Model, SherpaTTS
from test_speech import Loader, install, no_models, tone

DEFAULTS = cast_defaults()
CAST = {p["id"]: p for p in DEFAULTS["personas"]["list"]}
SUPERTONIC_2_F3 = "supertonic-2-es-f3"


class SpeedTTS(FakeTTS):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.speeds: list[float | None] = []

    def synthesize(self, text, voice=None, speed=None):
        self.speeds.append(speed)
        return super().synthesize(text, voice)


def test_the_characters_ship_with_the_piper_voices_at_their_natural_speed():
    assert {pid: (p["voice"], p["pitch"], p["speed"]) for pid, p in CAST.items()} == {
        "jota": ("es_ES-sharvard-medium-m", 5.5, 1.0), "marina": ("auto:f", 0, 1.0), "bruno": ("auto:m", 0, 1.0),
        "mateo": ("auto:m", -3, 1.0)}
    ids = [v.id for v in catalog.VOICES]
    for default in catalog.DEFAULT_VOICES:
        voice = catalog.find_voice(default)
        assert voice.engine == "vits", default
        assert all(ids.index(default) < ids.index(v.id) for v in catalog.VOICES
                   if v.gender == voice.gender and v.id.startswith("supertonic-2-"))


def test_the_default_downloads_stay_within_budget():
    archives = {catalog.find_voice(v).archive for v in catalog.DEFAULT_VOICES}
    assert sum(a.size for a in archives) < 600e6
    for archive in archives:
        assert archive.url.startswith("https://") and len(archive.sha256) == 64 and archive.size > 0


def test_speed_is_a_clamped_character_field_in_the_public_object():
    base = {"id": "ana", "name": "Ana"}
    assert P.Persona.from_config(base).speed == 1.0
    assert P.Persona.from_config({**base, "speed": 0.85}).speed == 0.85
    assert P.Persona.from_config({**base, "speed": 9}).speed == P.SPEED_RANGE[1]
    assert P.Persona.from_config({**base, "speed": 0.1}).speed == P.SPEED_RANGE[0]
    assert P.Persona.from_config({**base, "speed": "rápido"}).speed == 1.0
    registry = P.Registry({"list": [{**base, "speed": 0.9, "pitch": -1}]})
    public = registry.public()
    assert (public["speed"], public["pitch"]) == (0.9, -1.0)


def test_with_voice_changes_only_what_is_given_and_clamps_it():
    mateo = P.Persona.from_config(CAST["mateo"])
    assert vars(mateo.with_voice()) == vars(mateo)
    other = mateo.with_voice("es_MX-ald-medium", 20, 0.01)
    assert (other.voice, other.pitch, other.speed) == ("es_MX-ald-medium", P.PITCH_RANGE[1], P.SPEED_RANGE[0])
    assert (other.name, other.gender, other.description) == (mateo.name, mateo.gender, mateo.description)
    assert mateo.with_voice("  ", "x", None).voice == mateo.voice
    assert mateo.with_voice("  ", "x", None).pitch == mateo.pitch


def take(lead_s: float, rate: int = 44100) -> np.ndarray:
    return np.concatenate([np.zeros(int(lead_s * rate), np.float32), tone(0.5, rate)])


class Takes:

    def __init__(self):
        self.leads: list[float] = []
        self.calls: list[tuple[str, float]] = []

    def __call__(self, voice):
        def generate(text, v, speed):
            self.calls.append((text, round(speed, 4)))
            return take(self.leads.pop(0) if self.leads else 0.2)
        return Model(generate, 44100)


def test_short_speedup_eases_from_short_lines_to_normal_ones():
    assert [sherpa_tts.short_speedup("a" * n) for n in (0, 7, 12, 19, 26, 60)] == pytest.approx(
        [1.25, 1.25, 1.25, 1.125, 1.0, 1.0])
    assert sherpa_tts.short_speedup("¡Sí, claro!") == 1.25


def test_supertonic_2_short_lines_go_faster_late_takes_once_more_and_the_lead_is_cut(no_models):
    install(SUPERTONIC_2_F3)
    model = Takes()
    tts = SherpaTTS(model, catalog.find_voice(SUPERTONIC_2_F3))
    model.calls.clear()
    model.leads[:] = [0.8, 0.2]
    audio = tts.synthesize("Sí, claro.", speed=0.9)
    assert model.calls == [("Sí, claro.", 1.125)] * 2
    assert audio.duration_s == pytest.approx(sherpa_tts.LEAD_S + 0.5, abs=0.011)
    long_line = "Cada decisión tiene su momento, y este parece bueno."
    model.calls.clear()
    assert tts.synthesize(long_line, speed=0.9).duration_s == pytest.approx(sherpa_tts.LEAD_S + 0.5, abs=0.011)
    assert model.calls == [(long_line, 0.9)]
    model.calls.clear()
    model.leads[:] = [1.0, 2.0]
    assert tts.synthesize("Hola, Mario.").duration_s == pytest.approx(sherpa_tts.LEAD_S + 0.5, abs=0.011)
    assert len(model.calls) == 2


def test_supertonic_3_keeps_its_speed_and_piper_its_lead(no_models):
    install("supertonic-3-es-m4", "es_MX-claude-high")
    model = Takes()
    tts = SherpaTTS(model, catalog.find_voice("supertonic-3-es-m4"))
    model.calls.clear()
    tts.synthesize("Sí, claro.", speed=0.9)
    assert model.calls == [("Sí, claro.", 0.9)]
    piper = SherpaTTS(lambda v: Model(lambda text, voice, speed: take(0.3, 22050), 22050),
                      catalog.find_voice("es_MX-claude-high"))
    assert piper.synthesize("Sí, claro.").duration_s == pytest.approx(0.8, abs=0.001)


def test_the_provider_passes_a_characters_speed_to_the_model(no_models):
    install("es_MX-claude-high")
    loader = Loader()
    tts = SherpaTTS(loader, catalog.find_voice("es_MX-claude-high"))
    loader.speeds.clear()
    tts.synthesize("Hola.")
    tts.synthesize("Hola.", speed=0.85)
    tts.synthesize("Hola.", speed=7)
    tts.synthesize("Hola.", speed=None)
    assert loader.speeds == [1.0, 0.85, 2.0, 1.0]


@pytest.fixture
async def speaking():
    cast = [dict(CAST["marina"], speed=0.9), dict(CAST["bruno"], speed=1.0), dict(CAST["mateo"], speed=0.8)]
    hub, device = Hub(), FakeSocket()
    hub.add(device, "device")
    tts = SpeedTTS()
    session = Session(make_config({"personas": {"list": cast}}), hub, FakeLLM(), FakeMemory(), tts=tts)
    session.start()

    async def drain_forever():
        drained: set[str] = set()
        while True:
            for done in device.messages("assistant_done"):
                if done["turn"] not in drained:
                    drained.add(done["turn"])
                    session.on_playback({"type": "playback", "turn": done["turn"], "event": "drained"})
            await asyncio.sleep(0.01)

    drainer = asyncio.create_task(drain_forever())
    yield session, tts, device
    drainer.cancel()
    await session.stop()


async def test_every_chunk_is_spoken_at_the_characters_speed(speaking):
    session, tts, device = speaking
    for persona_id, expected in (("marina", 0.9), ("bruno", None), ("mateo", 0.8)):
        await session.set_persona(persona_id, silent=True)
        tts.speeds.clear()
        await session.say("Una frase.")
        await until(lambda: tts.speeds, message=f"{persona_id} speaks")
        assert tts.speeds == [expected], persona_id
        await until(lambda: session.state == "idle" and session._turn is None, message="idle")


async def test_a_provider_without_speed_still_speaks(speaking):
    session, _, device = speaking
    legacy = LegacyTTS()
    session.tts = legacy
    await session.set_persona("mateo", silent=True)
    await session.say("Una frase.")
    await until(lambda: legacy.texts, message="legacy speaks")
    assert legacy.texts == ["Una frase."]


async def test_voice_sample_uses_the_cards_values_and_reaches_no_device(speaking):
    session, tts, device = speaking
    spoken = lambda: len(device.messages("audio")) + len(device.messages("speak_text"))
    before = spoken()
    audio = await session.voice_sample("mateo", voice="es_MX-ald-medium", pitch=1.5, speed=1.2)
    assert audio is not None and audio.mime == "audio/wav"
    assert tts.texts[-1] == VOICE_SAMPLE_LINE.format(name="Mateo")
    assert (tts.voices_used[-1], tts.speeds[-1]) == ("es_MX-ald-medium", 1.2)
    saved = await session.voice_sample("marina")
    assert saved is not None and (tts.voices_used[-1], tts.speeds[-1]) == (CAST["marina"]["voice"], 0.9)
    assert spoken() == before and session.state == "idle"
    with pytest.raises(KeyError):
        await session.voice_sample("nadie")
    session.tts = None
    assert await session.voice_sample("mateo") is None


@pytest.fixture
def web(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>holo</title>", encoding="utf-8")
    (tmp_path / "panel.html").write_text("<!doctype html><title>panel</title>", encoding="utf-8")
    return tmp_path


def test_voice_test_endpoint_returns_the_audio_for_the_panel(web):
    tts = SpeedTTS()
    app = create_app(make_config(), llm=FakeLLM(), stt=FakeSTT(), tts=tts, memory=FakeMemory(), warmup=False,
                     web_dir=web)
    with TestClient(app) as client:
        response = client.post("/api/personas/jotah/voice-test", json={"voice": "auto:m", "speed": 0.9})
        assert response.status_code == 200 and response.headers["content-type"] == "audio/wav"
        assert response.content[:4] == b"RIFF" and response.headers["cache-control"] == "no-store"
        assert (tts.texts[-1], tts.voices_used[-1], tts.speeds[-1]) == (
            "Hola, soy Jotah. Así suena mi voz cuando hablamos.", "auto:m", 0.9)
        assert client.post("/api/personas/mateo/voice-test").status_code == 200
        assert tts.voices_used[-1] == CAST["mateo"]["voice"]
        missing = client.post("/api/personas/nadie/voice-test", json={})
        assert missing.status_code == 404 and missing.json() == {"error": "No existe el personaje «nadie»."}
        bad = client.post("/api/personas/mateo/voice-test", json={"speed": "muy"})
        assert bad.status_code == 400 and "speed" in bad.json()["error"]


def test_voice_test_without_a_voice_provider_says_so(web):
    app = create_app(make_config({"tts": {"provider": "none"}}), llm=FakeLLM(), stt=FakeSTT(), memory=FakeMemory(),
                     warmup=False, web_dir=web)
    with TestClient(app) as client:
        response = client.post("/api/personas/marina/voice-test", json={})
        assert response.status_code == 503 and "voz" in response.json()["error"]


def test_saved_voice_settings_load_as_they_are(tmp_path):
    saved = [dict(CAST["marina"], voice=SUPERTONIC_2_F3, speed=0.95), dict(CAST["bruno"], pitch=-1.5),
             {k: v for k, v in CAST["jota"].items() if k != "speed"}]
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"personas": {"list": saved}}), encoding="utf-8")
    cast = {p["id"]: p for p in C.load_config(path, persist=False).section("personas")["list"]}
    assert (cast["marina"]["voice"], cast["marina"]["speed"]) == (SUPERTONIC_2_F3, 0.95)
    assert (cast["bruno"]["voice"], cast["bruno"]["pitch"], cast["bruno"]["speed"]) == ("auto:m", -1.5, 1.0)
    assert (cast["jota"]["voice"], cast["jota"]["pitch"], cast["jota"]["speed"]) == ("es_ES-sharvard-medium-m", 5.5, 1.0)
