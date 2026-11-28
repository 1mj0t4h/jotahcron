import logging
import time

import numpy as np
import pytest

from fakes import default_config, make_config
from jotahcron import personas as P
from jotahcron.interfaces import TTSAudio
from jotahcron.speech import pitch
from jotahcron.speech.audio import decode_wav, encode_wav, float_to_pcm16
from test_speech_pipeline import SENTENCES, edit_distance, median_pitch, words

RATE = 22050


def speech_like(seconds: float = 5.0, rate: int = RATE, f0: float = 120.0, seed: int = 1) -> np.ndarray:
    t = np.arange(int(seconds * rate)) / rate
    glide = f0 * (1 + 0.2 * np.sin(2 * np.pi * 0.7 * t))
    phase = 2 * np.pi * np.cumsum(glide) / rate
    voiced = sum(np.sin(k * phase) / k for k in range(1, 12))
    syllables = (0.5 - 0.5 * np.cos(2 * np.pi * 3.5 * t)) ** 1.2 * (np.sin(2 * np.pi * 0.31 * t) > -0.8)
    noise = np.random.default_rng(seed).normal(0, 0.05, len(t)) * (np.sin(2 * np.pi * 0.9 * t) > 0.8)
    return (0.25 * voiced / np.abs(voiced).max() * syllables + noise).astype(np.float32)


def pcm(samples: np.ndarray) -> np.ndarray:
    return float_to_pcm16(samples)


def active_span(samples: np.ndarray, rate: int) -> tuple[float, float]:
    frame = rate // 100
    n = len(samples) // frame
    rms = np.sqrt((samples[: n * frame].reshape(n, frame) ** 2).mean(axis=1))
    loud = np.flatnonzero(rms > 0.03 * rms.max())
    return loud[0] / 100, (loud[-1] + 1) / 100


@pytest.mark.parametrize("semitones", [-6, -4, -3, -2, 3, 6])
def test_pitch_moves_by_the_semitones_and_the_duration_stays(semitones):
    x = speech_like()
    y = pitch.shift_pitch(x, RATE, semitones)
    assert len(y) == len(x) and y.dtype == np.float32
    start, end = active_span(x, RATE)
    shifted_start, shifted_end = active_span(y, RATE)
    assert abs((shifted_end - shifted_start) - (end - start)) <= 0.03 * (end - start)
    ratio = median_pitch(pcm(y), RATE) / median_pitch(pcm(x), RATE)
    assert ratio == pytest.approx(2 ** (semitones / 12), rel=0.10)


def test_a_female_voice_too():
    x = speech_like(f0=210.0, seed=2)
    ratio = median_pitch(pcm(pitch.shift_pitch(x, RATE, 3)), RATE) / median_pitch(pcm(x), RATE)
    assert ratio == pytest.approx(2 ** 0.25, rel=0.10)


def test_five_seconds_shift_in_under_80_ms():
    x = speech_like()
    for semitones in (-3, 6):
        timings = []
        for k in range(3):
            started = time.perf_counter()
            pitch.shift_pitch(x[: len(x) - 37 * k], RATE, semitones)
            timings.append(time.perf_counter() - started)
        assert min(timings) < 0.080, (semitones, timings)


def test_mateyo_tiny_silent_and_out_of_range_inputs():
    x = speech_like(1.0)
    assert np.array_equal(pitch.shift_pitch(x, RATE, 0), x)
    assert len(pitch.shift_pitch(x[:100], RATE, -3)) == 100
    assert not pitch.shift_pitch(np.zeros(RATE, np.float32), RATE, -3).any()
    assert pitch.clamp(-12) == -6 and pitch.clamp(9) == 6
    assert np.array_equal(pitch.shift_pitch(x, RATE, -12), pitch.shift_pitch(x, RATE, -6))


def test_shift_audio_shifts_wav_only_and_logs_mp3_once(caplog):
    x = speech_like(2.0)
    wav = TTSAudio(data=encode_wav(x, RATE), mime="audio/wav", sample_rate=RATE, duration_s=2.0, elapsed_s=0.1)
    shifted = pitch.shift_audio(wav, -3)
    data, rate = decode_wav(shifted.data)
    assert rate == RATE and len(data) == len(x) and shifted.duration_s == 2.0 and shifted.elapsed_s >= 0.1
    assert median_pitch(data, rate) < 0.9 * median_pitch(pcm(x), RATE)
    assert pitch.shift_audio(wav, 0) is wav
    mp3 = TTSAudio(data=b"ID3fake", mime="audio/mpeg", sample_rate=24000, duration_s=1.0, elapsed_s=0.1)
    pitch._left_alone.discard("audio/mpeg")
    with caplog.at_level(logging.INFO, logger="jotahcron.speech.pitch"):
        assert pitch.shift_audio(mp3, -3) is mp3 and pitch.shift_audio(mp3, 2) is mp3
    assert len([r for r in caplog.records if "audio/mpeg" in r.getMessage()]) == 1
    broken = TTSAudio(data=b"RIFF not really", mime="audio/wav", sample_rate=RATE, duration_s=1.0, elapsed_s=0.0)
    assert pitch.shift_audio(broken, -3) is broken


def test_pitch_is_a_character_field():
    cast = P.Registry(make_config().section("personas"))
    assert {p.id: p.pitch for p in cast} == {"marina": 0.0, "jotah": 0.0, "mateo": -3.0}
    assert P.Persona.from_config({"id": "x", "pitch": 40}).pitch == 6.0
    assert P.Persona.from_config({"id": "x", "pitch": "grave"}).pitch == 0.0
    assert P.Persona.from_config({"id": "x"}).pitch == 0.0


LINES = SENTENCES + [
    "Ve tranquilo. Marina te escucha.",
    "Hola, qué gusto verte de nuevo. ¿Cómo te ha ido hoy?",
    "Respira un momento, no hay prisa. ¿Qué te ronda hoy?",
    "Entiendo. A veces basta con decirlo en voz alta para verlo más claro.",
    "Está bien. Aquí seguiré cuando quieras volver.",
    "Dime cuánto cuesta, cuánto tiempo te lleva y qué ganas con ello.",
]


@pytest.fixture(scope="module")
def speech(tmp_path_factory):
    from jotahcron.config import load_config
    from jotahcron.speech import build_stt, build_tts

    cfg = load_config(tmp_path_factory.mktemp("pitch") / "missing.json", persist=False)
    cfg.patch({"tts": {"threads": 2}, "stt": {"threads": 2}})
    stt, tts = build_stt(cfg), build_tts(cfg)
    if stt is None or tts is None:
        pytest.skip("Faltan los modelos de voz: ejecuta scripts/setup_speech.py")
    return stt, tts


def synthesize_lines(tts, voice: str) -> list[TTSAudio]:
    return [tts.synthesize(line, voice=voice) for line in LINES]


def round_trip(stt, clips: list[TTSAudio], semitones: float) -> tuple[float, float, list[str]]:
    errors = total = 0
    pitches, misheard = [], []
    for line, clip in zip(LINES, clips):
        data, rate = decode_wav(pitch.shift_audio(clip, semitones).data)
        pitches.append(median_pitch(data, rate))
        heard = stt.transcribe(data, rate).text
        wrong = edit_distance(words(line), words(heard))
        errors, total = errors + wrong, total + len(words(line))
        if wrong:
            misheard.append(heard)
    return errors / total, float(np.median(pitches)), misheard


@pytest.mark.slow
def test_mateo_is_lower_than_jotah_and_as_intelligible(speech):
    stt, tts = speech
    cast = P.Registry(make_config().section("personas"))
    jotah, mateo = cast.get("jotah"), cast.get("mateo")
    assert mateo.voice == jotah.voice and jotah.pitch == 0 and -4 <= mateo.pitch <= -2
    clips = synthesize_lines(tts, jotah.voice)
    wer_jotah, hz_jotah, _ = round_trip(stt, clips, jotah.pitch)
    wer_mateo, hz_mateo, misheard = round_trip(stt, clips, mateo.pitch)
    assert 12 * np.log2(hz_jotah / hz_mateo) >= 2.0, (hz_jotah, hz_mateo)
    assert wer_mateo <= wer_jotah + 0.03, (wer_jotah, wer_mateo, misheard)


@pytest.mark.slow
def test_a_higher_female_voice_stays_intelligible(speech):
    stt, tts = speech
    clips = synthesize_lines(tts, "auto:f")
    wer_plain, hz_plain, _ = round_trip(stt, clips, 0)
    wer_high, hz_high, misheard = round_trip(stt, clips, 3)
    assert 12 * np.log2(hz_high / hz_plain) == pytest.approx(3, abs=0.6)
    assert wer_high <= wer_plain + 0.03, (wer_plain, wer_high, misheard)


REQUESTS = ["quiero hablar con {name}", "pásame con {name}", "hola {name}"]


CASTS = {
    "2026-11-22": (make_config, {"marina": "jotah", "jotah": "mateo", "mateo": "marina"}),
    "2026-11-25": (default_config, {"jota": "marina", "marina": "jota", "bruno": "jota", "mateo": "jota"}),
}


@pytest.mark.slow
@pytest.mark.parametrize("release", sorted(CASTS))
@pytest.mark.parametrize("voice", ["auto:f", "auto:m"])
def test_every_spelling_parakeet_writes_for_the_names_switches(speech, voice, release):
    stt, tts = speech
    config, asked_from = CASTS[release]
    cast = P.Registry(config().section("personas"))
    missed = []
    for persona in cast:
        for request in REQUESTS:
            text = request.format(name=persona.name)
            data, rate = decode_wav(tts.synthesize(text, voice=voice).data)
            pad = np.zeros(int(0.3 * rate), dtype=np.int16)
            heard = stt.transcribe(np.concatenate([pad, data, pad]), rate).text
            if P.detect_switch(heard, cast, asked_from[persona.id]) != persona.id:
                missed.append((text, heard))
    assert not missed, missed
