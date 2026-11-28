from __future__ import annotations

import asyncio
import copy
import io
import json
import re
import shutil
import tempfile
import threading
import time
import wave

from pathlib import Path

import numpy as np

from jotahcron.app import NullMemory
from jotahcron.config import DEFAULT_PATH, Config, deep_merge
from jotahcron.interfaces import ForgetResult, Transcript, TTSAudio

LEGACY_PERSONAS = json.loads((Path(__file__).with_name("legacy_personas.json")).read_text(encoding="utf-8"))
LEGACY = {
    "memory": {"enabled": True, "consolidate_idle_s": 3600, "history_turns": 12},
    "personas": LEGACY_PERSONAS,
    "audio": {"stop_word_only": False, "vad_silence_ms": 800, "speak_pieces": False, "reaction": False,
              "early_pause_ms": 0},
}


def make_config(overrides: dict | None = None) -> Config:
    return Config(cast_defaults(), deep_merge(LEGACY, overrides or {}))


TEST_CAST = [
    {"id": "marina", "name": "Marina", "gender": "f", "aliases": ["marinna", "marrina", "malina", "marine", "mariña"],
     "voice": "auto:f", "pitch": 0, "speed": 1.0, "avatar": "auto", "tint": None},
    {"id": "bruno", "name": "Bruno", "gender": "m",
     "aliases": ["bruno", "brunno", "brunoe", "bruni", "brunoy", "vruno", "bruneo", "bruuno"],
     "voice": "auto:m", "pitch": 0, "speed": 1.0, "avatar": "auto", "tint": None},
    {"id": "mateo", "name": "Mateo", "gender": "m", "aliases": ["matteo", "mateus", "mati", "matu", "matto", "matheo", "mattheo", "mateyo"],
     "voice": "auto:m", "pitch": -3, "speed": 1.0, "avatar": "auto", "tint": None},
]
TRACK_CAST = {"A": "mateo", "B": "marina", "C": "bruno"}


def _test_verticals() -> Path:
    source = DEFAULT_PATH.parent / "vertical"
    target = Path(tempfile.mkdtemp(prefix="verticals-"))
    shutil.copytree(source, target, dirs_exist_ok=True)
    for definition in target.glob("*/vertical.json"):
        raw = json.loads(definition.read_text(encoding="utf-8"))
        if isinstance(raw.get("data"), dict):
            raw["data"].pop("more", None)
        for key, track in (raw.get("tracks") or {}).items():
            if key in TRACK_CAST:
                track["persona"] = TRACK_CAST[key]
        definition.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


TEST_VERTICALS = _test_verticals()


def cast_defaults() -> dict:
    defaults = json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))
    defaults["personas"]["list"] += copy.deepcopy(TEST_CAST)
    defaults["vertical"]["dir"] = str(TEST_VERTICALS)
    return defaults


def default_config(overrides: dict | None = None) -> Config:
    return Config(cast_defaults(), deep_merge({}, overrides or {}))


async def until(predicate, timeout: float = 3.0, message: str = "condition") -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {message}")
        await asyncio.sleep(0.01)


class FakeLLM:

    def __init__(self, *replies: str | BaseException, delay: float = 0.0, piece_chars: int = 6):
        self.replies = list(replies)
        self.default_reply = "Hola. ¿Qué tal estás?"
        self.delay = delay
        self.piece_chars = piece_chars
        self.calls: list[list[dict]] = []
        self.options: list[dict] = []
        self.warmups: list[list[dict]] = []
        self.cancelled = 0
        self.finished = 0
        self.last_stats: dict = {}
        self.ok = True
        self.vision: str | BaseException = "fake-vision"

    async def resolve(self, role: str = "chat", *, refresh: bool = False) -> str:
        if role == "vision":
            if isinstance(self.vision, BaseException):
                raise self.vision
            return self.vision
        return {"chat": "fake-1b", "memory": "fake-4b", "embed": "fake-embed"}.get(role, "fake-1b")

    async def chat_stream(self, messages: list[dict], **kw):
        self.calls.append(copy.deepcopy(messages))
        self.options.append(kw)
        reply = self.replies.pop(0) if self.replies else self.default_reply
        if isinstance(reply, BaseException):
            raise reply
        started = time.monotonic()
        try:
            for i in range(0, len(reply), self.piece_chars):
                await asyncio.sleep(self.delay)
                yield reply[i : i + self.piece_chars]
        except (asyncio.CancelledError, GeneratorExit):
            self.cancelled += 1
            raise
        self.finished += 1
        self.last_stats = {"model": "fake-1b", "first_token_ms": 1, "total_ms": round((time.monotonic() - started) * 1000),
                           "prompt_tokens": 100, "prompt_ms": 5, "output_tokens": len(reply) // 4, "output_ms": 5}

    async def warmup(self, role: str = "chat", messages: list[dict] | None = None) -> bool:
        self.warmups.append(copy.deepcopy(messages or []))
        return self.ok

    async def status(self) -> dict:
        return {"ok": self.ok, "version": "0.0-fake", "base_url": "fake", "chat": "fake-1b", "memory": "fake-4b",
                "embed": "fake-embed", "models": [{"name": "fake-1b"}], "error": None if self.ok else "caída"}

    async def aclose(self) -> None:
        pass


class FakeSTT:
    name = "fake-stt"

    def __init__(self, *texts: str, delay: float = 0.0):
        self.texts = list(texts)
        self.delay = delay
        self.calls: list[int] = []
        self.active = 0
        self.max_active = 0
        self._guard = threading.Lock()

    def transcribe(self, pcm16: np.ndarray, sample_rate: int = 16000, language: str | None = None) -> Transcript:
        with self._guard:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            time.sleep(self.delay)
            self.calls.append(len(pcm16))
            text = self.texts.pop(0) if self.texts else ""
            return Transcript(text=text, language=language, audio_s=len(pcm16) / sample_rate, elapsed_s=self.delay)
        finally:
            with self._guard:
                self.active -= 1


def wav_bytes(seconds: float, rate: int = 16000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"\x00\x00" * int(seconds * rate))
    return buffer.getvalue()


class FakeTTS:
    name = "fake-tts"

    def __init__(self, *, delay: float = 0.0, seconds_per_char: float = 0.002, fail: bool = False):
        self.delay = delay
        self.seconds_per_char = seconds_per_char
        self.fail = fail
        self.texts: list[str] = []
        self.voices_used: list[str | None] = []
        self.started_at: list[float] = []
        self.active = 0
        self.max_active = 0
        self._guard = threading.Lock()

    def synthesize(self, text: str, voice: str | None = None) -> TTSAudio:
        with self._guard:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            self.started_at.append(time.monotonic())
            time.sleep(self.delay)
            if self.fail:
                raise RuntimeError("voz rota")
            self.texts.append(text)
            self.voices_used.append(voice)
            seconds = len(text) * self.seconds_per_char
            return TTSAudio(data=wav_bytes(seconds), mime="audio/wav", sample_rate=16000, duration_s=seconds,
                            elapsed_s=self.delay)
        finally:
            with self._guard:
                self.active -= 1

    def voices(self) -> list[dict]:
        return [{"id": "fake", "label": "Voz de prueba", "language": "es", "gender": "f", "installed": True}]


class LegacyTTS(FakeTTS):

    def synthesize(self, text: str) -> TTSAudio:
        return super().synthesize(text)


class FakeMemory(NullMemory):

    name = "FakeMemory"

    def __init__(self, *, recall: list[str] | None = None, profile: dict[str, list[str]] | None = None,
                 consolidate_delay: float = 0.0, extracted: list[str] | None = None):
        super().__init__()
        self.recall_items = list(recall or [])
        self.profile = dict(profile or {})
        self.consolidate_delay = consolidate_delay
        self.extracted = list(extracted or ["Le gusta hablar."])
        self.logged: list[tuple[str, str, str]] = []
        self.threads: list[str | None] = []
        self.recall_queries: list[str] = []
        self.consolidated: list[str] = []
        self.consolidate_cancelled = 0
        self.forget_calls: list[tuple[str, str, str | None]] = []
        self.adopted: list[str] = []

    async def log_turn(self, person_id, role, text, persona=None):
        self.logged.append((person_id, role, text))
        self.threads.append(persona)
        return await super().log_turn(person_id, role, text, persona=persona)

    def core_profile(self, person_id, max_items=12):
        return self.profile.get(person_id, [])[:max_items]

    async def recall(self, person_id, query, k=6):
        self.recall_queries.append(query)
        return self.recall_items[:k]

    async def consolidate(self, person_id):
        try:
            await asyncio.sleep(self.consolidate_delay)
        except asyncio.CancelledError:
            self.consolidate_cancelled += 1
            raise
        self.consolidated.append(person_id)
        return [await self.add_memory(person_id, text, "gustos") for text in self.extracted]

    def detect_identity(self, text):
        match = re.search(r"\b(?:me llamo|soy)\s+([A-ZÁÉÍÓÚÑ][\wáéíóúñ]+)", text)
        return match.group(1) if match else None

    def adopt_guest(self, person_id):
        self.adopted.append(person_id)
        super().adopt_guest(person_id)

    def is_forget_request(self, text):
        return "olvida" in text.lower()

    async def forget(self, person_id, utterance, *, confirm_token=None):
        self.forget_calls.append((person_id, utterance, confirm_token))
        turns = self._turns.get(person_id, [])
        if "todo" in utterance.lower():
            if confirm_token != "tok-1":
                return ForgetResult(handled=True, scope="all", needs_confirmation=True, confirm_token="tok-1",
                                    spoken_reply="¿Seguro que quieres que lo olvide todo?")
            removed = [t.id for t in turns]
            memories = len(self._memories.pop(person_id, {}))
            self._turns[person_id] = []
            self._relations.pop(person_id, None)
            return ForgetResult(handled=True, scope="all", forgotten_memories=memories, forgotten_turns=len(removed),
                                removed_turn_ids=removed, spoken_reply="Listo, lo he olvidado todo.")
        removed = [t.id for t in turns[-2:]]
        self._turns[person_id] = turns[:-2]
        return ForgetResult(handled=True, scope="last", forgotten_turns=len(removed), removed_turn_ids=removed,
                            spoken_reply="Vale, eso ya no lo recuerdo.")


class FakeSocket:

    def __init__(self, *, fail: bool = False):
        self.frames: list[str | bytes] = []
        self.fail = fail
        self.closed = False

    async def send_text(self, text: str) -> None:
        if self.fail:
            raise ConnectionError("socket gone")
        self.frames.append(text)

    async def send_bytes(self, data: bytes) -> None:
        if self.fail:
            raise ConnectionError("socket gone")
        self.frames.append(data)

    async def close(self) -> None:
        self.closed = True

    def messages(self, kind: str | None = None) -> list[dict]:
        decoded = [json.loads(f) for f in self.frames if isinstance(f, str)]
        return [m for m in decoded if kind is None or m["type"] == kind]
