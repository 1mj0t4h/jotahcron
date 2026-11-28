from __future__ import annotations

import io
import math
import wave

import numpy as np

MIN_UTTERANCE_S = 0.2
FRAME_S = 0.03
ACTIVE_RMS = 0.006
MIN_ACTIVE_S = 0.12


def pcm16_to_float(pcm16: np.ndarray) -> np.ndarray:
    return np.asarray(pcm16).reshape(-1).astype(np.float32) / 32768.0


def float_to_pcm16(samples: np.ndarray) -> np.ndarray:
    return (np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0) * 32767.0).astype("<i2")


def resample(samples: np.ndarray, from_rate: int, to_rate: int) -> np.ndarray:
    samples = np.asarray(samples, dtype=np.float32)
    if from_rate == to_rate or len(samples) == 0:
        return samples
    n_out = max(1, round(len(samples) * to_rate / from_rate))
    step = math.gcd(from_rate, to_rate)
    blocks = 1 << max(0, math.ceil(math.log2(len(samples) / (from_rate // step))))
    n_in, n_fft_out = from_rate // step * blocks, to_rate // step * blocks
    spectrum = np.fft.rfft(samples, n_in)
    keep = min(len(spectrum), n_fft_out // 2 + 1)
    out = np.fft.irfft(spectrum[:keep], n_fft_out) * (n_fft_out / n_in)
    return out[:n_out].astype(np.float32)


def voiced_seconds(samples: np.ndarray, sample_rate: int) -> float:
    frame = max(1, int(FRAME_S * sample_rate))
    count = len(samples) // frame
    frames = samples[: count * frame].reshape(count, frame)
    frames = frames - frames.mean(axis=1, keepdims=True)
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    return float(np.count_nonzero(rms >= ACTIVE_RMS) * FRAME_S)


def voice_onset(samples: np.ndarray, sample_rate: int) -> float:
    frame = max(1, int(0.01 * sample_rate))
    count = len(samples) // frame
    frames = np.asarray(samples[: count * frame], dtype=np.float32).reshape(count, frame)
    loud = np.flatnonzero(np.sqrt(np.mean(frames * frames, axis=1)) >= ACTIVE_RMS)
    return float(loud[0] * frame / sample_rate) if len(loud) else len(samples) / sample_rate


def has_speech(samples: np.ndarray, sample_rate: int) -> bool:
    return len(samples) >= MIN_UTTERANCE_S * sample_rate and voiced_seconds(samples, sample_rate) >= MIN_ACTIVE_S


def encode_wav(samples: np.ndarray, sample_rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(sample_rate))
        w.writeframes(float_to_pcm16(samples).tobytes())
    return buf.getvalue()


def decode_wav(data: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(data)) as w:
        if w.getsampwidth() != 2:
            raise ValueError("only 16-bit PCM WAV is supported")
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
        return pcm.reshape(-1, w.getnchannels())[:, 0].copy(), w.getframerate()
