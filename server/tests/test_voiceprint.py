from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import threading
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fakes import FakeLLM, FakeMemory, FakeSTT, FakeTTS, default_config, make_config, until
from jotahcron import voiceprint as vp
from jotahcron.app import create_app

ROOT = Path(__file__).resolve().parents[2]
RATE = 16000
PHONE = ("192.168.137.20", 50000)


def voice(freq: float, seconds: float = 2.5, level: float = 0.05, *, noise: float = 0.0005, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * RATE)) / RATE
    envelope = 0.2 + 0.8 * np.abs(np.sin(2 * np.pi * 2.5 * t))
    speech = np.sin(2 * np.pi * freq * t) * envelope
    speech *= level / np.sqrt(np.mean(speech ** 2))
    x = np.concatenate([np.zeros(int(0.3 * RATE)), speech, np.zeros(int(0.24 * RATE))])
    x = x + rng.standard_normal(len(x)) * noise
    return vp.to_pcm16(x)


class FakeSpeakerModel:

    id = vp.MODEL_ID
    dim = 24

    def __init__(self):
        self.calls = 0
        self._lock = threading.Lock()

    def embed(self, samples: np.ndarray):
        with self._lock:
            self.calls += 1
        if len(samples) < RATE // 4:
            return None
        spectrum = np.abs(np.fft.rfft(samples))
        freq = np.fft.rfftfreq(len(samples), 1 / RATE)[int(np.argmax(spectrum))]
        centres = np.linspace(np.log2(80), np.log2(640), self.dim)
        vector = np.exp(-(((np.log2(max(freq, 1.0)) - centres) / 0.12) ** 2))
        return (vector / np.linalg.norm(vector)).astype(np.float32)


class Hub:
    def __init__(self):
        self.broadcasts: list[dict] = []
        self.sent: list[tuple] = []
        self.phone = False
        self._connections: dict = {}

    async def broadcast(self, message):
        self.broadcasts.append(message)

    async def send(self, conn, message, payload=None):
        self.sent.append((conn, message))
        return True

    def phone_connected(self):
        return self.phone

    def last(self, state=None, kind="voice_calibration"):
        found = [m for m in self.broadcasts if m["type"] == kind and (state is None or m.get("state") == state)]
        return found[-1] if found else None


class Session:
    def __init__(self, stt=None):
        self.voice_gate = None
        self.stt = stt
        self._stt_lock = threading.Lock()
        self.interrupts: list[str] = []

    async def interrupt(self, reason="button"):
        self.interrupts.append(reason)


class Conn:
    def __init__(self, remote=False, role="device"):
        self.remote, self.role = remote, role


def gate(tmp_path=None, *, stt=None, model=True, overrides=None):
    cfg = default_config(overrides)
    hub, session = Hub(), Session(stt)
    fake = FakeSpeakerModel() if model else None
    g = vp.VoiceGate(cfg, hub, session, folder=tmp_path, load_model=(lambda: fake) if model else None)
    return g, hub, session, fake


async def calibrate(g, hub, conn, freqs, level=0.05):
    started = await g.begin()
    cal_id = started["id"]
    asked = list(range(len(started["phrases"])))
    k = 0
    while asked:
        index = asked.pop(0)
        freq = freqs[k] if k < len(freqs) else freqs[0]
        k += 1
        header = {"type": "voice_sample", "id": cal_id, "index": index, "sample_rate": RATE}
        await g.on_sample(conn, header, voice(freq, level=level, seed=k).tobytes())
        result = hub.sent[-1][1]
        assert result["type"] == "voice_sample_result", result
        if not result["ok"]:
            raise AssertionError(result)
        repeat = hub.last("repeat")
        if not asked and repeat is not None and repeat["id"] == cal_id and repeat.get("_seen") is None:
            repeat["_seen"] = True
            asked = list(repeat["indices"])
    return cal_id


def test_a_phrase_is_measured_from_its_speech_and_the_room_around_it():
    levels = vp.measure_phrase(voice(200, 2.5, 0.05), RATE)
    assert levels["speech_s"] == pytest.approx(2.5, abs=0.25)
    assert levels["voice_rms"] == pytest.approx(0.05 * 1.2, rel=0.35)
    assert levels["noise_rms"] < 0.002 and not levels["clipped"]


def test_the_thresholds_sit_under_the_voice_and_the_no_under_it_too():
    levels = [vp.measure_phrase(voice(200, 2.5, lv), RATE) for lv in (0.05, 0.055, 0.045, 0.05, 0.052)]
    th = vp.thresholds(levels)
    voice_rms = th["voice_rms"]
    assert th["threshold"] == pytest.approx(voice_rms * 10 ** (-10 / 20), rel=0.05)
    assert th["near_threshold"] == pytest.approx(voice_rms * 10 ** (-5 / 20), rel=0.05)
    assert th["near_threshold"] >= th["threshold"] * vp.NEAR_OVER_THRESHOLD
    assert th["near_factor"] == pytest.approx(th["near_threshold"] / th["threshold"], abs=0.01)
    assert vp.thresholds([vp.measure_phrase(voice(200, 2.5, 0.006), RATE)] * 3)["threshold"] == vp.THRESHOLD_MIN
    assert vp.thresholds([vp.measure_phrase(voice(200, 2.5, 0.6), RATE)] * 3)["threshold"] == vp.THRESHOLD_MAX


def test_a_loud_room_is_reported_with_the_levels():
    levels = [vp.measure_phrase(voice(200, 2.5, 0.05), RATE)] * 3
    assert vp.thresholds(levels, noise_rms=0.01)["noise_limited"] is True
    assert vp.thresholds(levels, noise_rms=0.0005)["noise_limited"] is False


@pytest.mark.parametrize("pcm, reason", [
    (voice(200, 0.6, 0.05), "short"),
    (voice(200, 2.5, 0.002), "quiet"),
    (vp.to_pcm16(np.clip(vp.to_float(voice(200, 2.5, 0.05)) * 40, -1, 1)), "loud"),
    (voice(200, 2.5, 0.01, noise=0.006), "noisy"),
    (voice(200, 2.5, 0.05), None),
])
def test_a_phrase_too_short_quiet_loud_or_noisy_is_asked_again(pcm, reason):
    assert vp.phrase_problem(vp.measure_phrase(pcm, RATE)) == reason


def test_the_transcript_must_hold_most_of_the_phrase():
    phrase = vp.PHRASES[3]
    assert vp.reads_like("el perro de mi vecino ladra todas las mañanas", phrase)
    assert vp.reads_like("perro de mi vecina ladra todas mañana", phrase)
    assert not vp.reads_like("hola qué tal", phrase)
    assert not vp.reads_like("", phrase)


async def test_enrolling_learns_the_voice_and_turns_only_my_voice_on(tmp_path):
    g, hub, session, model = gate(tmp_path)
    assert session.voice_gate is None and g.only_my_voice is False
    await calibrate(g, hub, Conn(), [200])
    done = hub.last("done")
    assert done["voiceprint"] is True and done["device"] == "pc"
    assert "Aprendí tu voz" in done["text"] and "«no»" in done["text"]
    assert g.only_my_voice is True and session.voice_gate is g
    view = g.view()
    assert view["active"] and view["devices"]["pc"]["voiceprint"] and view["devices"]["pc"]["in_use"]
    assert view["devices"]["phone"] is None
    assert session.interrupts == ["button"]


async def test_the_owner_is_let_in_and_another_voice_is_not(tmp_path):
    g, hub, session, model = gate(tmp_path)
    await calibrate(g, hub, Conn(), [200])
    assert await g.allows(voice(200, 2.0, 0.03, seed=9), RATE) is True
    assert await g.allows(voice(205, 2.0, 0.08, seed=8), RATE) is True
    assert await g.allows(voice(330, 2.0, 0.05, seed=7), RATE) is False
    assert g.last["allowed"] is False and g.last["score"] < vp.SIMILARITY


async def test_too_little_speech_is_let_through_without_looking(tmp_path):
    g, hub, session, model = gate(tmp_path)
    await calibrate(g, hub, Conn(), [200])
    calls = model.calls
    assert await g.allows(voice(330, 0.6, 0.05), RATE) is True
    assert model.calls == calls


async def test_with_only_my_voice_off_there_is_no_gate_and_no_model(tmp_path):
    g, hub, session, model = gate(tmp_path)
    await calibrate(g, hub, Conn(), [200])
    g.cfg.patch({"audio": {"only_my_voice": False}})
    await g.on_audio_patch({"only_my_voice": False})
    assert session.voice_gate is None and g.model is None
    assert await g.allows(voice(330), RATE) is True
    g.cfg.patch({"audio": {"only_my_voice": True}})
    await g.on_audio_patch({"only_my_voice": True})
    await until(lambda: g.model is not None, message="the model loads again in the background")
    assert session.voice_gate is g


async def test_a_phone_without_a_voiceprint_of_its_own_hears_everybody(tmp_path):
    g, hub, session, model = gate(tmp_path)
    await calibrate(g, hub, Conn(), [200])
    hub.phone = True
    assert await g.allows(voice(330), RATE) is True
    assert g.view()["listening"] == "phone"


async def test_phrases_that_disagree_are_asked_again(tmp_path):
    g, hub, session, model = gate(tmp_path)
    await calibrate(g, hub, Conn(), [200, 200, 330, 200, 200])
    repeat = hub.last("repeat")
    assert repeat["indices"] == [2] and repeat["reason"] == "inconsistent"
    assert "otra vez" in repeat["message"]
    done = hub.last("done")
    assert done["voiceprint"] is True
    assert await g.allows(voice(200, 2.0, seed=3), RATE) is True


async def test_phrases_that_never_agree_leave_the_levels_and_no_voiceprint(tmp_path):
    g, hub, session, model = gate(tmp_path, overrides={"audio": {"calibration_phrases": 3}})
    started = await g.begin()
    freqs = iter([120, 220, 420] * 5)
    pending = [0, 1, 2]
    while pending:
        index = pending.pop(0)
        await g.on_sample(Conn(), {"type": "voice_sample", "id": started["id"], "index": index},
                          voice(next(freqs)).tobytes())
        if not pending and g.calibrating:
            pending = list(hub.last("repeat")["indices"])
            hub.broadcasts = [m for m in hub.broadcasts if m.get("state") != "repeat"]
    done = hub.last("done")
    assert done["voiceprint"] is False and done["note"] == "inconsistent"
    assert "No pude aprender tu voz" in done["text"]
    assert g.only_my_voice is False and session.voice_gate is None
    assert g.view()["devices"]["pc"]["in_use"] is True


async def test_without_a_speaker_model_only_the_levels_are_calibrated(tmp_path):
    g, hub, session, _ = gate(tmp_path, model=False)
    await calibrate(g, hub, Conn(), [200])
    done = hub.last("done")
    assert done["voiceprint"] is False and done["note"] is None
    assert g.view()["model"] == "none" and g.view()["devices"]["pc"]["threshold"] > 0


async def test_a_phrase_that_is_not_the_one_asked_for_is_asked_again(tmp_path):
    stt = FakeSTT("cualquier otra cosa", vp.PHRASES[0])
    g, hub, session, model = gate(tmp_path, stt=stt)
    started = await g.begin()
    header = {"type": "voice_sample", "id": started["id"], "index": 0, "sample_rate": RATE}
    await g.on_sample(Conn(), header, voice(200).tobytes())
    assert hub.sent[-1][1]["ok"] is False and hub.sent[-1][1]["reason"] == "unclear"
    await g.on_sample(Conn(), header, voice(200).tobytes())
    assert hub.sent[-1][1]["ok"] is True and hub.sent[-1][1]["next"] == 1


async def test_clearing_forgets_the_voice_and_turns_the_switch_off(tmp_path):
    g, hub, session, model = gate(tmp_path)
    await calibrate(g, hub, Conn(), [200])
    assert (tmp_path / vp.STORE_FILE).is_file()
    view = await g.clear()
    assert view["devices"] == {"pc": None, "phone": None}
    assert g.only_my_voice is False and session.voice_gate is None and g.model is None
    assert not (tmp_path / vp.STORE_FILE).exists()
    assert hub.broadcasts[-1]["type"] == "voice"


async def test_the_manual_threshold_wins_over_a_calibration(tmp_path):
    g, hub, session, model = gate(tmp_path)
    await calibrate(g, hub, Conn(), [200])
    await g.on_audio_patch({"vad_threshold": 0.03})
    entry = g.view()["devices"]["pc"]
    assert entry["in_use"] is False and entry["threshold"] > 0
    assert hub.broadcasts[-1]["type"] == "voice"
    assert session.voice_gate is g
    await calibrate(g, hub, Conn(), [200])
    assert g.view()["devices"]["pc"]["in_use"] is True


async def test_only_embeddings_levels_model_and_date_are_stored(tmp_path):
    g, hub, session, model = gate(tmp_path)
    await calibrate(g, hub, Conn(), [200])
    assert sorted(p.name for p in tmp_path.iterdir()) == [vp.STORE_FILE]
    data = json.loads((tmp_path / vp.STORE_FILE).read_text(encoding="utf-8"))
    entry = data["devices"]["pc"]
    assert set(entry) == {"at", "in_use", "phrases", "levels", "voiceprint"}
    assert set(entry["voiceprint"]) == {"model", "dim", "centroid", "embeddings", "consistency"}
    assert entry["voiceprint"]["model"] == vp.MODEL_ID and len(entry["voiceprint"]["embeddings"]) == 5
    again, hub2, session2, model2 = gate(tmp_path, overrides={"audio": {"only_my_voice": True}})
    assert again.model is None and again.wanted()
    again.start()
    await until(lambda: session2.voice_gate is again, message="the gate on after a restart")
    assert await again.allows(voice(330), RATE) is False


async def test_a_voiceprint_of_another_model_is_not_used(tmp_path):
    g, hub, session, model = gate(tmp_path)
    await calibrate(g, hub, Conn(), [200])
    data = json.loads((tmp_path / vp.STORE_FILE).read_text(encoding="utf-8"))
    data["devices"]["pc"]["voiceprint"]["model"] = "an-older-model"
    (tmp_path / vp.STORE_FILE).write_text(json.dumps(data), encoding="utf-8")
    again, _, session2, _ = gate(tmp_path, overrides={"audio": {"only_my_voice": True}})
    assert not again.wanted() and again.view()["devices"]["pc"]["stale_voiceprint"] is True
    again.start()
    assert session2.voice_gate is None


async def test_a_sample_from_the_wrong_device_or_calibration_is_refused(tmp_path):
    g, hub, session, model = gate(tmp_path)
    started = await g.begin()
    await g.on_sample(Conn(remote=True), {"id": started["id"], "index": 0}, voice(200).tobytes())
    assert hub.sent[-1][1]["reason"] == "stale"
    await g.on_sample(Conn(), {"id": "c999", "index": 0}, voice(200).tobytes())
    assert hub.sent[-1][1]["reason"] == "stale"
    await g.on_sample(Conn(), {"id": started["id"], "index": 9}, voice(200).tobytes())
    assert hub.sent[-1][1]["reason"] == "stale"


async def test_leaving_or_cancelling_ends_a_calibration(tmp_path):
    g, hub, session, model = gate(tmp_path)
    await g.begin()
    await g.forget(Conn(role="panel"))
    assert g.calibrating
    await g.forget(Conn())
    assert not g.calibrating and hub.last("cancelled")["reason"] == "disconnected"
    started = await g.begin()
    await g.on_message(Conn(), {"type": "voice_calibration", "action": "cancel", "id": started["id"]})
    assert not g.calibrating and hub.last("cancelled")["id"] == started["id"]


def make_app(tmp_path, stt=None, **kw):
    web = tmp_path / "web"
    web.mkdir(exist_ok=True)
    (web / "index.html").write_text("<!doctype html><title>holo</title>", encoding="utf-8")
    return create_app(make_config(), warmup=False, web_dir=web, llm=FakeLLM(), stt=stt or FakeSTT(), tts=FakeTTS(),
                      memory=FakeMemory(), phone_dir=tmp_path / "phone", **kw)


def read_until(ws, kind, state=None):
    while True:
        message = ws.receive()
        if message.get("text") is None:
            continue
        data = json.loads(message["text"])
        if data["type"] == kind and (state is None or data.get("state") == state):
            return data


def test_the_test_suite_never_touches_the_real_voice_folder_nor_the_model(tmp_path):
    rt = make_app(tmp_path).state.runtime
    assert rt.voice.store.folder is None and rt.voice._load_model is None
    assert rt.session.voice_gate is None
    assert rt.hello()["voice"]["model"] == "none"


def test_the_flow_over_the_device_socket(tmp_path):
    stt = FakeSTT(*vp.PHRASES)
    model = FakeSpeakerModel()
    app = make_app(tmp_path, stt=stt, voice_dir=tmp_path / "voice", speaker=lambda: model)
    with TestClient(app) as client, client.websocket_connect("/ws?role=device") as device:
        hello = read_until(device, "hello")
        assert hello["voice"]["devices"] == {"pc": None, "phone": None}
        device.send_json({"type": "voice_calibration", "action": "start"})
        started = read_until(device, "voice_calibration", "started")
        assert started["device"] == "pc" and len(started["phrases"]) == 5
        assert started["intro"].startswith("Quédate donde sueles estar")
        device.send_json({"type": "voice_calibration", "action": "noise", "id": started["id"], "noise_rms": 0.0004})
        device.send_json({"type": "utterance", "id": "u1", "sample_rate": RATE, "samples": 16000, "reason": "vad"})
        device.send_bytes(voice(200, 1.0).tobytes())
        for index in range(5):
            device.send_json({"type": "voice_sample", "id": started["id"], "index": index, "sample_rate": RATE})
            device.send_bytes(voice(200, seed=index).tobytes())
            result = read_until(device, "voice_sample_result")
            assert result["ok"] is True and result["index"] == index, result
        done = read_until(device, "voice_calibration", "done")
        assert done["voiceprint"] is True and done["levels"]["threshold"] > 0
        voice_event = read_until(device, "voice")
        assert voice_event["voice"]["only_my_voice"] is True and voice_event["voice"]["devices"]["pc"]["voiceprint"]
        assert len(stt.calls) == 5
        assert client.get("/api/voice").json()["active"] is True
        assert app.state.runtime.session.voice_gate is app.state.runtime.voice
        client.patch("/api/config", json={"audio": {"vad_threshold": 0.02}})
        assert read_until(device, "voice")["voice"]["devices"]["pc"]["in_use"] is False
        assert client.delete("/api/voice").json()["devices"] == {"pc": None, "phone": None}
    assert not (tmp_path / "voice" / vp.STORE_FILE).exists()


def test_with_a_phone_connected_the_phone_calibrates_over_its_socket(tmp_path):
    stt = FakeSTT(*vp.PHRASES)
    model = FakeSpeakerModel()
    app = make_app(tmp_path, stt=stt, voice_dir=tmp_path / "voice", speaker=lambda: model)
    app.state.runtime.phone.key = lambda: "s3cret"
    with TestClient(app) as local:
        remote = TestClient(app, base_url="https://testserver", client=PHONE)
        remote.portal = local.portal
        with local.websocket_connect("/ws?role=device") as pc, \
                remote.websocket_connect("/ws?role=device&k=s3cret") as handset:
            read_until(handset, "hello")
            assert local.post("/api/voice/calibrate", json={"on": True}).json()["calibrating"]["device"] == "phone"
            assert remote.post("/api/voice/calibrate", json={"on": True}).status_code in (401, 403, 404)
            started = read_until(handset, "voice_calibration", "started")
            assert read_until(pc, "voice_calibration", "started")["device"] == "phone"
            pc.send_json({"type": "voice_sample", "id": started["id"], "index": 0, "sample_rate": RATE})
            pc.send_bytes(voice(200).tobytes())
            assert read_until(pc, "voice_sample_result")["reason"] == "stale"
            for index in range(5):
                handset.send_json({"type": "voice_sample", "id": started["id"], "index": index, "sample_rate": RATE})
                handset.send_bytes(voice(240, level=0.012, seed=index).tobytes())
                assert read_until(handset, "voice_sample_result")["ok"] is True
            done = read_until(handset, "voice_calibration", "done")
            assert done["device"] == "phone"
            view = read_until(handset, "voice")["voice"]
            assert view["devices"]["pc"] is None and view["devices"]["phone"]["in_use"]
            handset.send_json({"type": "voice_calibration", "action": "start"})
            again = read_until(handset, "voice_calibration", "started")
            handset.send_json({"type": "voice_calibration", "action": "cancel", "id": again["id"]})
            assert read_until(handset, "voice_calibration", "cancelled")["id"] == again["id"]


async def test_each_kind_of_device_keeps_its_own_thresholds(tmp_path):
    g, hub, session, model = gate(tmp_path)
    await calibrate(g, hub, Conn(), [200], level=0.06)
    hub.phone = True
    await calibrate(g, hub, Conn(remote=True), [200], level=0.01)
    view = g.view()
    pc, phone = view["devices"]["pc"], view["devices"]["phone"]
    assert pc["in_use"] and phone["in_use"]
    assert pc["threshold"] > phone["threshold"] * 3
    assert pc["near_threshold"] > pc["threshold"] and phone["near_threshold"] > phone["threshold"]
    assert g.effective_threshold("pc") == pc["threshold"] and g.effective_threshold("phone") == phone["threshold"]
    await g.clear("phone")
    assert g.view()["devices"]["phone"] is None and g.view()["devices"]["pc"]["voiceprint"]


def test_the_shipped_defaults_and_the_page_markup():
    cfg = default_config()
    assert cfg.get("audio.only_my_voice") is False and cfg.get("audio.calibration_phrases") == 5
    assert cfg.get("audio.voice_similarity") == vp.SIMILARITY and cfg.get("audio.voice_min_speech_s") == vp.MIN_SPEECH_S
    assert cfg.get("audio.voice_dir") == ".voice" and cfg.get("audio.auto_gain") == "auto"
    assert ".voice/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="voice-cal"' in page and "<kbd>V</kbd>" in page and "/css/voice-calibration.css" in page
    panel = (ROOT / "web" / "panel.html").read_text(encoding="utf-8")
    assert 'data-path="audio.only_my_voice"' in panel and 'id="btn-voice-calibrate"' in panel
    setup = (ROOT / "scripts" / "setup_speech.py").read_text(encoding="utf-8")
    assert "install_speaker()" in setup and "voiceprint.MODEL_SHA256" in setup and "voiceprint.MODEL_URL" in setup
    assert len(vp.MODEL_SHA256) == 64 and vp.MODEL_URL.endswith("/speaker-recongition-models/" + vp.MODEL_FILE)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_device_half_in_node():
    test = ROOT / "server" / "tests" / "js" / "voice-calibration.test.mjs"
    run = subprocess.run(["node", "--test", str(test)], capture_output=True, text=True, encoding="utf-8",
                         timeout=120, cwd=ROOT)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]


@pytest.mark.slow
async def test_the_real_model_enrolls_one_tts_voice_and_tells_it_from_another(tmp_path):
    if not vp.model_path().is_file():
        pytest.skip("the speaker model is not installed (scripts/setup_speech.py)")
    from jotahcron.speech import catalog
    from jotahcron.speech.audio import decode_wav, resample
    from jotahcron.speech.sherpa_tts import SherpaTTS, model_loader
    owner, stranger = "es_MX-claude-high", "es_ES-sharvard-medium-f"
    if not all(catalog.find_voice(v) and catalog.find_voice(v).installed() for v in (owner, stranger)):
        pytest.skip("the Piper voices are not installed")
    tts = SherpaTTS(model_loader(2, 1.0), catalog.find_voice(owner))

    def say(text, voice_id):
        pcm, rate = decode_wav(tts.synthesize(text, voice_id).data)
        x = resample(pcm.astype(np.float32) / 32768.0, rate, RATE) * 0.5
        return vp.to_pcm16(np.concatenate([np.zeros(4800, np.float32), x, np.zeros(3840, np.float32)]))

    cfg = default_config()
    hub, session = Hub(), Session()
    g = vp.VoiceGate(cfg, hub, session, folder=tmp_path, load_model=vp.load_speaker_model)
    started = await g.begin()
    for index, phrase in enumerate(started["phrases"]):
        await g.on_sample(Conn(), {"id": started["id"], "index": index, "sample_rate": RATE}, say(phrase, owner).tobytes())
        assert hub.sent[-1][1]["ok"], hub.sent[-1][1]
    assert hub.last("done")["voiceprint"] is True and session.voice_gate is g
    for text in ("¿Qué hora es en Tokio ahora mismo?", "Mañana tengo que llevar el coche al taller temprano."):
        assert await g.allows(say(text, owner), RATE) is True, g.last
        assert await g.allows(say(text, stranger), RATE) is False, g.last
    await g.aclose()


def test_the_bar_rises_with_the_amount_of_speech():
    g, *_ = gate()
    assert [round(g.similarity(s), 3) for s in (0.5, 1, 2, 4, 8)] == [0.35, 0.35, 0.4, 0.45, 0.45]
    g2, *_ = gate(overrides={"audio": {"voice_similarity": 0.5}})
    assert round(g2.similarity(2), 3) == 0.55
