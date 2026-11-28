from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from ..interfaces import Transcript
from .audio import decode_wav, has_speech, pcm16_to_float, resample, voiced_seconds
from .catalog import SttModel
from .filters import clean_transcript

MODEL_RATE = 16000

LEAD_IN_LANGUAGE = "es"
LEAD_IN_BELOW_S = 1.5
LEAD_IN_GAP_S = 0.8
_LEADING_PUNCTUATION = " .,;:!?¡¿…"


class SherpaSTT:

    def __init__(self, recognizer, name: str, lead_in: np.ndarray | None = None):
        self._recognizer = recognizer
        self._lead_in = lead_in
        self.name = name

    def transcribe(self, pcm16: np.ndarray, sample_rate: int = 16000, language: str | None = None) -> Transcript:
        started = time.monotonic()
        samples = pcm16_to_float(pcm16)
        audio_s = len(samples) / sample_rate
        text, detected = "", None
        if has_speech(samples, sample_rate):
            samples = resample(samples, sample_rate, MODEL_RATE)
            if self._needs_lead_in(samples, language):
                text = self._decode_after_lead_in(samples)
            else:
                result = self._decode(samples)
                text, detected = result.text, (getattr(result, "lang", "") or None)
        return Transcript(text=clean_transcript(text), language=detected, audio_s=audio_s,
                          elapsed_s=time.monotonic() - started)

    def _needs_lead_in(self, samples: np.ndarray, language: str | None) -> bool:
        if self._lead_in is None or (language and not language.lower().startswith(LEAD_IN_LANGUAGE)):
            return False
        return voiced_seconds(samples, MODEL_RATE) < LEAD_IN_BELOW_S

    def _decode_after_lead_in(self, samples: np.ndarray) -> str:
        gap = np.zeros(int(LEAD_IN_GAP_S * MODEL_RATE), dtype=np.float32)
        result = self._decode(np.concatenate([self._lead_in, gap, samples]))
        cut = (len(self._lead_in) + len(gap) / 2) / MODEL_RATE
        text = "".join(token for token, at in zip(result.tokens, result.timestamps) if at >= cut)
        return text.lstrip(_LEADING_PUNCTUATION)

    def _decode(self, samples: np.ndarray):
        stream = self._recognizer.create_stream()
        stream.accept_waveform(MODEL_RATE, samples)
        self._recognizer.decode_stream(stream)
        return stream.result


def load_sherpa_stt(model: SttModel, threads: int, lead_in: Path | None = None) -> SherpaSTT:
    import sherpa_onnx

    files = {role: str(model.archive.path / name) for role, name in model.files.items()}
    recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=files["encoder"], decoder=files["decoder"], joiner=files["joiner"], tokens=files["tokens"],
        num_threads=threads, model_type="nemo_transducer", decoding_method="greedy_search")
    lead_samples = None
    if lead_in is not None:
        pcm, rate = decode_wav(lead_in.read_bytes())
        lead_samples = resample(pcm16_to_float(pcm), rate, MODEL_RATE)
    stt = SherpaSTT(recognizer, f"sherpa-{model.id}", lead_samples)
    stt._decode(np.zeros(MODEL_RATE, dtype=np.float32))
    return stt
