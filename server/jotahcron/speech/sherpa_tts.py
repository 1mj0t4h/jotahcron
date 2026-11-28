from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable, Iterable

import numpy as np

from ..interfaces import TTSAudio
from . import catalog
from .audio import encode_wav, voice_onset
from .catalog import VOICES, Archive, Voice
from .hum import PIPER_HUM

log = logging.getLogger(__name__)

EMPTY_S = 0.1
MAX_LOADED = 3
SPEED_MIN, SPEED_MAX = 0.5, 2.0
SHORT_LETTERS = (12, 26)
SHORT_SPEEDUP = 1.25
LATE_ONSET_S = 0.45
LEAD_S = 0.04


def short_speedup(text: str) -> float:
    letters = sum(ch.isalpha() for ch in text)
    low, high = SHORT_LETTERS
    if letters >= high:
        return 1.0
    return SHORT_SPEEDUP - (SHORT_SPEEDUP - 1.0) * max(0, letters - low) / (high - low)


@dataclass
class Model:

    generate: Callable[[str, Voice, float], np.ndarray]
    sample_rate: int


class SherpaTTS:

    def __init__(self, load: Callable[[Voice], Model], voice: Voice, max_loaded: int = MAX_LOADED):
        self._load = load
        self.voice = voice
        self.max_loaded = max(1, max_loaded)
        self._models: OrderedDict[Archive, Model] = OrderedDict()
        self._lock = threading.Lock()
        self._load_lock = threading.Lock()
        self._broken: set[Archive] = set()
        self._warned: set[str] = set()
        self.name = f"{'piper' if voice.engine == 'vits' else voice.engine}:{voice.id}"
        self.sample_rate = self._model(voice).sample_rate


    def resolve(self, wanted: str | None) -> Voice:
        text = str(wanted or "").strip()
        if not text or text.lower() == "auto" or text == self.voice.id:
            return self.voice
        gender = catalog.gender_of(text)
        if gender is None:
            chosen = catalog.find_voice(text)
            if chosen is not None and chosen.installed():
                return chosen
            self._warn(text, "TTS: la voz %r %s; uso otra", text,
                       "no existe en el catálogo" if chosen is None else "no está descargada")
            gender = chosen.gender if chosen is not None else None
        if gender is None or gender == self.voice.gender:
            return self.voice
        found = catalog.auto_voice(gender)
        if found is None:
            self._warn(f"auto:{gender}", "TTS: no hay ninguna voz %s instalada; uso %s",
                       "de hombre" if gender == "m" else "de mujer", self.voice.id)
            return self.voice
        return found

    def open_mark(self, wanted: str | None) -> str:
        return str(self.resolve(wanted).options.get("open_mark", ","))

    def hum_text(self, wanted: str | None) -> str:
        return str(self.resolve(wanted).options.get("hum", PIPER_HUM))

    def voices(self) -> list[dict]:
        with self._lock:
            loaded = set(self._models)
        return [{**v.to_dict(), "active": v.id == self.voice.id, "loaded": v.archive in loaded} for v in VOICES]

    def loaded(self) -> list[str]:
        with self._lock:
            return [a.folder for a in self._models]


    def synthesize(self, text: str, voice: str | None = None, speed: float | None = None) -> TTSAudio:
        started = time.monotonic()
        rate = min(SPEED_MAX, max(SPEED_MIN, float(speed))) if speed else 1.0
        chosen = self.resolve(voice)
        try:
            model = self._model(chosen)
        except Exception:
            if chosen.archive == self.voice.archive:
                raise
            chosen = self.voice
            model = self._model(chosen)
        text = text.strip()
        if not text:
            samples = np.zeros(0, dtype=np.float32)
        elif chosen.engine == "supertonic":
            if chosen.options.get("short_speedup"):
                rate *= short_speedup(text)
            samples = self._on_time(model, text, chosen, rate)
        else:
            samples = model.generate(text, chosen, rate)
        if len(samples) == 0:
            samples = np.zeros(int(model.sample_rate * EMPTY_S), dtype=np.float32)
        return TTSAudio(data=encode_wav(samples, model.sample_rate), mime="audio/wav", sample_rate=model.sample_rate,
                        duration_s=len(samples) / model.sample_rate, elapsed_s=time.monotonic() - started)

    @staticmethod
    def _on_time(model: Model, text: str, voice: Voice, rate: float) -> np.ndarray:
        samples = model.generate(text, voice, rate)
        onset = voice_onset(samples, model.sample_rate)
        if onset > LATE_ONSET_S:
            again = model.generate(text, voice, rate)
            later = voice_onset(again, model.sample_rate)
            if later < onset:
                samples, onset = again, later
        return samples[int(max(0.0, onset - LEAD_S) * model.sample_rate):]

    def preload(self, voices: Iterable[str | None]) -> list[str]:
        ready: list[str] = []
        archives: list[Archive] = []
        for wanted in voices:
            chosen = self.resolve(wanted)
            if chosen.archive not in archives:
                if len(archives) >= self.max_loaded:
                    continue
                archives.append(chosen.archive)
            try:
                self._model(chosen)
            except Exception:
                continue
            ready.append(chosen.id)
        return ready


    def _model(self, voice: Voice) -> Model:
        archive = voice.archive
        with self._lock:
            model = self._models.get(archive)
            if model is not None:
                self._models.move_to_end(archive)
                return model
        with self._load_lock:
            with self._lock:
                model = self._models.get(archive)
                if model is not None:
                    self._models.move_to_end(archive)
                    return model
            if archive in self._broken:
                raise RuntimeError(f"el modelo de voz {archive.folder} no se pudo cargar")
            started = time.monotonic()
            try:
                model = self._load(voice)
                model.generate("Hola.", voice, 1.0)
            except Exception:
                self._broken.add(archive)
                log.exception("No pude cargar la voz %s", voice.id)
                raise
            with self._lock:
                self._models[archive] = model
                while len(self._models) > self.max_loaded:
                    dropped, _ = self._models.popitem(last=False)
                    log.info("TTS: descargo el modelo %s (máximo %d cargados)", dropped.folder, self.max_loaded)
            log.info("TTS: modelo %s cargado en %.1f s", archive.folder, time.monotonic() - started)
            return model

    def _warn(self, key: str, message: str, *args) -> None:
        if key not in self._warned:
            self._warned.add(key)
            log.warning(message, *args)


def model_loader(threads: int, speed: float) -> Callable[[Voice], Model]:
    import sherpa_onnx

    def load(voice: Voice) -> Model:
        files = {role: str(voice.archive.path / name) for role, name in voice.files.items()}
        if voice.engine == "vits":
            model = sherpa_onnx.OfflineTtsModelConfig(
                vits=sherpa_onnx.OfflineTtsVitsModelConfig(model=files["model"], tokens=files["tokens"],
                                                           data_dir=files["data_dir"]),
                num_threads=threads)
        elif voice.engine == "supertonic":
            model = sherpa_onnx.OfflineTtsModelConfig(
                supertonic=sherpa_onnx.OfflineTtsSupertonicModelConfig(**files), num_threads=threads)
        else:
            raise ValueError(f"unknown TTS engine {voice.engine!r}")
        engine = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=model))

        if voice.engine == "supertonic":
            def generate(text: str, v: Voice, rate: float) -> np.ndarray:
                config = sherpa_onnx.GenerationConfig()
                config.sid, config.speed = v.speaker, speed * rate
                config.num_steps = int(v.options["num_steps"])
                config.extra["lang"] = v.options["lang"]
                return np.asarray(engine.generate(text, config).samples, dtype=np.float32)
        else:
            def generate(text: str, v: Voice, rate: float) -> np.ndarray:
                samples = engine.generate(text, sid=v.speaker, speed=speed * rate).samples
                return np.asarray(samples, dtype=np.float32)

        return Model(generate, engine.sample_rate)

    return load


def load_sherpa_tts(voice: Voice, threads: int, speed: float) -> SherpaTTS:
    return SherpaTTS(model_loader(threads, speed), voice)
