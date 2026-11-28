import re
import time
import unicodedata

import numpy as np
import pytest

from jotahcron.config import load_config
from jotahcron.speech import build_stt, build_tts, catalog
from jotahcron.speech.audio import decode_wav, pcm16_to_float, resample

pytestmark = pytest.mark.slow

SENTENCES = [
    "Hola, me llamo Alma y hoy es un buen día para conversar.",
    "Tengo 23 años y vivo en el número 45 de la calle Bolívar.",
    "¿Quieres que te recuerde la cita con el médico mañana por la tarde?",
    "El pingüino comió camarón y piña en la orilla del océano.",
    "Mario y Gabriela viajaron a Guadalajara para visitar a su abuela Rocío.",
    "Son las tres y media, y la reunión empieza a las 5 de la tarde.",
    "Cuando era niña, pasaba las vacaciones en el pueblo de mis abuelos, donde aprendí a cocinar, "
    "a montar en bicicleta y a mirar las estrellas sin prisa durante toda la noche.",
]

VOICE_IDS = list({v.archive: v.id for v in reversed(catalog.installed_voices())}.values())[::-1]


def config(tmp_path, **sections):
    cfg = load_config(tmp_path / "missing.json", persist=False)
    cfg.patch(sections)
    return cfg


@pytest.fixture(scope="module")
def stt(tmp_path_factory):
    provider = build_stt(config(tmp_path_factory.mktemp("stt")))
    if provider is None:
        pytest.skip("Parakeet no está instalado: ejecuta scripts/setup_speech.py")
    return provider


@pytest.fixture(scope="module")
def tts(tmp_path_factory):
    provider = build_tts(config(tmp_path_factory.mktemp("tts")))
    if provider is None:
        pytest.skip("No hay voces instaladas: ejecuta scripts/setup_speech.py")
    return provider


_UNITS = ("cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciseis "
          "diecisiete dieciocho diecinueve veinte veintiuno veintidos veintitres veinticuatro veinticinco "
          "veintiseis veintisiete veintiocho veintinueve").split()
_TENS = {3: "treinta", 4: "cuarenta", 5: "cincuenta", 6: "sesenta", 7: "setenta", 8: "ochenta", 9: "noventa"}
_HUNDREDS = ["", "ciento", "doscientos", "trescientos", "cuatrocientos", "quinientos", "seiscientos",
             "setecientos", "ochocientos", "novecientos"]


def spell(n: int) -> str:
    if n < 30:
        return _UNITS[n]
    if n < 100:
        tens, unit = divmod(n, 10)
        return _TENS[tens] + (f" y {_UNITS[unit]}" if unit else "")
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        return "cien" if n == 100 else _HUNDREDS[hundreds] + (f" {spell(rest)}" if rest else "")
    thousands, rest = divmod(n, 1000)
    return ("mil" if thousands == 1 else f"{spell(thousands)} mil") + (f" {spell(rest)}" if rest else "")


def words(text: str) -> list[str]:
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    text = re.sub(r"\d+", lambda m: f" {spell(int(m.group()))} ", text)
    return re.sub(r"[^a-z0-9ñ]+", " ", text).split()


def edit_distance(ref: list[str], hyp: list[str]) -> int:
    row = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        diagonal, row[0] = row[0], i
        for j, h in enumerate(hyp, 1):
            diagonal, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, diagonal + (r != h))
    return row[-1]


def round_trip_wer(stt, tts) -> tuple[float, list[str]]:
    errors = total = 0
    heard = []
    for sentence in SENTENCES:
        audio = tts.synthesize(sentence)
        assert audio.mime == "audio/wav"
        assert audio.duration_s > 0.5
        pcm, rate = decode_wav(audio.data)
        assert rate == audio.sample_rate
        text = stt.transcribe(pcm, rate).text
        heard.append(text)
        errors += edit_distance(words(sentence), words(text))
        total += len(words(sentence))
    return errors / total, heard


PITCH_RATE = 16000


def median_pitch(pcm: np.ndarray, rate: int) -> float:
    x = resample(pcm16_to_float(pcm), rate, PITCH_RATE)
    frame, hop = 640, 160
    lo, hi = PITCH_RATE // 400, PITCH_RATE // 60
    if len(x) < frame:
        return 0.0
    frames = np.lib.stride_tricks.sliding_window_view(x, frame)[::hop]
    rms = np.sqrt((frames ** 2).mean(axis=1))
    f0 = []
    for f in frames[rms > 0.25 * np.percentile(rms, 95)]:
        f = (f - f.mean()) * np.hanning(frame)
        ac = np.fft.irfft(np.abs(np.fft.rfft(f, 2 * frame)) ** 2)[:frame]
        if ac[0] <= 0:
            continue
        ac = ac / ac[0]
        best = ac[lo:hi].max()
        if best < 0.45:
            continue
        peaks = [lag for lag in range(lo + 1, hi - 1) if ac[lag] >= 0.9 * best and ac[lag - 1] <= ac[lag] >= ac[lag + 1]]
        f0.append(PITCH_RATE / peaks[0] if peaks else PITCH_RATE / (lo + int(np.argmax(ac[lo:hi]))))
    return float(np.median(f0)) if f0 else 0.0


def test_pitch_of_synthetic_tones():
    t = np.arange(PITCH_RATE) / PITCH_RATE
    for freq in (110.0, 210.0):
        voiced = sum(np.sin(2 * np.pi * freq * k * t) / k for k in range(1, 6))
        pcm = (0.3 * voiced / np.abs(voiced).max() * 32767).astype(np.int16)
        assert median_pitch(pcm, PITCH_RATE) == pytest.approx(freq, rel=0.05)


def test_word_normaliser():
    assert words("Tengo 23 años, ¿y tú?") == "tengo veintitres anos y tu".split()
    assert spell(45) == "cuarenta y cinco"
    assert spell(1999) == "mil novecientos noventa y nueve"
    assert edit_distance("a b c".split(), "a x c d".split()) == 2


def test_default_voice_round_trip(stt, tts):
    wer, heard = round_trip_wer(stt, tts)
    assert wer <= 0.08, heard


def test_short_replies_stay_in_spanish(stt, tmp_path):
    replies = ["Sí.", "No.", "¿Qué?", "Hola.", "Sí, claro.", "Gracias.", "Vale.", "Claro.", "Perfecto.",
               "Buenas noches.", "Olvida eso.", "Me llamo Ana."]
    voices = [v for v in catalog.DEFAULT_VOICES if catalog.find_voice(v).installed()]
    if not voices:
        pytest.skip("No hay voces instaladas: ejecuta scripts/setup_speech.py")
    heard, right = [], 0
    for voice in voices:
        tts = build_tts(config(tmp_path, tts={"voice": voice}))
        for reply in replies:
            pcm, rate = decode_wav(tts.synthesize(reply).data)
            pad = np.zeros(int(0.3 * rate), dtype=np.int16)
            heard.append(stt.transcribe(np.concatenate([pad, pcm, pad]), rate).text)
            right += words(heard[-1]) == words(reply)
    assert right >= 0.7 * len(heard), heard


@pytest.mark.parametrize("voice_id", VOICE_IDS)
def test_every_installed_voice_is_intelligible(stt, tmp_path, voice_id):
    tts = build_tts(config(tmp_path, tts={"voice": voice_id}))
    assert tts is not None and tts.name.endswith(voice_id)
    wer, heard = round_trip_wer(stt, tts)
    assert wer <= 0.12, heard


def test_speed_setting_changes_duration(tmp_path, tts):
    fast = build_tts(config(tmp_path, tts={"speed": 1.5}))
    sentence = SENTENCES[0]
    assert fast.synthesize(sentence).duration_s < 0.8 * tts.synthesize(sentence).duration_s


def test_short_sentence_is_fast(tts):
    timings = sorted(tts.synthesize("¿Cómo estás hoy?").elapsed_s for _ in range(3))
    assert timings[1] < 1.0


def test_silence_and_noise_give_empty_text(stt):
    rng = np.random.default_rng(3)
    inputs = {
        "silence": np.zeros(3 * 16000),
        "hiss": rng.normal(0, 0.002, 3 * 16000),
        "white noise": rng.normal(0, 0.1, 3 * 16000),
        "loud white noise": rng.normal(0, 0.3, 2 * 16000),
    }
    for name, samples in inputs.items():
        pcm = (np.clip(samples, -1, 1) * 32767).astype(np.int16)
        assert stt.transcribe(pcm, 16000).text == "", name


def test_five_seconds_transcribe_quickly(stt, tts):
    pcm, rate = decode_wav(tts.synthesize(SENTENCES[4]).data)
    started = time.monotonic()
    result = stt.transcribe(pcm, rate)
    assert result.audio_s == pytest.approx(len(pcm) / rate)
    assert time.monotonic() - started < 3.0


def test_falls_back_to_an_installed_voice(tmp_path):
    tts = build_tts(config(tmp_path, tts={"voice": "no-such-voice"}))
    if tts is None:
        pytest.skip("No hay voces instaladas")
    assert tts.voice.id == catalog.installed_voices()[0].id


def test_samples_for_the_fake_microphone(stt):
    folder = catalog.models_dir() / "samples"
    if not (folder / "pregunta_16k.wav").exists():
        pytest.skip("Faltan las muestras: ejecuta scripts/setup_speech.py --samples")
    for name, expected_rate in (("pregunta_16k.wav", 16000), ("pregunta_48k.wav", 48000)):
        pcm, rate = decode_wav((folder / name).read_bytes())
        assert rate == expected_rate
        assert np.abs(pcm[: int(1.4 * rate)]).max() < 300 and np.abs(pcm[-int(1.4 * rate):]).max() < 300
        heard = stt.transcribe(pcm, rate).text
        assert words(heard) == words("Hola. ¿Cómo estás hoy? Me gusta mucho el café sin azúcar."), heard


@pytest.fixture(scope="module")
def male(tmp_path_factory):
    voice = catalog.auto_voice("m")
    if voice is None or voice.id != catalog.DEFAULT_VOICES[1]:
        pytest.skip("La voz de hombre por defecto no está instalada: ejecuta scripts/setup_speech.py")
    provider = build_tts(config(tmp_path_factory.mktemp("male")))
    if provider is None:
        pytest.skip("No hay voces instaladas")
    return provider


def test_auto_m_is_the_default_male_voice_and_sounds_male(male):
    assert male.resolve("auto:m").id == catalog.DEFAULT_VOICES[1]
    pitches = []
    for sentence in SENTENCES[:4]:
        pcm, rate = decode_wav(male.synthesize(sentence, voice="auto:m").data)
        pitches.append(median_pitch(pcm, rate))
    assert float(np.median(pitches)) < 160, pitches
    pcm, rate = decode_wav(male.synthesize(SENTENCES[0], voice="auto:f").data)
    assert median_pitch(pcm, rate) > 165


def test_male_voice_round_trip(stt, male):
    class Male:
        def synthesize(self, text):
            return male.synthesize(text, voice="auto:m")

    wer, heard = round_trip_wer(stt, Male())
    assert wer <= 0.08, heard


def test_male_voice_is_fast_and_both_characters_stay_loaded(male):
    male.preload(["auto:f", "auto:m"])
    loaded = male.loaded()
    timings = sorted(male.synthesize("¿Cómo estás hoy?", voice="auto:m").elapsed_s for _ in range(3))
    assert timings[1] < 1.0
    male.synthesize("Hola.", voice="auto:f")
    both = {male.resolve("auto:f").archive.folder, male.resolve("auto:m").archive.folder}
    assert set(loaded) == set(male.loaded()) == both
