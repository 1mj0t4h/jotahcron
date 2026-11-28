from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import numpy as np

from .text import words

log = logging.getLogger(__name__)

RATE = 16000
FRAME = 320
DEVICES = ("pc", "phone")
STORE_FILE = "voice.json"
STORE_VERSION = 1

PHRASES = (
    "Hola Jota, esta es mi voz de siempre.",
    "Quiero que me escuches sin tener que gritar.",
    "Hoy es un buen día para probar cosas nuevas.",
    "El perro de mi vecino ladra todas las mañanas.",
    "Cuéntame algo curioso antes de dormir.",
)
MIN_PHRASES, MAX_PHRASES = 3, 5

MODEL_FILE = "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
MODEL_ID = "3dspeaker-campplus-zh-en-advanced"
MODEL_SHA256 = "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b"
MODEL_SIZE = 28281165
MODEL_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
             + MODEL_FILE)
SIMILARITY = 0.35
SIMILARITY_STEP = 0.05
MIN_SPEECH_S = 1.0
CONSISTENCY = 0.5
REPEAT_ROUNDS = 2
MAX_SPEECH_S = 8.0

PHRASE_MIN_SPEECH_S = 1.0
PHRASE_MIN_RMS = 0.004
PHRASE_CLIP = 0.985
PHRASE_CLIP_SHARE = 0.002
MIN_SNR_DB = 10.0
NOISE_UNKNOWN = 0.0005
THRESHOLD_BELOW_DB = 10.0
THRESHOLD_BELOW_QUIETEST_DB = 7.0
NEAR_BELOW_DB = 5.0
NEAR_OVER_THRESHOLD = 1.6
THRESHOLD_MIN, THRESHOLD_MAX = 0.003, 0.08
NOISE_FACTOR = 3.0
CALIBRATION_TIMEOUT_S = 180.0

REASONS = {
    "short": "Muy corta: lee la frase completa.",
    "quiet": "Casi no te oigo: acércate un poco, sin gritar.",
    "loud": "Sonó saturado: aléjate un poco del micrófono.",
    "noisy": "Hay mucho ruido de fondo: espera a que baje y vuelve a leerla.",
    "unclear": "No te entendí bien: léela tal como está escrita.",
    "inconsistent": "Esta frase no sonó como las demás (¿habló alguien más?): léela otra vez.",
}


def to_float(pcm: np.ndarray, rate: int = RATE) -> np.ndarray:
    samples = np.asarray(pcm).reshape(-1)
    samples = samples.astype(np.float32) / 32768.0 if samples.dtype.kind in "iu" else samples.astype(np.float32)
    if rate != RATE and len(samples):
        from .speech.audio import resample
        samples = resample(samples, rate, RATE)
    return samples


def to_pcm16(samples: np.ndarray) -> np.ndarray:
    return (np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0) * 32767.0).astype("<i2")


def frame_rms(samples: np.ndarray) -> np.ndarray:
    count = len(samples) // FRAME
    frames = np.asarray(samples[: count * FRAME], dtype=np.float64).reshape(count, FRAME)
    return np.sqrt((frames * frames).mean(axis=1)) if count else np.zeros(0)


def speech_part(samples: np.ndarray) -> np.ndarray:
    rms = frame_rms(samples)
    if not len(rms):
        return np.zeros(0, dtype=np.float32)
    keep = rms >= max(0.1 * float(np.percentile(rms, 95)), 0.002)
    keep = keep | np.roll(keep, 1) | np.roll(keep, -1)
    frames = np.asarray(samples[: len(rms) * FRAME], dtype=np.float32).reshape(len(rms), FRAME)
    return frames[keep].reshape(-1)


def measure_phrase(pcm: np.ndarray, rate: int = RATE) -> dict:
    samples = to_float(pcm, rate)
    rms = frame_rms(samples)
    if not len(rms):
        return {"speech_s": 0.0, "voice_rms": 0.0, "noise_rms": NOISE_UNKNOWN, "peak": 0.0, "clipped": False}
    loud = float(np.percentile(rms, 95))
    core = rms[rms >= 0.316 * loud]
    speech_frames = int(np.count_nonzero(rms >= max(0.1 * loud, 0.002)))
    noise = float(np.percentile(rms, 5)) if len(rms) >= 20 else NOISE_UNKNOWN
    peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
    clipped = float(np.mean(np.abs(samples) >= PHRASE_CLIP)) >= PHRASE_CLIP_SHARE
    return {"speech_s": round(speech_frames * FRAME / RATE, 3), "voice_rms": float(np.median(core)) if len(core) else 0.0,
            "noise_rms": max(noise, 1e-5), "peak": peak, "clipped": clipped}


def phrase_problem(levels: dict) -> str | None:
    if levels["speech_s"] < PHRASE_MIN_SPEECH_S:
        return "short"
    if levels["clipped"]:
        return "loud"
    if levels["voice_rms"] < PHRASE_MIN_RMS:
        return "quiet"
    if _db(levels["voice_rms"] / max(levels["noise_rms"], 1e-6)) < MIN_SNR_DB:
        return "noisy"
    return None


def _db(ratio: float) -> float:
    return 20.0 * float(np.log10(max(ratio, 1e-9)))


def _from_db(db: float) -> float:
    return float(10.0 ** (db / 20.0))


def thresholds(levels: list[dict], noise_rms: float | None = None) -> dict:
    voice = float(np.median([lv["voice_rms"] for lv in levels]))
    quietest = float(min(lv["voice_rms"] for lv in levels))
    measured_noise = float(np.median([lv["noise_rms"] for lv in levels]))
    noise = max(measured_noise, noise_rms or 0.0)
    threshold_db = min(_db(voice) - THRESHOLD_BELOW_DB, _db(quietest) - THRESHOLD_BELOW_QUIETEST_DB)
    threshold = min(THRESHOLD_MAX, max(THRESHOLD_MIN, _from_db(threshold_db)))
    near = min(1.0, max(_from_db(_db(voice) - NEAR_BELOW_DB), threshold * NEAR_OVER_THRESHOLD))
    return {"voice_rms": round(voice, 5), "quietest_rms": round(quietest, 5), "noise_rms": round(noise, 6),
            "snr_db": round(_db(voice / max(noise, 1e-6)), 1), "threshold": round(threshold, 4),
            "near_threshold": round(near, 4), "near_factor": round(near / threshold, 2),
            "noise_limited": noise * NOISE_FACTOR > threshold}


def reads_like(transcript: str, phrase: str) -> bool:
    wanted = [w for w in words(phrase) if len(w) > 2] or words(phrase)
    heard = set(words(transcript))
    return bool(wanted) and sum(w in heard for w in wanted) / len(wanted) >= 0.5


class SpeakerModel:

    def __init__(self, path: Path, threads: int = 1):
        import sherpa_onnx
        config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(path), num_threads=threads, provider="cpu")
        self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(config)
        self._lock = threading.Lock()
        self.id = MODEL_ID
        self.dim = int(self._extractor.dim)

    def embed(self, samples: np.ndarray) -> np.ndarray | None:
        with self._lock:
            stream = self._extractor.create_stream()
            stream.accept_waveform(RATE, np.ascontiguousarray(samples, dtype=np.float32))
            stream.input_finished()
            if not self._extractor.is_ready(stream):
                return None
            vector = np.asarray(self._extractor.compute(stream), dtype=np.float32)
        norm = float(np.linalg.norm(vector))
        return vector / norm if norm > 0 else None


def model_path() -> Path:
    from .speech.catalog import models_dir
    return models_dir() / "speaker" / MODEL_FILE


def load_speaker_model() -> SpeakerModel:
    path = model_path()
    if not path.is_file():
        raise FileNotFoundError(f"falta el modelo de voz {path} (ejecuta scripts/setup_speech.py)")
    return SpeakerModel(path)


def _unit(vector: np.ndarray) -> np.ndarray:
    return vector / max(float(np.linalg.norm(vector)), 1e-9)


def outliers(embeddings: list[np.ndarray], minimum: float = CONSISTENCY) -> tuple[list[int], list[float]]:
    scores = []
    stack = np.stack(embeddings)
    for i in range(len(embeddings)):
        rest = np.delete(stack, i, axis=0)
        scores.append(float(_unit(rest.mean(axis=0)) @ stack[i]))
    bad = [i for i, s in enumerate(scores) if s < minimum]
    return bad, scores


class VoiceStore:

    def __init__(self, folder: Path | None):
        self.folder = Path(folder) if folder else None
        self.data = self._read()

    @property
    def path(self) -> Path | None:
        return self.folder / STORE_FILE if self.folder else None

    def _read(self) -> dict:
        empty = {"version": STORE_VERSION, "devices": {}}
        path = self.path
        if path is None or not path.is_file():
            return empty
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("could not read %s, starting without a calibration: %s", path, exc)
            return empty
        if not isinstance(data, dict) or not isinstance(data.get("devices"), dict):
            return empty
        return data

    def device(self, kind: str) -> dict | None:
        entry = self.data["devices"].get(kind)
        return entry if isinstance(entry, dict) else None

    def put(self, kind: str, entry: dict) -> None:
        self.data["devices"][kind] = entry
        self.save()

    def save(self) -> None:
        path = self.path
        if path is None:
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        part.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        os.replace(part, path)

    def clear(self, kind: str | None = None) -> None:
        if kind is None:
            self.data["devices"] = {}
        else:
            self.data["devices"].pop(kind, None)
        if self.path is not None and not self.data["devices"]:
            with contextlib.suppress(FileNotFoundError):
                self.path.unlink()
            return
        self.save()


def voiceprint_of(entry: dict | None) -> np.ndarray | None:
    vp = (entry or {}).get("voiceprint")
    if not isinstance(vp, dict) or vp.get("model") != MODEL_ID:
        return None
    try:
        centroid = np.asarray(vp["centroid"], dtype=np.float32)
    except (KeyError, TypeError, ValueError):
        return None
    return _unit(centroid) if centroid.ndim == 1 and len(centroid) else None


@dataclass
class Calibration:
    id: str
    device: str
    phrases: list[str]
    previous_threshold: float
    levels: dict[int, dict] = field(default_factory=dict)
    embeddings: dict[int, np.ndarray | None] = field(default_factory=dict)
    pending: list[int] = field(default_factory=list)
    rounds: int = 0
    noise: list[float] = field(default_factory=list)
    touched: float = field(default_factory=time.monotonic)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def _kind(conn: Any) -> str:
    return "phone" if getattr(conn, "remote", False) else "pc"


class VoiceGate:

    def __init__(self, cfg: Any, hub: Any, session: Any, *, folder: Path | None,
                 load_model: Callable[[], Any] | None):
        self.cfg = cfg
        self.hub = hub
        self.session = session
        self.store = VoiceStore(folder)
        self._load_model = load_model
        self.model: Any = None
        self.model_error: str | None = None
        self._loading: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()
        self._ids = itertools.count(1)
        self.calibration: Calibration | None = None
        self._watchdog: asyncio.Task | None = None
        self.last: dict | None = None


    @property
    def only_my_voice(self) -> bool:
        return self.cfg.get("audio.only_my_voice", False) is True

    def similarity(self, seconds: float = 1.0) -> float:
        base = _number(self.cfg.get("audio.voice_similarity"), SIMILARITY, 0.0, 1.0)
        return base + SIMILARITY_STEP * float(np.log2(min(max(seconds, 1.0), 4.0)))

    def min_speech_s(self) -> float:
        return _number(self.cfg.get("audio.voice_min_speech_s"), MIN_SPEECH_S, 0.0, 10.0)

    def phrase_count(self) -> int:
        return int(_number(self.cfg.get("audio.calibration_phrases"), MAX_PHRASES, MIN_PHRASES, MAX_PHRASES))

    def listening(self) -> str:
        return "phone" if self.hub.phone_connected() else "pc"

    @property
    def calibrating(self) -> bool:
        return self.calibration is not None

    def voiceprints(self) -> dict[str, np.ndarray]:
        out = {}
        for kind in DEVICES:
            vp = voiceprint_of(self.store.device(kind))
            if vp is not None:
                out[kind] = vp
        return out

    def wanted(self) -> bool:
        return self._load_model is not None and (self.calibrating or (self.only_my_voice and bool(self.voiceprints())))

    def active(self) -> bool:
        return self.only_my_voice and self.model is not None and bool(self.voiceprints()) and not self.calibrating


    def start(self, delay_s: float = 0.0) -> None:
        self.refresh(delay_s=delay_s)

    async def aclose(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        self.calibration = None

    def _spawn(self, coro: Any) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def refresh(self, delay_s: float = 0.0) -> None:
        if self.wanted():
            if self.model is None and (self._loading is None or self._loading.done()) and self.model_error is None:
                self._loading = self._spawn(self._load(delay_s))
        elif self.model is not None and not self.calibrating:
            self.model = None
            log.info("speaker model unloaded: «Solo mi voz» is off or there is no voiceprint")
        self.session.voice_gate = self if self.active() else None

    async def _load(self, delay_s: float) -> None:
        if delay_s:
            await asyncio.sleep(delay_s)
        started = time.monotonic()
        try:
            model = await asyncio.to_thread(self._load_model)
        except Exception as exc:
            self.model_error = str(exc) or type(exc).__name__
            log.warning("speaker model unavailable, «Solo mi voz» lets every voice through: %s", self.model_error)
        else:
            if self.wanted():
                self.model = model
                log.info("speaker model %s loaded in %d ms", getattr(model, "id", "?"),
                         round((time.monotonic() - started) * 1000))
        self.refresh()
        await self.announce()

    async def ensure_model(self) -> Any:
        if self._load_model is None or self.model_error is not None:
            return self.model
        if self.model is None:
            if self._loading is None or self._loading.done():
                self._loading = self._spawn(self._load(0.0))
            with contextlib.suppress(Exception):
                await asyncio.shield(self._loading)
        return self.model


    async def allows(self, pcm: np.ndarray, sample_rate: int) -> bool:
        model = self.model
        voiceprint = self.voiceprints().get(self.listening())
        if not self.only_my_voice or model is None or voiceprint is None or self.calibrating:
            return True
        samples = to_float(pcm, sample_rate)
        speech = speech_part(samples)
        seconds = len(speech) / RATE
        if seconds < self.min_speech_s():
            self.last = {"allowed": True, "score": None, "speech_s": round(seconds, 2)}
            return True
        started = time.monotonic()
        embedding = await asyncio.to_thread(model.embed, speech[: int(MAX_SPEECH_S * RATE)])
        if embedding is None:
            return True
        score = float(embedding @ voiceprint)
        allowed = score >= self.similarity(seconds)
        self.last = {"allowed": allowed, "score": round(score, 3), "speech_s": round(seconds, 2)}
        log.info("voice gate: %s (similarity %.2f, %.1f s of speech, %d ms)", "the owner" if allowed else "another voice",
                 score, seconds, round((time.monotonic() - started) * 1000))
        return allowed


    def device_view(self, kind: str) -> dict | None:
        entry = self.store.device(kind)
        if entry is None:
            return None
        levels = entry.get("levels") or {}
        return {"at": entry.get("at"), "in_use": entry.get("in_use", False) is True,
                "voiceprint": voiceprint_of(entry) is not None,
                "stale_voiceprint": bool(entry.get("voiceprint")) and voiceprint_of(entry) is None,
                "threshold": levels.get("threshold"), "near_threshold": levels.get("near_threshold"),
                "near_factor": levels.get("near_factor"), "voice_rms": levels.get("voice_rms"),
                "noise_rms": levels.get("noise_rms"), "snr_db": levels.get("snr_db"),
                "phrases": entry.get("phrases")}

    def view(self) -> dict:
        cal = self.calibration
        if self._load_model is None:
            model_state = "none"
        elif self.model is not None:
            model_state = "loaded"
        elif self.model_error is not None:
            model_state = "error"
        elif self._loading is not None and not self._loading.done():
            model_state = "loading"
        else:
            model_state = "idle"
        return {"only_my_voice": self.only_my_voice, "active": self.active(), "model": model_state,
                "model_error": self.model_error, "listening": self.listening(), "phrases": self.phrase_count(),
                "devices": {kind: self.device_view(kind) for kind in DEVICES},
                "calibrating": {"id": cal.id, "device": cal.device} if cal else None}

    async def announce(self) -> None:
        await self.hub.broadcast({"type": "voice", "voice": self.view()})


    async def on_audio_patch(self, audio: Any) -> None:
        changed = False
        if isinstance(audio, dict) and ("vad_threshold" in audio or "reply_threshold_factor" in audio):
            for kind in DEVICES:
                entry = self.store.device(kind)
                if entry is not None and entry.get("in_use"):
                    entry["in_use"] = False
                    changed = True
            if changed:
                self.store.save()
        before = self.view()
        self.refresh()
        if changed or self.view() != before or (isinstance(audio, dict) and "only_my_voice" in audio):
            await self.announce()

    async def clear(self, kind: str | None = None) -> dict:
        self.store.clear(kind)
        if not self.voiceprints() and self.only_my_voice:
            self.cfg.patch({"audio": {"only_my_voice": False}})
        self.refresh()
        await self.announce()
        return self.view()


    def effective_threshold(self, kind: str) -> float:
        entry = self.store.device(kind)
        if entry is not None and entry.get("in_use") and (entry.get("levels") or {}).get("threshold"):
            return float(entry["levels"]["threshold"])
        return _number(self.cfg.get("audio.vad_threshold"), 0.015, THRESHOLD_MIN, 1.0)

    async def begin(self) -> dict:
        device = self.listening()
        if self.calibration is not None:
            await self._cancel("restarted")
        phrases = list(PHRASES[: self.phrase_count()])
        cal = Calibration(id=f"c{next(self._ids)}", device=device, phrases=phrases,
                          previous_threshold=self.effective_threshold(device), pending=list(range(len(phrases))))
        self.calibration = cal
        self.refresh()
        if self.wanted() and self.model is None:
            self._spawn(self.ensure_model())
        with contextlib.suppress(Exception):
            await self.session.interrupt("button")
        if self._watchdog is None or self._watchdog.done():
            self._watchdog = self._spawn(self._watch())
        log.info("voice calibration %s started on the %s", cal.id, device)
        message = {"type": "voice_calibration", "state": "started", "id": cal.id, "device": device,
                   "phrases": phrases, "intro": "Quédate donde sueles estar y habla normal, sin gritar."}
        await self.hub.broadcast(message)
        await self.announce()
        return message

    async def cancel(self, cal_id: Any = None) -> None:
        cal = self.calibration
        if cal is not None and (cal_id in (None, "") or str(cal_id) == cal.id):
            await self._cancel("cancelled")

    async def _cancel(self, reason: str) -> None:
        cal, self.calibration = self.calibration, None
        if cal is None:
            return
        log.info("voice calibration %s %s", cal.id, reason)
        self.refresh()
        await self.hub.broadcast({"type": "voice_calibration", "state": "cancelled", "id": cal.id,
                                  "device": cal.device, "reason": reason})
        await self.announce()

    async def _watch(self) -> None:
        while self.calibration is not None:
            await asyncio.sleep(5)
            cal = self.calibration
            if cal is not None and time.monotonic() - cal.touched > CALIBRATION_TIMEOUT_S:
                await self._cancel("timeout")

    async def forget(self, conn: Any) -> None:
        cal = self.calibration
        if cal is None or getattr(conn, "role", None) != "device" or _kind(conn) != cal.device:
            return
        others = [c for c in getattr(self.hub, "_connections", {}).values()
                  if c is not conn and c.role == "device" and _kind(c) == cal.device]
        if not others:
            await self._cancel("disconnected")

    async def on_message(self, conn: Any, message: dict) -> None:
        action = str(message.get("action") or "")
        if action == "start":
            await self.begin()
        elif action == "cancel":
            await self.cancel(message.get("id"))
        elif action == "noise":
            cal = self.calibration
            value = message.get("noise_rms")
            if cal is not None and str(message.get("id")) == cal.id and _kind(conn) == cal.device \
                    and isinstance(value, (int, float)) and 0 < value < 1:
                cal.noise.append(float(value))

    async def on_sample(self, conn: Any, header: dict, payload: bytes) -> None:
        cal = self.calibration
        index = header.get("index")
        if cal is None or str(header.get("id")) != cal.id or _kind(conn) != cal.device or not isinstance(index, int) \
                or not 0 <= index < len(cal.phrases):
            await self.hub.send(conn, {"type": "voice_sample_result", "id": header.get("id"), "index": index,
                                       "ok": False, "reason": "stale", "message": ""})
            return
        rate = int(header.get("sample_rate") or RATE)
        pcm = np.frombuffer(payload[: len(payload) - len(payload) % 2], dtype="<i2")
        async with cal.lock:
            if self.calibration is not cal:
                return
            cal.touched = time.monotonic()
            result = await self._judge(cal, index, pcm, rate)
            if self.calibration is not cal:
                return
            await self.hub.send(conn, result)
            if result["ok"] and not cal.pending:
                await self._finish(cal)

    async def _judge(self, cal: Calibration, index: int, pcm: np.ndarray, rate: int) -> dict:
        levels = measure_phrase(pcm, rate)
        reason = phrase_problem(levels)
        samples = None
        if reason is None:
            heard = await self._transcribe(pcm, rate)
            if heard is not None and not reads_like(heard, cal.phrases[index]):
                reason = "unclear"
        embedding = None
        if reason is None:
            model = await self.ensure_model() if self._load_model is not None else None
            if model is not None:
                samples = speech_part(to_float(pcm, rate))
                embedding = await asyncio.to_thread(model.embed, samples)
        if reason is None:
            cal.levels[index] = levels
            cal.embeddings[index] = embedding
            if index in cal.pending:
                cal.pending.remove(index)
        result = {"type": "voice_sample_result", "id": cal.id, "index": index, "ok": reason is None,
                  "reason": reason, "message": REASONS.get(reason, "") if reason else "",
                  "level": round(levels["voice_rms"], 5), "next": cal.pending[0] if cal.pending else None}
        log.info("voice calibration %s, phrase %d: %s (%.1f s of speech, level %.4f)", cal.id, index + 1,
                 reason or "ok", levels["speech_s"], levels["voice_rms"])
        return result

    async def _transcribe(self, pcm: np.ndarray, rate: int) -> str | None:
        stt = getattr(self.session, "stt", None)
        if stt is None:
            return None
        lock = getattr(self.session, "_stt_lock", None) or threading.Lock()
        language = str(self.cfg.get("stt.language") or "auto")

        def call() -> str:
            with lock:
                return stt.transcribe(pcm, rate, None if language == "auto" else language).text or ""

        try:
            return await asyncio.to_thread(call)
        except Exception as exc:
            log.warning("could not check a calibration phrase with the recogniser: %s", exc)
            return None

    async def _finish(self, cal: Calibration) -> None:
        indices = sorted(cal.levels)
        embeddings = [cal.embeddings.get(i) for i in indices]
        voiceprint = None
        note = None
        if embeddings and all(e is not None for e in embeddings):
            bad, scores = outliers(embeddings)
            if bad and cal.rounds < REPEAT_ROUNDS and len(bad) < len(indices):
                ask = [indices[i] for i in sorted(bad, key=lambda i: scores[i])]
                cal.rounds += 1
                cal.pending = ask
                for i in ask:
                    cal.levels.pop(i, None)
                    cal.embeddings.pop(i, None)
                await self.hub.broadcast({"type": "voice_calibration", "state": "repeat", "id": cal.id,
                                          "device": cal.device, "indices": list(ask), "reason": "inconsistent",
                                          "message": REASONS["inconsistent"]})
                return
            keep = [i for i, s in enumerate(scores) if s >= CONSISTENCY]
            if len(keep) >= MIN_PHRASES:
                chosen = [embeddings[i] for i in keep]
                centroid = _unit(np.mean(np.stack(chosen), axis=0))
                voiceprint = {"model": MODEL_ID, "dim": int(len(centroid)),
                              "centroid": [round(float(v), 5) for v in centroid],
                              "embeddings": [[round(float(v), 5) for v in e] for e in chosen],
                              "consistency": round(float(np.mean([scores[i] for i in keep])), 3)}
            else:
                note = "inconsistent"
        elif self._load_model is not None:
            note = "no_model"
        levels = thresholds([cal.levels[i] for i in indices], max(cal.noise) if cal.noise else None)
        entry = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "in_use": True,
                 "phrases": len(indices), "levels": levels}
        if voiceprint is not None:
            entry["voiceprint"] = voiceprint
        else:
            previous = self.store.device(cal.device) or {}
            if voiceprint_of(previous) is not None:
                entry["voiceprint"] = previous["voiceprint"]
        self.store.put(cal.device, entry)
        if voiceprint is not None and not self.only_my_voice:
            self.cfg.patch({"audio": {"only_my_voice": True}})
        self.calibration = None
        self.refresh()
        text = summary(levels, cal.previous_threshold, voiceprint is not None, note, self.only_my_voice)
        log.info("voice calibration %s done on the %s: threshold %.4f, «no» %.4f, voiceprint %s", cal.id, cal.device,
                 levels["threshold"], levels["near_threshold"], "yes" if voiceprint else note or "kept")
        await self.hub.broadcast({"type": "voice_calibration", "state": "done", "id": cal.id, "device": cal.device,
                                  "levels": levels, "voiceprint": voiceprint is not None, "note": note,
                                  "text": text})
        await self.announce()


def summary(levels: dict, previous: float, learned: bool, note: str | None, only_mine: bool) -> str:
    lines = ["Listo. Ya te oigo con tu voz normal desde ahí."]
    if previous >= levels["threshold"] * 2:
        lines.append("Antes tenías que hablar bastante más fuerte.")
    lines.append("Mientras respondo, un «no» normal desde ahí me para; uno dicho lejos, no.")
    if levels["snr_db"] < MIN_SNR_DB + 6 or levels["noise_limited"]:
        lines.append("Hay bastante ruido de fondo: si te cuesta que te oiga, acércate un poco.")
    if learned:
        lines.append("Aprendí tu voz: con «Solo mi voz» encendido, otras voces, la tele y los ruidos no me activan."
                     if only_mine else "Aprendí tu voz. Enciende «Solo mi voz» en el panel para que solo tú me actives.")
    elif note == "inconsistent":
        lines.append("No pude aprender tu voz: las frases sonaban distintas entre sí (¿hablaba alguien más?). "
                     "Solo ajusté el volumen; vuelve a calibrar cuando haya silencio.")
    elif note == "no_model":
        lines.append("No tengo el modelo de voz instalado, así que solo ajusté el volumen.")
    return " ".join(lines)


def _number(value: Any, default: float, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return min(high, max(low, number)) if number == number else default
