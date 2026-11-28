from __future__ import annotations

import unicodedata
from dataclasses import replace

import numpy as np

from ..interfaces import TTSAudio
from .audio import decode_wav, encode_wav, pcm16_to_float

HUM = "Mmm…"
OKEY = "Okey…"
PIPER_HUM = "Hummmmmmmm…"
HUM_SPEED = 0.7
HUM_TAKES = 3
HUM_RETRIES = 3
HUM_MAX_S = 0.65
VOWELS = set("aeiouyáéíóúàèìòùäëïöüâêîôû")
HUM_LETTERS = set("mhn")

FADE_IN_S = 0.012
HEAD_S = 0.01
FADE_OUT_S = 0.06
TAIL_S = 0.04
LEAD_S = 0.02

HOP_S, WIN_S = 0.01, 0.03
BAND_HZ = (1500.0, 4000.0)
LOW_HZ = (60.0, 500.0)
ACTIVE_DB = -25.0
VOWEL_FLOOR_DB = -22.0
VOWEL_DIP_DB = 6.0
CLEAN_BAND_DB = -20.5
SURE_BAND_DB = -23.0
HUM_MIN_S = 0.2


def letters(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFC", str(text or "").lower()) if ch.isalpha())


def is_hum_word(text: str) -> bool:
    found = letters(text)
    return bool(found) and "m" in found and set(found) <= HUM_LETTERS


def has_vowel(text: str) -> bool:
    return any(ch in VOWELS for ch in letters(text))


def _peaks(track: np.ndarray, floor: float, dip: float) -> list[int]:
    found: list[int] = []
    for i in range(1, len(track) - 1):
        if not (track[i] >= track[i - 1] and track[i] > track[i + 1] and track[i] > floor):
            continue
        if found:
            last = found[-1]
            if min(track[last], track[i]) - float(track[last:i + 1].min()) < dip:
                if track[i] > track[last]:
                    found[-1] = i
                continue
        found.append(i)
    return found


def measure(samples: np.ndarray, sample_rate: int) -> dict:
    x = np.asarray(samples, dtype=np.float32).reshape(-1)
    hop, win = max(1, int(sample_rate * HOP_S)), max(8, int(sample_rate * WIN_S))
    count = max(1, len(x) // hop)
    padded = np.pad(x, (win // 2, win + hop))
    frames = padded[np.arange(count)[:, None] * hop + np.arange(win)[None, :]] * np.hanning(win).astype(np.float32)
    power = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    freq = np.fft.rfftfreq(win, 1.0 / sample_rate)
    total = power[:, freq > LOW_HZ[0]].sum(axis=1) + 1e-12
    low = power[:, (freq > LOW_HZ[0]) & (freq < LOW_HZ[1])].sum(axis=1) + 1e-12
    band = power[:, (freq > BAND_HZ[0]) & (freq < BAND_HZ[1])].sum(axis=1) + 1e-12
    top = float(total.max())
    active = 10 * np.log10(total / top) > ACTIVE_DB
    idx = np.flatnonzero(active)
    first, last = (int(idx[0]), int(idx[-1])) if len(idx) else (0, count - 1)
    smooth = np.ones(3) / 3
    loud_db = 10 * np.log10(np.convolve(total, smooth, "same") / top + 1e-12)
    band_db = 10 * np.log10(np.convolve(band, smooth, "same") / top + 1e-12)
    try:
        from .pitch import _periods
        periods = _periods(x, sample_rate, hop)[:count] if len(x) > win else np.zeros(count)
    except Exception:
        periods = np.zeros(count)
    voiced = (periods > 0) & active[: len(periods)]
    hz = sample_rate / periods[voiced] if voiced.any() else np.zeros(0)
    edge = max(1, int(0.01 * sample_rate))
    peak = float(np.abs(x).max()) if len(x) else 0.0
    span = slice(first, last + 1)
    return {
        "duration_s": round(len(x) / sample_rate, 3),
        "sound_s": round((last - first + 1) * HOP_S, 3) if len(idx) else 0.0,
        "peaks": len(_peaks(loud_db, -15.0, VOWEL_DIP_DB)),
        "vowels": len(_peaks(band_db, VOWEL_FLOOR_DB, VOWEL_DIP_DB)),
        "band_db": round(float(band_db[span].max()), 1),
        "high_low_db": round(float(10 * np.log10(band[span].sum() / low[span].sum())), 1),
        "voiced": round(float(voiced[span].mean()), 2) if len(idx) else 0.0,
        "f0_hz": round(float(np.median(hz))) if len(hz) else 0,
        "f0_range_hz": (round(float(hz.min())), round(float(hz.max()))) if len(hz) else (0, 0),
        "f0_jump_st": round(float(np.abs(np.diff(12 * np.log2(hz))).max()), 1) if len(hz) > 1 else 0.0,
        "edge_in": round(float(np.abs(x[:edge]).max()) / peak, 3) if peak else 0.0,
        "edge_out": round(float(np.abs(x[-edge:]).max()) / peak, 3) if peak else 0.0,
    }


def is_clean_hum(m: dict) -> bool:
    return m["peaks"] <= 1 and m["vowels"] <= 1 and m["band_db"] <= CLEAN_BAND_DB and m["sound_s"] >= HUM_MIN_S


def wav_pcm(audio: TTSAudio) -> tuple[np.ndarray, int] | None:
    if audio.mime != "audio/wav":
        return None
    try:
        return decode_wav(audio.data)
    except Exception:
        return None


def _decoded(audio: TTSAudio) -> tuple[np.ndarray, int] | None:
    found = wav_pcm(audio)
    return (pcm16_to_float(found[0]), found[1]) if found is not None else None


def shape(samples: np.ndarray, sample_rate: int, *, gain: float = 1.0, max_s: float | None = None,
          trim: bool = False) -> np.ndarray:
    x = np.asarray(samples, dtype=np.float32).reshape(-1).copy()
    if trim and len(x):
        hop = max(1, int(sample_rate * HOP_S))
        rms = np.sqrt(np.convolve(x * x, np.ones(hop) / hop, "same"))
        loud = np.flatnonzero(rms > rms.max() * 10 ** (ACTIVE_DB / 20))
        if len(loud):
            start = max(0, int(loud[0]) - int(LEAD_S * sample_rate))
            end = min(len(x), int(loud[-1]) + hop)
            x = x[start:end]
    if max_s is not None and len(x) > int(max_s * sample_rate):
        x = x[: int(max_s * sample_rate)]
    fade_in, fade_out = min(len(x), int(FADE_IN_S * sample_rate)), min(len(x), int(FADE_OUT_S * sample_rate))
    if fade_in:
        x[:fade_in] *= 0.5 - 0.5 * np.cos(np.linspace(0.0, np.pi, fade_in, dtype=np.float32))
    if fade_out:
        x[-fade_out:] *= 0.5 + 0.5 * np.cos(np.linspace(0.0, np.pi, fade_out, dtype=np.float32))
    x *= float(gain)
    return np.concatenate([np.zeros(int(HEAD_S * sample_rate), dtype=np.float32), x,
                           np.zeros(int(TAIL_S * sample_rate), dtype=np.float32)])


def soften(audio: TTSAudio, gain: float, *, max_s: float | None = None, trim: bool = False) -> TTSAudio:
    decoded = _decoded(audio)
    if decoded is None:
        return audio
    samples, rate = decoded
    out = shape(samples, rate, gain=gain, max_s=max_s, trim=trim)
    return replace(audio, data=encode_wav(out, rate), sample_rate=rate, duration_s=len(out) / rate)


def hum_quality(audio: TTSAudio) -> float | None:
    decoded = _decoded(audio)
    if decoded is None:
        return None
    m = measure(*decoded)
    return m["band_db"] if is_clean_hum(m) else None


def best_hum(takes: list[TTSAudio]) -> TTSAudio | None:
    scored = [(q, i) for i, audio in enumerate(takes) if (q := hum_quality(audio)) is not None]
    return takes[min(scored)[1]] if scored else None
