from __future__ import annotations

import bisect
import logging
import time
import wave
from dataclasses import replace

import numpy as np

from ..interfaces import TTSAudio
from .audio import decode_wav, encode_wav, pcm16_to_float

log = logging.getLogger(__name__)

MIN_SEMITONES, MAX_SEMITONES = -6.0, 6.0
FMIN, FMAX = 60.0, 400.0
ANALYSIS_RATE = 6000
HOP_S = 0.01
FRAME_PERIODS = 2.5
VOICED = 0.5
SILENT = 1e-3
SEARCH = 0.2
UNVOICED_S = 0.005


def clamp(semitones: float) -> float:
    return min(MAX_SEMITONES, max(MIN_SEMITONES, float(semitones)))


def shift_pitch(samples: np.ndarray, sample_rate: int, semitones: float) -> np.ndarray:
    x = np.asarray(samples, dtype=np.float32).reshape(-1)
    alpha = 2.0 ** (clamp(semitones) / 12.0)
    if abs(alpha - 1.0) < 1e-4 or len(x) < sample_rate / FMIN * 2:
        return x.copy()
    hop = max(1, round(sample_rate * HOP_S))
    periods = _periods(x, sample_rate, hop)
    if not periods.any():
        return x.copy()
    marks, halves, voiced = _analysis_marks(x, periods.tolist(), hop, max(2, round(sample_rate * UNVOICED_S)))
    positions, sources = _synthesis_marks(marks, halves, voiced, alpha, len(x))
    return _overlap_add(x, np.asarray(marks), np.asarray(halves), positions, sources)


def shift_wav(data: bytes, semitones: float) -> bytes:
    pcm, rate = decode_wav(data)
    return encode_wav(shift_pitch(pcm16_to_float(pcm), rate, semitones), rate)


_left_alone: set[str] = set()


def shift_audio(audio: TTSAudio, semitones: float) -> TTSAudio:
    if abs(clamp(semitones)) < 1e-3:
        return audio
    if audio.mime != "audio/wav":
        _left_alone_once(audio.mime, "only WAV can be shifted")
        return audio
    started = time.perf_counter()
    try:
        data = shift_wav(audio.data, semitones)
    except (ValueError, EOFError, wave.Error) as exc:
        _left_alone_once("wav", str(exc))
        return audio
    return replace(audio, data=data, elapsed_s=audio.elapsed_s + time.perf_counter() - started)


def _left_alone_once(kind: str, why: str) -> None:
    if kind not in _left_alone:
        _left_alone.add(kind)
        log.info("voice pitch not applied to %s audio (%s): it plays at its natural pitch", kind, why)


def _periods(x: np.ndarray, sample_rate: int, hop: int) -> np.ndarray:
    q = max(1, round(sample_rate / ANALYSIS_RATE))
    y = x[: len(x) // q * q].reshape(-1, q).mean(axis=1)
    rate = sample_rate / q
    frame = int(FRAME_PERIODS * rate / FMIN) // 2 * 2
    half = frame // 2
    count = 1 + len(x) // hop
    starts = np.round(np.arange(count) * (hop / q)).astype(np.int64)
    padded = np.pad(y, (half, half + int(hop / q) + 2))
    frames = padded[starts[:, None] + np.arange(frame)[None, :]]
    frames -= frames.mean(axis=1, keepdims=True)
    energy = (frames * frames).mean(axis=1)
    window = np.hanning(frame).astype(np.float32)
    size = 1 << (2 * frame - 1).bit_length()
    acf = np.fft.irfft(np.abs(np.fft.rfft(frames * window, size)) ** 2, size)[:, :half]
    wacf = np.fft.irfft(np.abs(np.fft.rfft(window, size)) ** 2, size)[:half]
    r = acf / np.maximum(acf[:, :1], 1e-12) / (wacf / wacf[0])
    lo, hi = int(rate / FMAX), min(half - 1, int(rate / FMIN) + 2)
    band = r[:, lo:hi]
    best = band.max(axis=1)
    inner = band[:, 1:-1]
    peaks = (inner >= band[:, :-2]) & (inner >= band[:, 2:]) & (inner >= 0.9 * best[:, None])
    lag = np.clip(np.where(peaks.any(axis=1), peaks.argmax(axis=1) + 1, band.argmax(axis=1)), 1, band.shape[1] - 2)
    rows = np.arange(count)
    left, centre, right = band[rows, lag - 1], band[rows, lag], band[rows, lag + 1]
    curve = left - 2 * centre + right
    offset = np.clip(0.5 * (left - right) / np.where(np.abs(curve) > 1e-9, curve, -1.0), -0.5, 0.5)
    voiced = (best > VOICED) & (energy > SILENT * max(float(energy.max()), 1e-12))
    period = np.where(voiced, (lo + lag + offset) * q, 0.0)
    ranked = np.sort(np.lib.stride_tricks.sliding_window_view(np.pad(period, 2), 5), axis=1)
    n_voiced = (ranked > 0).sum(axis=1)
    median = ranked[rows, np.clip(5 - n_voiced + (n_voiced - 1) // 2, 0, 4)]
    return np.where(voiced & (n_voiced >= 3), median, period)


def _analysis_marks(x: np.ndarray, periods: list[float], hop: int,
                    unvoiced: int) -> tuple[list[int], list[float], list[bool]]:
    n, last = len(x), len(periods) - 1
    marks: list[int] = []
    halves: list[float] = []
    voiced: list[bool] = []
    t = 0
    while t < n:
        period = periods[min(last, int(t / hop + 0.5))]
        if not period:
            marks.append(t)
            halves.append(float(unvoiced))
            voiced.append(False)
            t += unvoiced
            continue
        if voiced and voiced[-1]:
            reach = int(SEARCH * halves[-1]) + 1
            expected = int(marks[-1] + halves[-1])
            lo, hi = max(marks[-1] + 1, expected - reach), min(n, expected + reach + 1)
        else:
            lo, hi = t, min(n, t + int(period) + 1)
        if hi <= lo:
            break
        mark = lo + int(x[lo:hi].argmax())
        marks.append(mark)
        halves.append(periods[min(last, int(mark / hop + 0.5))] or period)
        voiced.append(True)
        t = int(mark + halves[-1])
    return marks, halves, voiced


def _synthesis_marks(marks: list[int], halves: list[float], voiced: list[bool], alpha: float,
                     n: int) -> tuple[np.ndarray, np.ndarray]:
    positions: list[float] = []
    sources: list[int] = []
    last = len(marks) - 1
    t = float(marks[0])
    while t < n:
        i = bisect.bisect_left(marks, t)
        if i > last or (i > 0 and t - marks[i - 1] < marks[i] - t):
            i -= 1
        positions.append(t)
        sources.append(i)
        t += halves[i] / alpha if voiced[i] else halves[i]
    return np.round(np.asarray(positions)).astype(np.int64), np.asarray(sources, dtype=np.int64)


def _overlap_add(x: np.ndarray, marks: np.ndarray, halves: np.ndarray, positions: np.ndarray,
                 sources: np.ndarray) -> np.ndarray:
    n = len(x)
    half = halves[sources]
    width = np.ceil(half).astype(np.int64)
    pad = int(width.max()) + 1
    lengths = 2 * width + 1
    starts = np.cumsum(lengths) - lengths
    offset = np.arange(int(lengths.sum())) - np.repeat(starts + width, lengths)
    window = offset * np.repeat((np.pi / half).astype(np.float32), lengths)
    np.clip(window, -np.pi, np.pi, out=window)
    np.cos(window, out=window)
    window *= 0.5
    window += 0.5
    source = np.repeat(marks[sources] + pad, lengths) + offset
    target = np.repeat(positions + pad, lengths) + offset
    padded = np.pad(x, pad, mode="edge")
    out = np.bincount(target, weights=padded[source] * window, minlength=n + 2 * pad)[pad: pad + n]
    norm = np.bincount(target, weights=window, minlength=n + 2 * pad)[pad: pad + n]
    return (out / np.maximum(norm, 1e-2)).astype(np.float32)
