import io
import subprocess
import sys
import threading
import types
import wave

import numpy as np
import pytest

from jotahcron.config import ROOT, load_config
from jotahcron.speech import build_stt, build_tts, catalog
from jotahcron.speech.audio import decode_wav, encode_wav, has_speech, resample
from jotahcron.speech.filters import clean_transcript
from jotahcron.speech.sherpa_stt import SherpaSTT
from jotahcron.speech.edge import EdgeTTS
from jotahcron.speech.sherpa_tts import Model, SherpaTTS


@pytest.fixture
def no_models(tmp_path, monkeypatch):
    monkeypatch.setenv("JOTAHCRON_MODELS_DIR", str(tmp_path / "models"))


def make_config(tmp_path, **sections):
    cfg = load_config(tmp_path / "missing.json", persist=False)
    cfg.patch(sections)
    return cfg


def tone(seconds: float, rate: int = 16000, amplitude: float = 0.3, freq: float = 220.0) -> np.ndarray:
    t = np.arange(int(seconds * rate)) / rate
    return (amplitude * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def as_pcm16(samples: np.ndarray) -> np.ndarray:
    return (samples * 32767).astype(np.int16)


def test_factories_return_none_when_models_are_missing(no_models, tmp_path, caplog):
    cfg = make_config(tmp_path)
    assert build_stt(cfg) is None
    assert build_tts(cfg) is None
    assert "setup_speech.py" in caplog.text


def test_explicit_but_missing_model_does_not_raise(no_models, tmp_path):
    cfg = make_config(tmp_path, stt={"model": "parakeet-v3"}, tts={"voice": "no-such-voice"})
    assert build_stt(cfg) is None
    assert build_tts(cfg) is None


def test_missing_engine_package_gives_none(no_models, tmp_path, monkeypatch, caplog):
    for item in (catalog.STT_MODELS[0], catalog.VOICES[0]):
        for name in item.files.values():
            (item.archive.path / name).parent.mkdir(parents=True, exist_ok=True)
            (item.archive.path / name).touch()
    monkeypatch.setitem(sys.modules, "sherpa_onnx", None)
    cfg = make_config(tmp_path)
    assert build_stt(cfg) is None
    assert build_tts(cfg) is None
    assert "requirements-speech.txt" in caplog.text


@pytest.mark.parametrize("provider", ["none", "off", "who-knows"])
def test_disabled_or_unknown_provider_gives_none(tmp_path, provider):
    cfg = make_config(tmp_path, stt={"provider": provider}, tts={"provider": provider})
    assert build_stt(cfg) is None
    assert build_tts(cfg) is None


def test_importing_the_package_does_not_load_engines():
    code = "import sys, jotahcron.speech; print(sorted({'sherpa_onnx', 'edge_tts'} & set(sys.modules)))"
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT / "server", capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


def test_catalog_defaults_are_one_female_and_one_male_spanish_voice():
    ids = [v.id for v in catalog.VOICES]
    assert len(ids) == len(set(ids))
    assert set(catalog.DEFAULT_VOICES) <= set(ids)
    assert catalog.VOICES[0].id == catalog.DEFAULT_VOICES[0]
    assert [catalog.find_voice(v).gender for v in catalog.DEFAULT_VOICES] == ["f", "m"]
    for gender, default in zip(catalog.GENDERS, catalog.DEFAULT_VOICES):
        assert next(v for v in catalog.VOICES if v.gender == gender).id == default
    for voice in catalog.VOICES:
        assert voice.language[:2] in catalog.LANGUAGE_VOICES and voice.gender in catalog.GENDERS
        assert voice.archive.size > 0 and len(voice.archive.sha256) == 64
    speakers = {v.id: v.speaker for v in catalog.VOICES}
    assert (speakers["es_ES-sharvard-medium-m"], speakers["es_ES-sharvard-medium-f"]) == (0, 1)
    for version in (2, 3):
        assert [speakers[f"supertonic-{version}-es-m{n}"] for n in range(1, 6)] == [5, 6, 7, 8, 9]
        assert [speakers[f"supertonic-{version}-es-f{n}"] for n in range(1, 6)] == [0, 1, 2, 3, 4]


def test_auto_gender_parsing():
    wanted = ("auto:f", "AUTO:M", " auto:m ", "auto", "auto:x", None, "es_MX-claude-high")
    assert [catalog.gender_of(x) for x in wanted] == ["f", "m", "m", None, None, None, None]


@pytest.mark.parametrize("raw", [
    "Gracias por ver el video.",
    "¡Gracias por ver el vídeo!",
    "Subtítulos realizados por la comunidad de Amara.org",
    "Subtítulos por la comunidad de Amara.org.",
    "¡Suscríbete al canal!",
    "[Música]",
    "(risas) ♪ ♪",
    "Mmm.",
    "Eh... Ah.",
    "",
    "   ",
])
def test_hallucinations_become_empty(raw):
    assert clean_transcript(raw) == ""


@pytest.mark.parametrize("raw, expected", [
    ("Hola. Gracias por ver el video.", "Hola."),
    ("[Música] ¿Cómo estás?", "¿Cómo estás?"),
    ("Gracias.", "Gracias."),
    ("Me gusta la música.", "Me gusta la música."),
    ("Eh, ¿me recuerdas mañana?", "Eh, ¿me recuerdas mañana?"),
    ("Silencio, por favor.", "Silencio, por favor."),
])
def test_real_speech_is_kept(raw, expected):
    assert clean_transcript(raw) == expected


def test_wav_encoding_is_pcm16_mono_and_clips():
    data = encode_wav(np.array([0.0, 0.5, -0.5, 2.0, -2.0], dtype=np.float32), 22050)
    with wave.open(io.BytesIO(data)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (1, 2, 22050, 5)
    pcm, rate = decode_wav(data)
    assert rate == 22050
    assert pcm.tolist() == [0, 16383, -16383, 32767, -32767]


def test_resample_keeps_duration_and_pitch():
    out = resample(tone(1.0, 48000, freq=440.0), 48000, 16000)
    assert len(out) == 16000
    assert np.argmax(np.abs(np.fft.rfft(out))) == 440


def test_speech_guard():
    assert not has_speech(tone(0.15), 16000)
    assert not has_speech(tone(2.0, amplitude=0.002), 16000)
    assert not has_speech(np.zeros(32000, np.float32), 16000)
    assert has_speech(tone(0.5), 16000)


class FakeRecognizer:

    def __init__(self, text: str, tokens=(), timestamps=()):
        self.text, self.tokens, self.timestamps, self.calls = text, list(tokens), list(timestamps), 0

    def create_stream(self):
        recognizer = self

        class Stream:
            def accept_waveform(self, rate, samples):
                assert rate == 16000 and samples.dtype == np.float32
                recognizer.got = len(samples)

            @property
            def result(self):
                return type("Result", (), {"text": recognizer.text, "lang": "", "tokens": recognizer.tokens,
                                           "timestamps": recognizer.timestamps})()

        return Stream()

    def decode_stream(self, stream):
        self.calls += 1


def test_short_or_quiet_input_skips_the_model():
    recognizer = FakeRecognizer("no debería verse")
    stt = SherpaSTT(recognizer, "fake")
    for samples in (tone(0.1), tone(3.0, amplitude=0.001), np.zeros(48000, np.float32)):
        result = stt.transcribe(as_pcm16(samples), 16000)
        assert result.text == ""
    assert recognizer.calls == 0


def test_transcribe_resamples_and_filters():
    recognizer = FakeRecognizer("Hola. Gracias por ver el video.")
    stt = SherpaSTT(recognizer, "fake")
    result = stt.transcribe(as_pcm16(tone(2.0, 48000)), 48000)
    assert result.text == "Hola."
    assert recognizer.calls == 1 and recognizer.got == 32000
    assert result.audio_s == pytest.approx(2.0)
    assert result.language is None


def test_short_utterance_is_decoded_after_the_lead_in_and_its_tokens_dropped():
    lead_in = tone(1.0)
    recognizer = FakeRecognizer("Bueno. Sí.", tokens=[" Bueno", ".", ".", " Sí", "."],
                                timestamps=[0.2, 0.9, 1.5, 1.9, 2.1])
    stt = SherpaSTT(recognizer, "fake", lead_in)
    assert stt.transcribe(as_pcm16(tone(0.6)), 16000).text == "Sí."
    assert recognizer.got == 16000 + 12800 + 9600


@pytest.mark.parametrize("seconds, language", [(2.0, None), (0.6, "en")])
def test_long_or_non_spanish_utterances_skip_the_lead_in(seconds, language):
    recognizer = FakeRecognizer("Hola.", tokens=[" Hola", "."], timestamps=[0.1, 0.4])
    stt = SherpaSTT(recognizer, "fake", tone(1.0))
    assert stt.transcribe(as_pcm16(tone(seconds)), 16000, language=language).text == "Hola."
    assert recognizer.got == int(seconds * 16000)


def fixed_model(seconds: float = 0.5, rate: int = 22050) -> Model:
    return Model(lambda text, voice, speed: tone(seconds, rate), rate)


def test_tts_returns_a_complete_wav(no_models):
    voice = catalog.VOICES[0]
    tts = SherpaTTS(lambda v: fixed_model(), voice)
    audio = tts.synthesize("Hola, ¿qué tal?")
    assert audio.mime == "audio/wav" and audio.sample_rate == 22050
    assert audio.duration_s == pytest.approx(0.5)
    pcm, rate = decode_wav(audio.data)
    assert rate == 22050 and len(pcm) == 11025
    assert tts.name == f"piper:{voice.id}"


def test_tts_with_nothing_to_say_still_returns_a_playable_file():
    tts = SherpaTTS(lambda v: Model(lambda text, voice, speed: np.zeros(0, np.float32), 22050), catalog.VOICES[0])
    for text in ("", "   ", "..."):
        pcm, rate = decode_wav(tts.synthesize(text).data)
        assert rate == 22050 and len(pcm) > 0


def test_voices_list_installed_and_downloadable(no_models):
    tts = SherpaTTS(lambda v: fixed_model(0.1), catalog.VOICES[1])
    voices = tts.voices()
    assert [v["id"] for v in voices] == [v.id for v in catalog.VOICES]
    assert all(set(v) >= {"id", "label", "language", "gender", "installed"} for v in voices)
    assert {v["gender"] for v in voices} == {"f", "m"}
    assert not any(v["installed"] for v in voices)
    assert [v["id"] for v in voices if v["active"]] == [catalog.VOICES[1].id]
    assert [v["id"] for v in voices if v["loaded"]] == ["es_ES-sharvard-medium-f", "es_ES-sharvard-medium-m"]


def install(*voice_ids: str) -> None:
    for voice_id in voice_ids:
        voice = catalog.find_voice(voice_id)
        for name in voice.files.values():
            (voice.archive.path / name).parent.mkdir(parents=True, exist_ok=True)
            (voice.archive.path / name).touch()


class Loader:

    def __init__(self, broken=()):
        self.loads: list[str] = []
        self.speeds: list[float] = []
        self.broken = set(broken)

    def __call__(self, voice):
        if voice.archive.folder in self.broken:
            raise RuntimeError("modelo dañado")
        self.loads.append(voice.archive.folder)
        rate = 44100 if voice.engine == "supertonic" else 22050

        def generate(text, v, speed):
            self.speeds.append(speed)
            return tone(0.1 * (v.speaker + 1), rate)
        return Model(generate, rate)


CLAUDE, ALD = "es_MX-claude-high", "es_MX-ald-medium"
SHARVARD_F, SHARVARD_M, SUPER_M1 = "es_ES-sharvard-medium-f", "es_ES-sharvard-medium-m", "supertonic-3-es-m1"


def provider(default: str = CLAUDE, **kwargs) -> tuple[SherpaTTS, Loader]:
    loader = Loader(**kwargs)
    return SherpaTTS(loader, catalog.find_voice(default)), loader


def test_auto_voices_follow_the_gender(no_models):
    install(CLAUDE, ALD)
    tts, loader = provider()
    assert loader.loads == ["vits-piper-es_MX-claude-high"]
    for wanted, expected in ((None, CLAUDE), ("", CLAUDE), ("auto", CLAUDE), ("auto:f", CLAUDE), ("auto:m", ALD),
                             ("AUTO:M", ALD), (ALD, ALD), (CLAUDE, CLAUDE)):
        assert tts.resolve(wanted).id == expected, wanted
    assert tts.resolve(SHARVARD_M).id == ALD
    assert tts.resolve(SHARVARD_F).id == CLAUDE
    assert tts.resolve("no-such-voice").id == CLAUDE
    install(SHARVARD_F)
    assert tts.resolve("auto:m").id == SHARVARD_M == catalog.DEFAULT_VOICES[1]
    install("supertonic-2-es-m4")
    assert tts.resolve("auto:m").id == SHARVARD_M
    assert (tts.resolve(SHARVARD_F).id, tts.resolve(ALD).id) == (SHARVARD_F, ALD)
    other = SherpaTTS(Loader(), catalog.find_voice(SHARVARD_F))
    assert other.resolve("auto:f").id == SHARVARD_F


def test_auto_m_without_a_male_voice_uses_the_default(no_models, caplog):
    install(CLAUDE)
    tts, _ = provider()
    for _ in range(3):
        assert tts.resolve("auto:m").id == CLAUDE
        assert decode_wav(tts.synthesize("Hola.", voice="auto:m").data)[1] == 22050
    assert caplog.text.count("no hay ninguna voz de hombre") == 1


def test_models_load_on_first_use_and_speakers_share_one(no_models):
    install(CLAUDE, ALD, SHARVARD_F, SHARVARD_M, SUPER_M1)
    tts, loader = provider()
    first = tts.synthesize("Hola.", voice=ALD)
    assert loader.loads == ["vits-piper-es_MX-claude-high", "vits-piper-es_MX-ald-medium"]
    assert first.duration_s == pytest.approx(0.1)
    f = tts.synthesize("Hola.", voice=SHARVARD_F)
    m = tts.synthesize("Hola.", voice=SHARVARD_M)
    assert (f.duration_s, m.duration_s) == (pytest.approx(0.2), pytest.approx(0.1))
    assert loader.loads.count("vits-piper-es_ES-sharvard-medium") == 1
    high = tts.synthesize("Hola.", voice=SUPER_M1)
    assert (high.sample_rate, decode_wav(high.data)[1], high.duration_s) == (44100, 44100, pytest.approx(0.6))


def test_at_most_three_models_least_recently_used_dropped(no_models):
    install(CLAUDE, ALD, SHARVARD_F, SUPER_M1)
    tts, loader = provider()
    tts.synthesize("a", voice=ALD)
    tts.synthesize("b", voice=SHARVARD_F)
    assert tts.loaded() == ["vits-piper-es_MX-claude-high", "vits-piper-es_MX-ald-medium",
                            "vits-piper-es_ES-sharvard-medium"]
    tts.synthesize("c", voice=CLAUDE)
    tts.synthesize("d", voice=SUPER_M1)
    assert tts.loaded() == ["vits-piper-es_ES-sharvard-medium", "vits-piper-es_MX-claude-high",
                            "sherpa-onnx-supertonic-3-tts-int8-2026-05-11"]
    tts.synthesize("e", voice=ALD)
    assert loader.loads.count("vits-piper-es_MX-ald-medium") == 2 and len(tts.loaded()) == 3


def test_preload_loads_both_characters_and_never_raises(no_models):
    install(CLAUDE, ALD, SHARVARD_F, SUPER_M1)
    tts, loader = provider()
    assert tts.preload(["auto:f", "auto:m"]) == [CLAUDE, SHARVARD_M]
    assert loader.loads == ["vits-piper-es_MX-claude-high", "vits-piper-es_ES-sharvard-medium"]
    assert tts.preload(["auto:m", None, SHARVARD_F]) == [SHARVARD_M, CLAUDE, SHARVARD_F]
    assert len(loader.loads) == 2
    assert len(tts.preload([ALD, SUPER_M1, SHARVARD_F, CLAUDE])) == 3 and len(tts.loaded()) == 3
    broken, _ = provider(broken={"vits-piper-es_ES-sharvard-medium"})
    assert broken.preload(["auto:f", "auto:m", "no-such-voice"]) == [CLAUDE, CLAUDE]


def test_a_broken_voice_model_falls_back_to_the_default(no_models, caplog):
    install(CLAUDE, ALD)
    tts, _ = provider(broken={"vits-piper-es_MX-ald-medium"})
    for _ in range(2):
        audio = tts.synthesize("Hola.", voice="auto:m")
        assert audio.duration_s == pytest.approx(0.1) and audio.sample_rate == 22050
    assert caplog.text.count("No pude cargar la voz") == 1
    with pytest.raises(RuntimeError):
        provider(default=ALD, broken={"vits-piper-es_MX-ald-medium"})


def test_preload_in_the_background_does_not_block_speaking(no_models):
    install(CLAUDE, ALD)
    started, release = threading.Event(), threading.Event()

    class SlowLoader(Loader):
        def __call__(self, voice):
            if voice.id == ALD:
                started.set()
                assert release.wait(5)
            return super().__call__(voice)

    loader = SlowLoader()
    tts = SherpaTTS(loader, catalog.find_voice(CLAUDE))
    worker = threading.Thread(target=tts.preload, args=(["auto:f", "auto:m"],))
    worker.start()
    assert started.wait(5)
    assert tts.synthesize("Hola.", voice="auto:f").duration_s == pytest.approx(0.1)
    release.set()
    worker.join(5)
    assert tts.synthesize("Hola.", voice="auto:m").duration_s == pytest.approx(0.1)
    assert loader.loads.count("vits-piper-es_MX-ald-medium") == 1


@pytest.fixture
def edge(monkeypatch):
    sent = []

    class Communicate:
        def __init__(self, text, voice, rate):
            sent.append((text, voice, rate))

        def stream_sync(self):
            yield {"type": "audio", "data": bytes(600)}

    monkeypatch.setitem(sys.modules, "edge_tts", types.SimpleNamespace(Communicate=Communicate))
    return sent


def test_edge_maps_auto_voices_to_its_own(edge):
    tts = EdgeTTS("es-MX-DaliaNeural", 1.0)
    for wanted, expected in ((None, "es-MX-DaliaNeural"), ("auto:f", "es-MX-DaliaNeural"),
                             ("auto:m", "es-MX-JorgeNeural"), ("es-ES-AlvaroNeural", "es-ES-AlvaroNeural"),
                             ("es_MX-ald-medium", "es-MX-JorgeNeural"), ("es_MX-claude-high", "es-MX-DaliaNeural"),
                             ("no-such-voice", "es-MX-DaliaNeural")):
        assert tts.resolve(wanted) == expected, wanted
    assert EdgeTTS("es-AR-TomasNeural", 1.0).resolve("auto:m") == "es-AR-TomasNeural"
    assert EdgeTTS("es-AR-TomasNeural", 1.0).resolve("auto:f") == "es-MX-DaliaNeural"
    audio = tts.synthesize("Hola.", voice="auto:m")
    assert edge[-1] == ("Hola.", "es-MX-JorgeNeural", "+0%") and audio.mime == "audio/mpeg"
    assert tts.preload(["auto:f", "auto:m"]) == ["es-MX-DaliaNeural", "es-MX-JorgeNeural"]
    voices = tts.voices()
    assert {v["gender"] for v in voices} == {"f", "m"} and all(v["online"] for v in voices)
    assert [v["id"] for v in voices if v["active"]] == ["es-MX-DaliaNeural"]
