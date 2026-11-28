from __future__ import annotations

import asyncio
import contextlib
import copy
import dataclasses
import functools
import inspect
import itertools
import logging
import math
import random
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import numpy as np

from . import personas as characters
from . import prompts
from . import speech_style
from . import vision as seeing
from .config import Config
from .hub import Hub
from .interfaces import STT, TTS, ForgetResult, Memory, MemoryStore, Person, Relation, TTSAudio, Turn
from .llm import LLMError
from .personas import Persona, Registry
from .text import (CLOSERS, COMPLETE, EMOJI, INCOMPLETE, TERMINATORS, PieceSplitter, SentenceSplitter,
                   STOP_WORDS, decimal_comma, guess_emotion, is_echo, is_stop_word, open_for_speech, parse_confirmation,
                   speakable, split_sentences, stop_word_spots, utterance_end, words)
from .vision import Look

log = logging.getLogger(__name__)

IDLE, LISTENING, TRANSCRIBING, THINKING, SPEAKING = "idle", "listening", "transcribing", "thinking", "speaking"
TRIO, SOLO = "trio", "solo"
COUNCIL = "__council__"

ECHO_WINDOW_S = 1.5
LISTEN_GRACE_S = 1.0
PLAYBACK_MARGIN_S = 2.5
SPEECH_CHARS_PER_S = 14.0
EARLY_FLUSH_CHARS = 50
TTS_QUEUE_SIZE = 6
REPLY_TOKENS_PER_SENTENCE = 60
PREVIOUS_TURN_WAIT_S = 5.0
SHUTDOWN_CONSOLIDATE_S = 15.0

FALLBACK_LINE = "Perdona, ahora mismo no puedo pensar. Revisa que Ollama esté en marcha y vuelve a intentarlo."
FAILURE_LINE = "Perdona, algo ha fallado. ¿Lo intentamos otra vez?"
FORGET_ASK_LINE = "¿Seguro que quieres que lo olvide?"
FORGET_DONE_LINE = "Hecho, ya lo he olvidado."
FORGET_CANCELLED_LINE = "Vale, no borro nada."
VOICE_SAMPLE_LINE = "Hola, soy {name}. Así suena mi voz cuando hablamos."
QUIET_LINE = "Vale."
DEBATE_SENTENCES = 2
DEBATE_ROUNDS = 3
GREETING_LINE = "Hola, soy {name}. ¿En qué te ayudo?"

ECHO_LAG_S = 0.6
SPOT_ERROR_S = 0.4
BROWSER_STT_SPAN_S = 2.5

DOCS_TIMEOUT_S = 1.5
DOCS_MAX_CHARS = 1500
DOCS_SNIPPET_CHARS = 720

OPEN_MARK = ","
REACTION_FILLERS = ("Mmm…", "Bueno…", "A ver…", "Okey…", "Eh…", "Este…")
REACTION_DELAY_MS = 0
REACTION_CHANCE = 0.8
REACTION_SPEED = 0.85
REACTION_GAIN = 0.7
REACTION_HUM, REACTION_OKEY = "Mmm…", "Okey…"
GATE_TIMEOUT_S = 0.4


def memory_event(event: str, items: list[Memory], count: int | None = None) -> dict:
    return {"type": "memory", "event": event, "count": len(items) if count is None else count,
            "items": [m.to_dict() for m in items]}


def _ms_since(start: float) -> int:
    return round((time.monotonic() - start) * 1000)


def _ends_sentence(chunk: str) -> bool:
    text = EMOJI.sub("", chunk).rstrip().rstrip(CLOSERS)
    return bool(text) and text[-1] in TERMINATORS


async def _in_thread(lock: threading.Lock, fn: Callable, *args: Any) -> Any:
    def call() -> Any:
        with lock:
            return fn(*args)
    return await asyncio.to_thread(call)


def _accepts(tts: Any, keyword: str) -> bool:
    try:
        parameters = inspect.signature(tts.synthesize).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == keyword or p.kind is p.VAR_KEYWORD for p in parameters)


_shift_audio: Callable[[TTSAudio, float], TTSAudio] | None = None


def _pitch_shifter() -> Callable[[TTSAudio, float], TTSAudio] | None:
    global _shift_audio
    if _shift_audio is None:
        try:
            from .speech.pitch import shift_audio
        except Exception as exc:
            log.warning("voice pitch unavailable, the characters keep their natural pitch: %s", exc)
            return None
        _shift_audio = shift_audio
    return _shift_audio


_hum_module: Any = None


def _hum_kit() -> Any:
    global _hum_module
    if _hum_module is None:
        try:
            from .speech import hum
        except Exception as exc:
            log.warning("reaction fillers unavailable: %s", exc)
            return None
        _hum_module = hum
    return _hum_module


def _pitched(synthesize: Callable[[str], TTSAudio], semitones: float) -> Callable[[str], TTSAudio]:
    def run(text: str) -> TTSAudio:
        audio = synthesize(text)
        shift = _pitch_shifter()
        return shift(audio, semitones) if shift is not None else audio
    return run


@dataclass
class SwitchPlan:
    target: str
    previous: str
    reason: str
    utterance: str = ""
    silent: bool = False


@dataclass
class Chunk:
    text: str
    duration_s: float
    sent_at: float
    played: bool
    logged: bool
    last: bool
    persona: str = ""
    started_at: float | None = None
    ended_at: float | None = None
    reaction: bool = False


@dataclass
class ActiveTurn:
    id: str
    kind: str
    text: str
    person_id: str
    arrived_at: float
    persona_id: str = ""
    result: asyncio.Future | None = None
    switch: SwitchPlan | None = None
    wake_target: str | None = None
    utterance: str = ""
    prelude: str = ""
    exchange: bool = False
    answer_seq: int | None = None
    debate: bool = False
    voiced: bool = False
    accepted_at: float = 0.0
    task: asyncio.Task | None = None
    reaction_task: asyncio.Task | None = None
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    chunks: list[Chunk] = field(default_factory=list)
    drained: asyncio.Event = field(default_factory=asyncio.Event)
    metrics: dict[str, Any] = field(default_factory=dict)
    announced: bool = False
    text_handled: bool = False
    awaiting_playback: bool = False
    interrupted: bool = False
    finalizing: bool = False
    done_sent: bool = False
    tts_failed: bool = False
    error: str | None = None

    def spoken(self, *, logged_only: bool = False) -> str:
        return " ".join(c.text for c in self.chunks
                        if c.text and (c.played or not self.interrupted) and (c.logged or not logged_only))


@dataclass
class Debate:
    question: str
    memories: list[str]
    now: datetime
    lines: list[tuple[str, str | None, str]] = field(default_factory=list)


@dataclass
class Draft:
    source: Any
    id: str
    samples: int
    began: float
    arrived: float
    reply: Callable[[dict], Any] | None = None
    task: asyncio.Task | None = None
    gate: asyncio.Task | None = None
    cancelled: bool = False
    running: bool = False
    stt_ms: int | None = None
    done_at: float | None = None


@dataclass
class PendingForget:
    person_id: str
    utterance: str
    token: str


class SentenceQueue:

    def __init__(self, maxsize: int):
        self._items: deque[tuple[str, bool, str | None, dict | None, bool]] = deque()
        self._maxsize = maxsize
        self._closed = False
        self._changed = asyncio.Condition()

    async def put(self, text: str, logged: bool = True, persona: str | None = None,
                  event: dict | None = None, open: bool = False) -> None:
        async with self._changed:
            await self._changed.wait_for(lambda: len(self._items) < self._maxsize)
            self._items.append((text, logged, persona, event, open))
            self._changed.notify_all()

    async def close(self) -> None:
        async with self._changed:
            self._closed = True
            self._changed.notify_all()

    async def get(self) -> tuple[str, bool, str | None, dict | None, bool] | None:
        async with self._changed:
            await self._changed.wait_for(lambda: self._items or self._closed)
            if not self._items:
                return None
            item = self._items.popleft()
            self._changed.notify_all()
            return item

    @property
    def exhausted(self) -> bool:
        return self._closed and not self._items


class Session:
    def __init__(self, cfg: Config, hub: Hub, llm: Any, memory: MemoryStore, *,
                 stt: STT | None = None, tts: TTS | None = None, avatars_dir: Path | None = None,
                 characters_dir: Path | None = None):
        self.cfg = cfg
        self.hub = hub
        self.llm = llm
        self.memory = memory
        self.stt = stt
        self.tts = tts
        self.state = IDLE
        self.person: Person = memory.guest()
        self.avatars_dir = avatars_dir
        self.characters_dir = characters_dir
        self.personas = Registry(cfg.section("personas"), avatars_dir, characters_dir)
        self._configured_active = str(cfg.get("personas.active") or "")
        self._histories: dict[str, list[Turn]] = {}
        self._mood: dict[str, str] = {}
        self._relations: dict[tuple[str, str], Relation] = {}
        self._voice_support: tuple[Any, bool, bool] | None = None
        self._prime_target: str | None = None
        self._awake = False
        self._by_name = self._listen_by_name()
        self._attention_timer: asyncio.TimerHandle | None = None
        self._control = asyncio.Lock()
        self._stt_lock = threading.Lock()
        self._tts_lock = threading.Lock()
        self._turn: ActiveTurn | None = None
        self._turn_ids = itertools.count(1)
        self._unlogged_ids = itertools.count(1)
        self._transcriptions = 0
        self._echo: deque[str] = deque(maxlen=12)
        self._speaking_ended_at = -math.inf
        self._pending_forget: PendingForget | None = None
        self._dirty: set[str] = set()
        self._idle_task: asyncio.Task | None = None
        self._prime_task: asyncio.Task | None = None
        self._listen_timer: asyncio.TimerHandle | None = None
        self._background: set[asyncio.Task] = set()
        self._closing = False
        self._looks: dict[str, asyncio.Future] = {}
        self._look_ids = itertools.count(1)
        self._last_filler: str | None = None
        self.style_gender: str | None = None
        self.style_language = "es"
        self._styles: dict[tuple, Persona] = {}
        self._ram_ids = itertools.count(1)
        start_mode = str(cfg.get("personas.start_mode") or SOLO).strip().lower()
        self.layout = TRIO if start_mode == TRIO and self._trio_allowed() else SOLO
        self._stances: dict[str, str | None] = {}
        self._debate: Debate | None = None
        self.knowledge: Any = None
        self.voice_gate: Any = None
        self.verticals: Any = None
        self._random = random.Random()
        self._reactions: dict[tuple, TTSAudio] = {}
        self._reactions_tts: Any = None
        self._reaction_warm: asyncio.Task | None = None
        self._reaction_again = False
        self._last_reaction: str | None = None
        self._no_hum: set[tuple] = set()
        self._hum_unheard: set[tuple] = set()
        self._draft: Draft | None = None
        self._draft_stt: asyncio.Task | None = None


    def _remembers(self) -> bool:
        return bool(self.cfg.get("memory.enabled", False))

    @property
    def remembers(self) -> bool:
        return self._remembers()

    def _personality(self) -> bool:
        return bool(self.cfg.get("personas.personality", False))

    def _trio_allowed(self) -> bool:
        return bool(self.cfg.get("personas.trio", False)) and len(self.personas) >= 2

    def _stop_word_only(self) -> bool:
        return bool(self.cfg.get("audio.stop_word_only", True))


    def start(self) -> None:
        self._histories = {}
        self._history = self._restore(self.person.id)

    async def stop(self) -> None:
        async with self._control:
            self._closing = True
            self._cancel_listen_timeout()
            self._cancel_attention()
            turn = self._turn
            await self._interrupt(None)
            others = [t for t in (self._idle_task, self._prime_task, *self._background) if t and not t.done()]
            for task in others:
                task.cancel()
        pending = others + ([turn.task] if turn and turn.task and not turn.task.done() else [])
        if pending:
            await asyncio.wait(pending, timeout=PREVIOUS_TURN_WAIT_S)
        if self._dirty and self._remembers():
            try:
                await asyncio.wait_for(self._consolidate_dirty(), SHUTDOWN_CONSOLIDATE_S)
            except TimeoutError:
                log.warning("consolidation on shutdown cut short after %.0f s", SHUTDOWN_CONSOLIDATE_S)

    async def use_memory(self, store: MemoryStore) -> None:
        async with self._control:
            await self._end_turn_before_switch()
            self.memory = store
            self._dirty.clear()
            await self._switch_person(store.guest())

    def schedule_prime(self, persona_id: str | None = None, *, fresh: bool = False) -> asyncio.Task:
        target = persona_id or (COUNCIL if self.layout == TRIO else self.personas.active_id)
        running = self._prime_task is not None and not self._prime_task.done()
        if running and self._prime_target == target and not fresh:
            return self._prime_task
        self._prime_task = self._spawn(self._prime(target, self._prime_task if running else None))
        self._prime_target = target
        return self._prime_task

    async def prime(self) -> bool:
        task = self.schedule_prime()
        await asyncio.wait({task})
        return not task.cancelled() and task.exception() is None and bool(task.result())


    @property
    def awake(self) -> bool:
        return self._awake or not self._listen_by_name()

    def personas_view(self) -> list[dict]:
        if not self._personality():
            return [{**self.personas.public(p), "relation": None} for p in self.personas]
        now = datetime.now()
        return [{**self.personas.public(p), "relation": characters.relation_summary(
                    self._relation(self.person.id, p.id), now)} for p in self.personas]

    def layout_view(self) -> dict:
        return {"type": "layout", "mode": self.layout, "focus": self.personas.active_id}

    def stances_view(self) -> dict[str, str | None]:
        return dict(self._stances)

    async def set_persona(self, persona_id: str, *, reason: str = "panel", silent: bool = False) -> dict:
        async with self._control:
            self._touch()
            target = self.personas.get(str(persona_id))
            if target is None:
                raise KeyError(persona_id)
            if self.layout == TRIO:
                await self._end_turn_before_switch()
                await self._focus(target.id, reason)
                self.schedule_prime()
            elif target.id == self.personas.active_id:
                await self._broadcast_persona(target.id, reason)
            elif silent:
                await self._end_turn_before_switch()
                previous = self.personas.active
                if target.id != previous.id:
                    if self._personality():
                        self._record_left(previous, target.id)
                    await self._activate_persona(target.id, previous.id, reason)
                    self.schedule_prime()
            else:
                await self._start_turn("switch", target.id, arrived=time.monotonic())
            return self.personas.public(target)

    async def reload_personas(self) -> None:
        async with self._control:
            before, before_id = self.personas.public(), self.personas.active_id
            registry = Registry(self.cfg.section("personas"), self.avatars_dir, self.characters_dir)
            configured = str(self.cfg.get("personas.active") or "")
            if configured == self._configured_active and registry.get(before_id) is not None:
                registry.active_id = before_id
            self._configured_active = configured
            self.personas = registry
            for persona_id in [p for p in self._histories if registry.get(p) is None]:
                del self._histories[persona_id]
            for persona_id in [p for p in self._mood if registry.get(p) is None]:
                del self._mood[persona_id]
            if self.layout == TRIO and not self._trio_allowed():
                self.layout = SOLO
                await self.hub.broadcast(self.layout_view())
            if registry.active_id != before_id:
                await self._end_turn_before_switch()
                if self.cfg.get("personas.active") != registry.active_id:
                    self._persist_active(registry.active_id)
                await self._broadcast_persona(before_id, "panel")
            elif registry.public() != before:
                await self._broadcast_persona(before_id, "panel")
            if self._turn is None:
                self.schedule_prime()

    async def preload_voices(self) -> None:
        tts = self.tts
        preload = getattr(tts, "preload", None)
        if preload is None:
            return
        voices = list(dict.fromkeys(p.voice for p in self.personas if p.voice))
        started = time.monotonic()
        try:
            ready = await _in_thread(self._tts_lock, preload, voices)
        except Exception as exc:
            log.warning("could not preload the voices %s: %s", voices, exc)
            return
        log.info("voices ready in %d ms: %s", _ms_since(started), ready)
        self.schedule_reactions()

    async def apply_listen_mode(self) -> None:
        self.schedule_reactions()
        async with self._control:
            by_name = self._listen_by_name()
            if by_name == self._by_name:
                return
            self._by_name = by_name
            self._awake = False
            self._cancel_attention()
            await self._announce_attention()


    async def on_vad(self, speaking: bool) -> None:
        async with self._control:
            self._touch()
            if not speaking:
                if self.state == LISTENING:
                    self._arm_listen_timeout(LISTEN_GRACE_S)
                return
            if self._turn is not None:
                if self._stop_word_only() or not self._voice_may_interrupt():
                    return
                await self._interrupt(LISTENING)
            elif self.state in (IDLE, LISTENING):
                await self._set_state(LISTENING)
            else:
                return
            self._arm_listen_timeout(float(self.cfg.get("audio.max_utterance_s", 30)) + LISTEN_GRACE_S)

    async def on_utterance(self, header: dict, payload: bytes, *, source: Any = None,
                           reply: Callable[[dict], Any] | None = None) -> None:
        arrived = time.monotonic()
        rate = int(header.get("sample_rate") or 16000)
        pcm = np.frombuffer(payload[: len(payload) - len(payload) % 2], dtype="<i2")
        if header.get("samples") not in (None, len(pcm)):
            log.debug("utterance %s announced %s samples, got %d", header.get("id"), header.get("samples"), len(pcm))
        if header.get("draft"):
            await self.on_draft(header, pcm, rate, arrived, source=source, reply=reply)
            return
        async with self._control:
            self._touch()
            self._cancel_listen_timeout()
            draft = self._take_draft(source, header.get("confirms"), len(pcm))
            if self._mic_muted():
                log.info("utterance ignored: half duplex while speaking")
                return
            began = draft.began if draft is not None else arrived - len(pcm) / max(rate, 1)
            ptt = header.get("reason") == "ptt"
            during = self._heard_during_reply(header.get("during_reply"), explicit=ptt)
            if during and not self._voice_may_interrupt():
                return
            stt = self.stt
            if stt is None:
                if not during:
                    await self._error("stt_failed",
                                      "No hay reconocimiento de voz cargado: usa el del navegador o escribe.")
                    await self._settle(LISTENING)
                return
            echo_window = self._in_echo_window(began)
            if self._turn is None and not during:
                await self._set_state(TRANSCRIBING)
            gate = None
            if not during and not ptt:
                gate = draft.gate if draft is not None else self._ask_gate(pcm, rate)
            self._transcriptions += 1
            self._spawn(self._transcribe(stt, pcm, rate, arrived, echo_window, self.awake,
                                         during=(began, arrived) if during else None, draft=draft, gate=gate))

    async def on_draft(self, header: dict, pcm: np.ndarray, rate: int, arrived: float, *, source: Any = None,
                       reply: Callable[[dict], Any] | None = None) -> None:
        draft_id = str(header.get("id") or "")
        async with self._control:
            current = self._draft
            if current is not None and current.source is source and current.id == draft_id:
                return
            stt = self.stt
            usable = (stt is not None and bool(draft_id) and self._turn is None and self._transcriptions == 0
                      and not self._mic_muted() and header.get("reason") != "ptt" and not header.get("during_reply")
                      and int(self.cfg.get("audio.early_pause_ms", 0) or 0) > 0)
            if not usable:
                if reply is not None and draft_id:
                    with contextlib.suppress(Exception):
                        await reply(self._endpoint_message(draft_id, None))
                return
            self._drop_draft()
            draft = Draft(source=source, id=draft_id, samples=len(pcm), began=arrived - len(pcm) / max(rate, 1),
                          arrived=arrived, reply=reply)
            draft.gate = self._ask_gate(pcm, rate)
            draft.task = self._spawn(self._draft_transcribe(draft, stt, pcm, rate, self._draft_stt))
            self._draft, self._draft_stt = draft, draft.task

    async def on_draft_cancel(self, draft_id: Any, *, source: Any = None) -> None:
        async with self._control:
            draft = self._draft
            if draft is not None and draft.source is source and draft.id == str(draft_id or ""):
                self._drop_draft()

    def forget_drafts(self, source: Any) -> None:
        if self._draft is not None and self._draft.source is source:
            self._drop_draft()

    def _drop_draft(self) -> None:
        draft, self._draft = self._draft, None
        if draft is None:
            return
        draft.cancelled = True
        if draft.task is not None and not draft.running:
            draft.task.cancel()
        if draft.gate is not None:
            draft.gate.cancel()

    def _take_draft(self, source: Any, draft_id: Any, samples: int) -> Draft | None:
        draft = self._draft
        if draft is None:
            return None
        if draft_id and draft.source is source and draft.id == str(draft_id) and draft.samples == samples:
            self._draft = None
            return draft
        if draft.source is source:
            self._drop_draft()
        return None

    async def _draft_transcribe(self, draft: Draft, stt: STT, pcm: np.ndarray, rate: int,
                                previous: asyncio.Task | None) -> tuple[str, str | None] | None:
        if previous is not None and not previous.done():
            await asyncio.wait({previous})
        if draft.cancelled:
            return None
        language = self._stt_language()
        started = time.monotonic()
        draft.running = True
        try:
            transcript = await _in_thread(self._stt_lock, stt.transcribe, pcm, rate,
                                          None if language == "auto" else language)
            result = ((transcript.text or "").strip(), None)
        except Exception as exc:
            log.exception("speech-to-text of a provisional utterance failed")
            result = ("", str(exc) or type(exc).__name__)
        finally:
            draft.running = False
        draft.stt_ms, draft.done_at = _ms_since(started), time.monotonic()
        async with self._control:
            reply = draft.reply if self._draft is draft else None
        if reply is not None:
            with contextlib.suppress(Exception):
                await reply(self._endpoint_message(draft.id, result[0]))
        return result

    def _endpoint_message(self, draft_id: str, text: str | None) -> dict:
        usual = int(self.cfg.get("audio.vad_silence_ms", 650) or 650)
        end = utterance_end(text or "", self._names())
        wait = {COMPLETE: self.cfg.get("audio.complete_silence_ms", 480),
                INCOMPLETE: self.cfg.get("audio.incomplete_silence_ms", 1200)}.get(end, usual)
        early = int(self.cfg.get("audio.early_pause_ms", 0) or 0)
        return {"type": "endpoint", "id": draft_id, "wait_ms": max(early, int(wait or usual)), "end": end}

    def _names(self) -> set[str]:
        names: set[str] = set()
        for persona in self.personas:
            names.update(words(persona.name))
            for alias in getattr(persona, "aliases", None) or ():
                names.update(words(str(alias)))
        return names

    def _ask_gate(self, pcm: np.ndarray, rate: int) -> asyncio.Task | None:
        gate = self.voice_gate
        if gate is None:
            return None
        return asyncio.create_task(self._gate_answer(gate, pcm, rate), name="voice-gate")

    @staticmethod
    async def _gate_answer(gate: Any, pcm: np.ndarray, rate: int) -> bool:
        started = time.monotonic()
        try:
            return bool(await asyncio.wait_for(gate.allows(pcm, rate), GATE_TIMEOUT_S))
        except TimeoutError:
            log.info("the voice gate took over %d ms: utterance let through", round(GATE_TIMEOUT_S * 1000))
        except Exception as exc:
            log.warning("the voice gate failed after %d ms, utterance let through: %s", _ms_since(started), exc)
        return True

    async def on_text(self, text: str, source: str = "panel", *, during_reply: bool = False) -> None:
        arrived = time.monotonic()
        text = text.strip()
        if not text:
            return
        async with self._control:
            self._touch()
            wake_target = None
            if source == "browser_stt":
                if self._mic_muted():
                    return
                if self._heard_during_reply(during_reply):
                    if self._voice_may_interrupt():
                        await self._stop_word_heard(text, arrived - BROWSER_STT_SPAN_S, arrived)
                    return
                if self._in_echo_window(arrived) and is_echo(text, " ".join(self._echo)):
                    log.info("dropped as echo: %r", text)
                    return
                admitted, wake_target = await self._admit(text, self.awake)
                if not admitted:
                    return
            else:
                await self._wake()
            await self._start_turn("chat", text, arrived=arrived, wake_target=wake_target,
                                   voiced=source == "browser_stt")

    async def chat(self, text: str) -> tuple[str, str, str | None]:
        result = asyncio.get_running_loop().create_future()
        async with self._control:
            self._touch()
            await self._wake()
            await self._start_turn("chat", text.strip(), arrived=time.monotonic(), result=result)
        return await result

    async def say(self, text: str) -> str:
        async with self._control:
            self._touch()
            turn = await self._start_turn("say", text.strip(), arrived=time.monotonic())
            return turn.id

    async def voice_sample(self, persona_id: str, voice: Any = None, pitch: Any = None,
                           speed: Any = None) -> TTSAudio | None:
        persona = self.personas.get(persona_id)
        if persona is None:
            raise KeyError(persona_id)
        tts = self.tts
        if tts is None:
            return None
        persona = persona.with_voice(voice, pitch, speed)
        line = speakable(VOICE_SAMPLE_LINE.format(name=persona.name))
        audio = await _in_thread(self._tts_lock, self._synthesis(tts, persona), line)
        self._echo.append(line)
        self._speaking_ended_at = max(self._speaking_ended_at, time.monotonic() + (audio.duration_s or 0.0))
        return audio

    async def interrupt(self, reason: str = "button") -> None:
        async with self._control:
            if reason == "barge_in" and (self._stop_word_only() or not self._voice_may_interrupt()):
                return
            if self._turn is not None:
                await self._interrupt(LISTENING if reason in ("barge_in", "ptt") else IDLE)

    def on_playback(self, message: dict) -> None:
        turn = self._turn
        if turn is None or message.get("turn") != turn.id:
            return
        event = message.get("event")
        if event == "drained":
            for chunk in turn.chunks:
                chunk.played = True
            if turn.done_sent:
                turn.drained.set()
        elif event in ("start", "end"):
            seq = message.get("seq")
            if isinstance(seq, int) and 0 <= seq < len(turn.chunks):
                chunk = turn.chunks[seq]
                chunk.played = True
                if event == "start":
                    chunk.started_at = chunk.started_at or time.monotonic()
                else:
                    chunk.ended_at = time.monotonic()

    def on_frame(self, header: dict, payload: bytes | None) -> None:
        future = self._looks.get(str(header.get("id") or ""))
        if future is not None and not future.done():
            future.set_result(Look.from_frame(header, payload))

    def on_camera_change(self) -> None:
        if self.hub.cameras():
            return
        for future in self._looks.values():
            if not future.done():
                future.set_result(Look(reason="no_camera"))

    async def on_disconnect(self, role: str) -> None:
        if role == "device":
            self.on_camera_change()
        if role != "device" or self.hub.count("device"):
            return
        async with self._control:
            if self._turn is not None:
                self._turn.drained.set()
            await self._settle(LISTENING)


    async def activate(self, person: Person) -> Person:
        async with self._control:
            if person.id == self.person.id:
                await self.hub.broadcast({"type": "person", "person": person.to_dict()})
                return person
            await self._end_turn_before_switch()
            await self._switch_person(person)
            self._arm_idle(0)
            self.schedule_prime()
            return person

    async def delete_person(self, person_id: str) -> None:
        async with self._control:
            active = person_id == self.person.id
            if active:
                await self._end_turn_before_switch()
            self._dirty.discard(person_id)
            self._cancel_idle()
            if self._pending_forget and self._pending_forget.person_id == person_id:
                self._pending_forget = None
            self.memory.delete_person(person_id)
            if active:
                await self._switch_person(self.memory.guest())
            self._arm_idle()

    async def apply_forget(self, person_id: str, result: ForgetResult) -> None:
        async with self._control:
            await self._apply_forget(person_id, result)

    def history(self, person_id: str, persona_id: str | None, *, before: datetime | None = None,
                limit: int = 50) -> dict:
        page = getattr(self.memory, "history", None)
        if page is None:
            raise NotImplementedError
        result = page(person_id, persona=persona_id, before=before, limit=limit)
        feelings = None
        if persona_id is not None:
            feelings = characters.relation_summary(self._relation(person_id, persona_id), datetime.now())
        return {**result, "feelings": feelings}

    async def clear_history(self, person_id: str, within: timedelta | None, persona_id: str | None, *,
                            dry_run: bool = False) -> dict:
        clear = getattr(self.memory, "clear", None)
        if clear is None:
            raise NotImplementedError
        if dry_run:
            result = clear(person_id, within=within, persona=persona_id, dry_run=True)
            return {**result, "turns": result["turns"] + self._pending_reply(person_id, persona_id)}
        async with self._control:
            active = person_id == self.person.id
            if active or (self._turn is not None and self._turn.person_id == person_id):
                await self._end_turn_before_switch()
            self._cancel_idle()
            result = clear(person_id, within=within, persona=persona_id)
            if within is None and persona_id is None:
                self._dirty.discard(person_id)
                if self._pending_forget and self._pending_forget.person_id == person_id:
                    self._pending_forget = None
            if active:
                await self._reload_after_clear(result)
            self._echo.clear()
            count = result["turns"] + result["memories"]
            if count or result["feelings_reset"] or result["person_deleted"]:
                await self.hub.broadcast({**memory_event("forgotten", [], count), "memories": result["memories"],
                                          "turns": result["turns"]})
                if active:
                    self.schedule_prime(fresh=True)
            self._arm_idle()
            return result

    def _pending_reply(self, person_id: str, persona_id: str | None) -> int:
        turn = self._turn
        if (turn is None or turn.person_id != person_id or turn.kind == "say" or not turn.announced
                or turn.finalizing or (persona_id is not None and turn.persona_id != persona_id)):
            return 0
        return int(any(c.text and c.played and c.logged for c in turn.chunks))

    async def _reload_after_clear(self, result: dict) -> None:
        if result["person_deleted"]:
            await self._switch_person(self.memory.guest())
            return
        self.person = self.memory.get_person(self.person.id) or self.person
        self._histories = {}
        for persona_id in set(result["feelings_reset"]) & set(self._mood):
            mood = characters.mood_emotion(self._relation(self.person.id, persona_id))
            if mood:
                self._mood[persona_id] = mood
            else:
                del self._mood[persona_id]
        if result["feelings_reset"]:
            await self._broadcast_persona(self.personas.active_id, "panel")

    async def consolidate_now(self, person_id: str) -> list[Memory]:
        self._cancel_idle()
        items = list(await self.memory.consolidate(person_id))
        self._dirty.discard(person_id)
        await self._announce_memories(items)
        self._prime_after_consolidation()
        return items


    async def _start_turn(self, kind: str, text: str, *, arrived: float, stt_ms: int | None = None,
                          result: asyncio.Future | None = None, wake_target: str | None = None,
                          voiced: bool = False) -> ActiveTurn:
        previous = self._turn
        if previous is not None:
            await self._interrupt(None)
            if kind == "chat" and previous.kind == "chat" and not previous.text_handled:
                text = f"{previous.text} {text}"
                wake_target = wake_target or previous.wake_target
        turn = ActiveTurn(id=f"t{next(self._turn_ids)}", kind=kind, text=text, person_id=self.person.id,
                          arrived_at=arrived, persona_id=self.personas.active_id, result=result,
                          wake_target=wake_target, voiced=voiced, accepted_at=time.monotonic())
        if stt_ms is not None:
            turn.metrics["stt_ms"] = stt_ms
        self._turn = turn
        turn.task = asyncio.create_task(self._run_turn(turn, previous.task if previous else None),
                                        name=f"turn-{turn.id}")
        turn.task.add_done_callback(lambda _: self._resolve(turn))
        return turn

    async def _interrupt(self, next_state: str | None) -> None:
        turn, self._turn = self._turn, None
        if turn is None:
            return
        if not turn.finalizing:
            turn.interrupted = True
            turn.task.cancel()
        if turn.announced:
            await self.hub.broadcast({"type": "interrupt", "turn": turn.id})
        if next_state is not None:
            await self._set_state(next_state)

    async def _end_turn_before_switch(self) -> None:
        turn = self._turn
        if turn is not None:
            await self._interrupt(IDLE)
            await asyncio.wait({turn.task}, timeout=PREVIOUS_TURN_WAIT_S)

    def _voice_may_interrupt(self) -> bool:
        return bool(self.cfg.get("audio.barge_in", True)) and not self._mic_muted() and self.awake

    def _mic_muted(self) -> bool:
        return bool(self.cfg.get("audio.half_duplex", False)) and self.state == SPEAKING

    def _in_echo_window(self, began: float) -> bool:
        return self.state == SPEAKING or began <= self._speaking_ended_at + ECHO_WINDOW_S

    def _heard_during_reply(self, flagged: Any, *, explicit: bool = False) -> bool:
        if explicit or not self._stop_word_only():
            return False
        return bool(flagged) or self._turn is not None

    async def _stop_word_heard(self, text: str, began: float, ended: float) -> None:
        turn = self._turn
        if not is_stop_word(text):
            log.debug("dropped speech heard during a reply")
            return
        if turn is None or turn.arrived_at > ended:
            return
        if self._own_stop_word(turn, began, ended):
            log.info("turn %s: a «no» heard just as the character said one, taken for its echo", turn.id)
            return
        log.info("turn %s: stopped by a spoken «no»", turn.id)
        turn.metrics["stopped_by"] = "stop_word"
        await self._interrupt(IDLE)

    @staticmethod
    def _own_stop_word(turn: ActiveTurn, began: float, ended: float) -> bool:
        for chunk in turn.chunks:
            if chunk.started_at is None or not chunk.text:
                continue
            span = (chunk.ended_at - chunk.started_at) if chunk.ended_at is not None else chunk.duration_s
            for spot in stop_word_spots(chunk.text):
                said = chunk.started_at + spot * max(span, 0.0)
                if said - SPOT_ERROR_S <= ended and said + ECHO_LAG_S + SPOT_ERROR_S >= began:
                    return True
        return False

    async def _transcribe(self, stt: STT, pcm: np.ndarray, rate: int, arrived: float, echo_window: bool,
                          awake: bool = True, *, during: tuple[float, float] | None = None, draft: Draft | None = None,
                          gate: asyncio.Task | None = None) -> None:
        result = None
        if draft is not None and draft.task is not None:
            try:
                result = await asyncio.shield(draft.task)
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
        early: dict[str, int] = {}
        if result is not None:
            text, error = result
            early = {"draft_stt_ms": draft.stt_ms or 0, "draft_ready_ms": round((arrived - draft.done_at) * 1000)}
        else:
            language = self._stt_language()
            try:
                transcript = await _in_thread(self._stt_lock, stt.transcribe, pcm, rate,
                                              None if language == "auto" else language)
                text, error = (transcript.text or "").strip(), None
            except Exception as exc:
                log.exception("speech-to-text failed")
                text, error = "", str(exc) or type(exc).__name__
        allowed = True if gate is None or gate.cancelled() else await gate
        async with self._control:
            self._transcriptions -= 1
            if during is not None:
                if self._voice_may_interrupt():
                    await self._stop_word_heard(text, *during)
                await self._settle(TRANSCRIBING)
                return
            if error is not None:
                await self._error("stt_failed", f"No pude transcribir el audio: {error}")
            if not text:
                await self._settle(TRANSCRIBING)
                return
            if echo_window and is_echo(text, " ".join(self._echo)):
                log.info("dropped as echo: %r", text)
                await self._settle(TRANSCRIBING)
                return
            if not allowed:
                log.info("dropped by the voice gate: another voice")
                await self.hub.broadcast({"type": "ignored", "reason": "other_voice"})
                await self._settle(TRANSCRIBING)
                return
            admitted, wake_target = await self._admit(text, awake)
            if not admitted:
                await self._settle(TRANSCRIBING)
                return
            turn = await self._start_turn("chat", text, arrived=arrived, stt_ms=_ms_since(arrived),
                                          wake_target=wake_target, voiced=True)
            turn.metrics.update(early)

    async def _admit(self, text: str, awake_when_heard: bool) -> tuple[bool, str | None]:
        if awake_when_heard or self.awake:
            if self._listen_by_name():
                await self._wake()
            return True, None
        woke, target = characters.wake_check(text, self.personas, self.personas.active_id)
        if not woke:
            log.info("asleep: dropped an utterance that names no character")
            return False, None
        await self._wake()
        return True, target

    async def _settle(self, state: str) -> None:
        if self.state == state and self._turn is None and self._transcriptions == 0:
            await self._set_state(IDLE)
        self._arm_idle()

    def _arm_listen_timeout(self, delay: float) -> None:
        self._cancel_listen_timeout()
        self._listen_timer = asyncio.get_running_loop().call_later(
            delay, lambda: self._spawn(self._listen_expired()))

    def _cancel_listen_timeout(self) -> None:
        if self._listen_timer is not None:
            self._listen_timer.cancel()
            self._listen_timer = None

    async def _listen_expired(self) -> None:
        async with self._control:
            self._listen_timer = None
            await self._settle(LISTENING)


    async def _run_turn(self, turn: ActiveTurn, previous: asyncio.Task | None) -> None:
        try:
            if previous is not None:
                await asyncio.wait({previous}, timeout=PREVIOUS_TURN_WAIT_S)
            if turn.kind != "greet":
                turn.persona_id = self.personas.active_id
            if turn.kind == "chat":
                if self.verticals is not None and self.verticals.notice(turn.text):
                    turn.metrics["lot"] = self.verticals.focus()
                await self._sync_vertical()
            turn.announced = True
            await self._turn_state(turn, THINKING)
            if turn.kind == "say":
                await self._speak_lines(turn, turn.text, logged=False)
            elif turn.kind == "switch":
                if turn.text != turn.persona_id and self.personas.get(turn.text) is not None:
                    if self._personality():
                        await self._leave(turn, turn.text, utterance="", reason="panel")
                    else:
                        await self._switch_now(turn, turn.text, "panel")
            elif turn.kind == "greet":
                await self._greet(turn)
            else:
                await self.hub.broadcast({"type": "transcript", "turn": turn.id, "role": "user", "text": turn.text,
                                          "elapsed_ms": turn.metrics.get("stt_ms") or 0})
                if not await self._gates(turn):
                    await self._converse(turn)
            await self._send_done(turn)
            await self._await_playback(turn)
        except Exception as exc:
            log.exception("turn %s failed", turn.id)
            turn.error = str(exc) or type(exc).__name__
            await self._error("internal", f"Algo ha fallado en este turno: {turn.error}")
            if all(c.reaction for c in turn.chunks):
                with contextlib.suppress(Exception):
                    await self._speak_lines(turn, FAILURE_LINE, logged=False)
            else:
                with contextlib.suppress(Exception):
                    await self._close_chunks(turn)
        finally:
            await self._finalize(turn)

    async def _gates(self, turn: ActiveTurn) -> bool:
        if self._remembers() and await self._memory_gates(turn):
            return True
        if await self._style_gate(turn):
            return True
        if await self._mode_gate(turn):
            return True
        if await self._lots_gate(turn):
            return True
        handled = await self._cast_gates(turn)
        if handled is not None:
            return handled
        target = self._switch_target(turn)
        if target is None and self.verticals is not None and not characters.mentions(turn.text, self.personas):
            target = self.verticals.handoff_target(turn.text, turn.persona_id)
            if target is not None and self.personas.get(target) is not None and not self._personality():
                turn.metrics["handoff"] = target
                return await self._switch_now(turn, target, "handoff")
            target = None
        if target is not None:
            if self._personality():
                await self._leave(turn, target, utterance=turn.text, reason="voice")
                return True
            return await self._switch_now(turn, target, "voice")
        return False

    async def _memory_gates(self, turn: ActiveTurn) -> bool:
        memory, text = self.memory, turn.text
        pending, self._pending_forget = self._pending_forget, None
        if pending is not None and pending.person_id == self.person.id:
            answer = parse_confirmation(text)
            if answer is not None:
                turn.text_handled = True
                if answer:
                    result = await memory.forget(pending.person_id, pending.utterance, confirm_token=pending.token)
                    await self._apply_forget(pending.person_id, result)
                    await self._speak_lines(turn, result.spoken_reply or FORGET_DONE_LINE, logged=False)
                else:
                    await self._speak_lines(turn, FORGET_CANCELLED_LINE, logged=False)
                return True
        if memory.is_forget_request(text):
            result = await memory.forget(self.person.id, text)
            if result.handled:
                turn.text_handled = True
                if result.needs_confirmation and result.confirm_token:
                    self._pending_forget = PendingForget(self.person.id, text, result.confirm_token)
                    await self._speak_lines(turn, result.spoken_reply or FORGET_ASK_LINE, logged=False)
                else:
                    await self._apply_forget(self.person.id, result)
                    await self._speak_lines(turn, result.spoken_reply or FORGET_DONE_LINE, logged=False)
                return True
        name = memory.detect_identity(text)
        if name:
            await self._take_identity(turn, name)
        return False

    def _switch_target(self, turn: ActiveTurn) -> str | None:
        if len(self.personas) < 2:
            return None
        target = (turn.wake_target or characters.detect_switch(turn.text, self.personas, turn.persona_id)
                  or characters.addressed(turn.text, self.personas))
        return target if target != turn.persona_id and self.personas.get(target) is not None else None

    async def _leave(self, turn: ActiveTurn, target_id: str, *, utterance: str, reason: str) -> None:
        outgoing, incoming, person = self._persona(turn.persona_id), self.personas.get(target_id), self.person
        if utterance:
            user_turn = await self._log(person.id, "user", utterance, outgoing.id)
            turn.text_handled = True
            self._thread(outgoing.id).append(user_turn)
            self._mark_dirty(person.id)
        relation = self._record_left(outgoing, incoming.id)
        turn.switch = SwitchPlan(incoming.id, outgoing.id, reason, utterance)
        turn.metrics["switch_from"] = outgoing.id
        self.schedule_prime(incoming.id)
        line = characters.farewell(outgoing, relation, incoming.name, "" if person.is_guest else person.name)
        await self._speak_lines(turn, line, logged=True, emotion=characters.farewell_emotion(relation))

    async def _switch_now(self, turn: ActiveTurn, target_id: str, reason: str) -> bool:
        previous = turn.persona_id
        await self._activate_persona(target_id, previous, reason)
        turn.persona_id = target_id
        turn.metrics.update(switch_from=previous, switch_ms=_ms_since(turn.arrived_at))
        if reason == "handoff" or (reason == "voice" and characters.carries_request(turn.text, self.personas)):
            return False
        line = ((self.verticals.greeting(target_id) if self.verticals is not None else None)
                or GREETING_LINE.format(name=self._persona(target_id).name))
        if reason == "voice":
            await self._log_request(turn, target_id, turn.text)
            await self._speak_lines(turn, line, logged=True)
        else:
            await self._speak_lines(turn, line, logged=False)
        return True

    async def _sync_vertical(self) -> None:
        message = self.verticals.check() if self.verticals is not None else None
        if message is not None:
            await self.hub.broadcast(message)

    async def _mode_gate(self, turn: ActiveTurn) -> bool:
        if self.verticals is None:
            return False
        target = self.verticals.spoken_request(turn.text, self._names())
        if target is None:
            return False
        turn.text_handled = True
        if target != self.verticals.active_id():
            self.cfg.patch({"vertical": {"active": target}})
            log.info("mode: %s (voice)", target)
        await self._sync_vertical()
        turn.metrics["vertical"] = target
        await self._speak_lines(turn, self.verticals.switch_line(target), logged=False)
        return True

    async def _lots_gate(self, turn: ActiveTurn) -> bool:
        if self.verticals is None or self.verticals.active_id() == "normal" or self.style_language != "es":
            return False
        line = self.verticals.lots_reply(turn.text)
        if not line:
            return False
        turn.metrics["lots_reply"] = True
        await self._log_request(turn, turn.persona_id, turn.text)
        await self._speak_lines(turn, line, logged=True)
        self.schedule_prime(fresh=True)
        return True

    async def _greet(self, turn: ActiveTurn) -> None:
        persona = self._persona(turn.persona_id)
        request = Turn(id=f"unlogged-{next(self._unlogged_ids)}", ts=datetime.now().isoformat(timespec="seconds"),
                       role="user", text=turn.text, persona=persona.id)
        self._thread(persona.id).append(request)
        turn.text_handled = True
        turn.exchange = True
        memories = await self._recall(turn, turn.utterance) if turn.utterance else []
        await self._generate(turn, self._messages(persona, memories), persona_id=persona.id)

    async def _take_identity(self, turn: ActiveTurn, name: str) -> None:
        memory = self.memory
        person = memory.get_or_create_person(name)
        current = self.person
        if person.id == current.id:
            return
        if current.is_guest:
            memory.adopt_guest(person.id)
            if current.id in self._dirty:
                self._dirty.discard(current.id)
                self._dirty.add(person.id)
            person = memory.get_person(person.id) or person
        await self._switch_person(person)
        turn.person_id = person.id

    async def _converse(self, turn: ActiveTurn) -> None:
        if self._wants_look(turn.text):
            await self._look_and_answer(turn)
            return
        person, persona = self.person, self._persona(turn.persona_id)
        user_turn = await self._log(person.id, "user", turn.text, persona.id)
        turn.text_handled = True
        self._thread(persona.id).append(user_turn)
        self._mark_dirty(person.id)
        turn.exchange = True
        self._arm_reaction(turn, persona)
        memories = await self._recall(turn, turn.text)
        documents = await self._documents(turn, turn.text)
        blind = seeing.is_visual_request(turn.text)
        await self._generate(turn, self._messages(persona, memories, blind=blind, documents=documents),
                             persona_id=persona.id)


    async def _cast_gates(self, turn: ActiveTurn) -> bool | None:
        if not self._trio_allowed():
            return None
        text = turn.text
        if characters.detect_trio(text):
            turn.text_handled = True
            if self.layout != TRIO:
                self.layout = TRIO
                await self.hub.broadcast(self.layout_view())
            if characters.trio_question(text):
                await self._debate_turn(turn, text)
            return True
        if self.layout != TRIO:
            return None
        command = characters.detect_command(text)
        if command == "quiet":
            turn.text_handled = True
            await self._speak_lines(turn, QUIET_LINE, logged=False)
            return True
        if command == "quick" and (self._debate is not None or len(text.split()) > 6):
            turn.text_handled = True
            await self._quick_answer(turn, text)
            return True
        target = (turn.wake_target or characters.addressed(text, self.personas)
                  or characters.detect_switch(text, self.personas, None))
        if target is not None and self.personas.get(target) is not None:
            await self._focus(target, "voice")
            turn.persona_id = target
            return False
        await self._debate_turn(turn, text)
        return True

    async def _focus(self, target_id: str, reason: str) -> None:
        previous = self.personas.active_id
        self.layout = SOLO
        if target_id != previous:
            self.personas.active_id = target_id
            self._persist_active(target_id)
            log.info("character: %s -> %s (%s, from the three)", previous, target_id, reason)
        await self.hub.broadcast(self.layout_view())
        await self._broadcast_persona(previous, reason)

    async def _set_stance(self, persona_id: str, value: str | None) -> None:
        self._stances[persona_id] = value
        await self.hub.broadcast({"type": "stance", "persona": persona_id, "value": value})

    async def _clear_stances(self) -> None:
        for persona in self.personas:
            if self._stances.get(persona.id) is not None or persona.id not in self._stances:
                await self._set_stance(persona.id, None)

    def _cast(self) -> list[Persona]:
        return list(self.personas)

    def _council_system(self) -> str:
        try:
            profile = list(self.memory.core_profile(self.person.id))
        except Exception:
            log.exception("could not read the core profile")
            profile = []
        return prompts.council_prompt(self._cast(), self.person, profile)

    async def _debate_turn(self, turn: ActiveTurn, question: str) -> None:
        cast = self._cast()
        user_turn = await self._log(self.person.id, "user", question, cast[0].id)
        turn.text_handled = True
        for persona in cast:
            self._thread(persona.id).append(user_turn)
        self._mark_dirty(self.person.id)
        turn.debate = True
        await self._clear_stances()
        memories = await self._recall(turn, question)
        debate = self._debate = Debate(question, memories, datetime.now())
        await self._council(turn, lambda queue: self._debate_loop(turn, debate, cast, queue))

    async def _quick_answer(self, turn: ActiveTurn, text: str) -> None:
        cast = self._cast()
        debate = self._debate
        if debate is None or len(text.split()) > 6:
            user_turn = await self._log(self.person.id, "user", text, cast[0].id)
            for persona in cast:
                self._thread(persona.id).append(user_turn)
            self._mark_dirty(self.person.id)
            await self._clear_stances()
            debate = self._debate = Debate(text, await self._recall(turn, text), datetime.now())
        turn.debate = True
        speaker = self._persona(turn.persona_id) if turn.persona_id else cast[0]

        async def answer(queue: SentenceQueue) -> None:
            await self._debate_line(turn, debate, speaker, queue, prompts.quick_instruction(speaker), stance=False)
        await self._council(turn, answer)

    async def _council(self, turn: ActiveTurn, producer: Callable[[SentenceQueue], Any]) -> None:
        if self._prime_task is not None and not self._prime_task.done():
            await asyncio.wait({self._prime_task})
        queue = SentenceQueue(TTS_QUEUE_SIZE)

        async def produce() -> None:
            try:
                await producer(queue)
            finally:
                await queue.close()
        async with asyncio.TaskGroup() as group:
            group.create_task(produce())
            group.create_task(self._speak_queue(turn, queue))

    async def _debate_loop(self, turn: ActiveTurn, debate: Debate, cast: list[Persona], queue: SentenceQueue) -> None:
        rounds = max(1, int(self.cfg.get("personas.debate_rounds", DEBATE_ROUNDS) or DEBATE_ROUNDS))
        latest: dict[str, str | None] = {}
        spoken = 0
        for _ in range(rounds):
            for speaker in cast:
                stance = await self._debate_line(turn, debate, speaker, queue, prompts.turn_instruction(speaker))
                if stance is False:
                    return
                latest[speaker.id] = stance
                spoken += 1
                values = set(latest.values())
                if len(latest) == len(cast) and len(values) == 1 and values <= {"agree", "disagree"}:
                    closer = cast[spoken % len(cast)]
                    turn.metrics["debate_end"] = "agreement"
                    await self._debate_line(turn, debate, closer, queue,
                                            prompts.consensus_instruction(closer, values.pop()), stance=False)
                    return
        closer = cast[spoken % len(cast)]
        turn.metrics["debate_end"] = "rounds"
        await queue.put(prompts.closing_line(cast, latest), persona=closer.id)

    async def _debate_line(self, turn: ActiveTurn, debate: Debate, speaker: Persona, queue: SentenceQueue,
                           instruction: str, *, stance: bool = True) -> str | None | bool:
        names = {p.id: p.name for p in self.personas}
        lines = [(names.get(pid, pid), value, said) for pid, value, said in debate.lines]
        messages = prompts.council_messages(self._council_system(), self.person, debate.question, debate.memories,
                                            debate.now, lines, instruction)
        splitter = SentenceSplitter(early_flush_chars=EARLY_FLUSH_CHARS)
        tags = prompts.StanceFilter()
        sentences: list[str] = []
        started = time.monotonic()
        first_token_ms: int | None = None
        announced = False

        async def put(sentence: str) -> None:
            nonlocal announced
            sentence = prompts.strip_tags(sentence)
            if not sentence or len(sentences) >= DEBATE_SENTENCES:
                return
            event = None
            if not announced and stance:
                event = {"type": "stance", "persona": speaker.id, "value": tags.stance}
            announced = True
            sentences.append(sentence)
            await queue.put(sentence, persona=speaker.id, event=event)

        try:
            stream = self.llm.chat_stream(messages, role="chat", stop=list(prompts.STOP_SEQUENCES),
                                          num_predict=REPLY_TOKENS_PER_SENTENCE * DEBATE_SENTENCES + 10)
            async with contextlib.aclosing(stream):
                async for piece in stream:
                    if first_token_ms is None:
                        first_token_ms = _ms_since(started)
                    visible = tags.feed(piece)
                    if visible:
                        await self.hub.broadcast({"type": "assistant_delta", "turn": turn.id, "text": visible,
                                                  "persona": speaker.id})
                    for sentence in splitter.feed(visible):
                        await put(sentence)
                    if len(sentences) >= DEBATE_SENTENCES:
                        break
            rest = tags.flush()
            for sentence in [*splitter.feed(rest), *splitter.flush()] if rest else splitter.flush():
                await put(sentence)
        except LLMError as exc:
            log.warning("turn %s: %s", turn.id, exc)
            turn.error = str(exc)
            await self._error("ollama_down", str(exc))
            for sentence in split_sentences(FALLBACK_LINE):
                await queue.put(sentence, logged=False, persona=speaker.id)
            return False
        stats = dict(self.llm.last_stats or {})
        turn.metrics.setdefault("debate", []).append({
            "persona": speaker.id, "stance": tags.stance, "llm_first_token_ms": first_token_ms,
            "llm_ms": _ms_since(started), "prompt_tokens": stats.get("prompt_tokens"),
            "prompt_ms": stats.get("prompt_ms")})
        text = " ".join(sentences)
        if text:
            debate.lines.append((speaker.id, tags.stance if stance else None, text))
        return tags.stance


    def _wants_look(self, text: str) -> bool:
        return (bool(self.cfg.get("vision.enabled", False)) and bool(self.hub.cameras())
                and seeing.is_visual_request(text))

    async def _look_and_answer(self, turn: ActiveTurn) -> None:
        persona = self._persona(turn.persona_id)
        turn.exchange = True
        turn.metrics["looked"] = True
        try:
            model = await self._vision_model()
        except LLMError as exc:
            log.info("turn %s: cannot look: %s", turn.id, exc)
            await self._log_request(turn, persona.id, turn.text)
            await self._speak_lines(turn, seeing.NO_MODEL_LINE, logged=True)
            return
        turn.metrics["vision_model"] = model
        look = asyncio.create_task(self._request_frame(turn))
        try:
            filler = seeing.pick_filler(self.cfg.get("vision.fillers"), self._last_filler)
            self._last_filler = filler
            await self._speak(turn, filler, logged=False, is_last=lambda: False)
            turn.metrics["filler_ms"] = turn.metrics.get("to_first_audio_ms")
            await self._turn_state(turn, THINKING)
            memories = await self._recall(turn, turn.text)
            frame = await look
        finally:
            look.cancel()
        await self._log_request(turn, persona.id, f"{turn.text} {seeing.LOOKED_NOTE}" if frame.ok else turn.text)
        turn.answer_seq = len(turn.chunks)
        if not frame.ok:
            log.info("turn %s: no frame (%s)", turn.id, frame.reason)
            await self._speak_lines(turn, seeing.NO_FRAME_LINES.get(frame.reason, seeing.NO_FRAME_LINE), logged=True)
            return
        turn.metrics.update(frame_bytes=len(frame.data), frame_size=frame.size)
        messages = self._messages(persona, memories, images=[frame.base64()])
        frame = look = None
        await self._generate(turn, messages, role="vision", model=model)

    async def _vision_model(self) -> str:
        resolve = getattr(self.llm, "resolve", None)
        if resolve is None:
            raise LLMError("Este cliente del modelo no sabe elegir un modelo con visión.")
        return await resolve("vision")

    async def _log_request(self, turn: ActiveTurn, persona_id: str, text: str) -> None:
        user_turn = await self._log(self.person.id, "user", text, persona_id)
        turn.text_handled = True
        self._thread(persona_id).append(user_turn)
        self._mark_dirty(self.person.id)

    async def _request_frame(self, turn: ActiveTurn) -> Look:
        started = time.monotonic()
        look_id = f"k{next(self._look_ids)}"
        future = asyncio.get_running_loop().create_future()
        self._looks[look_id] = future
        message = {"type": "look", "id": look_id, "max_side": int(self.cfg.get("vision.max_side", 512) or 512),
                   "jpeg_quality": float(self.cfg.get("vision.jpeg_quality", 0.8) or 0.8)}
        try:
            sent = await asyncio.gather(*(self.hub.send(conn, message) for conn in self.hub.cameras()))
            if not any(sent):
                return Look(reason="no_camera")
            try:
                return await asyncio.wait_for(asyncio.shield(future), seeing.LOOK_TIMEOUT_S)
            except TimeoutError:
                return Look(reason="timeout")
        finally:
            self._looks.pop(look_id, None)
            if not future.done():
                future.cancel()
            turn.metrics["look_ms"] = _ms_since(started)

    async def _recall(self, turn: ActiveTurn, query: str) -> list[str]:
        if not self._remembers():
            return []
        started = time.monotonic()
        try:
            memories = list(await self.memory.recall(self.person.id, query, k=int(self.cfg.get("memory.recall_k", 6))))
        except Exception as exc:
            log.warning("recall failed: %s", exc)
            memories = []
        turn.metrics["recall_ms"] = _ms_since(started)
        return memories

    def _has_documents(self) -> bool:
        knowledge = self.knowledge
        if knowledge is None:
            return False
        try:
            return bool(knowledge.has_documents())
        except Exception as exc:
            log.warning("the knowledge base could not say whether it has documents: %s", exc)
            return False

    async def _documents(self, turn: ActiveTurn, query: str) -> list[str]:
        if not query.strip() or not self._has_documents():
            return []
        started = time.monotonic()
        try:
            found = await asyncio.wait_for(self.knowledge.search(query), DOCS_TIMEOUT_S)
        except TimeoutError:
            log.info("turn %s: the document search took over %.1f s, answering without it", turn.id, DOCS_TIMEOUT_S)
            found = []
        except Exception as exc:
            log.warning("turn %s: the document search failed: %s", turn.id, exc)
            found = []
        snippets, room = [], DOCS_MAX_CHARS
        for item in found or []:
            text = " ".join(item.split()) if isinstance(item, str) else ""
            if len(text) > DOCS_SNIPPET_CHARS:
                text = text[: DOCS_SNIPPET_CHARS - 1].rsplit(" ", 1)[0] + "…"
            if not text or len(text) > room:
                continue
            snippets.append(text)
            room -= len(text)
        turn.metrics.update(docs_ms=_ms_since(started), docs=len(snippets))
        return snippets

    def _messages(self, persona: Persona, memories: list[str], *, images: list[str] | None = None,
                  blind: bool = False, documents: list[str] | None = None) -> list[dict]:
        budget = prompts.history_budget(int(self.cfg.get("llm.num_ctx", 4096)))
        thread = prompts.trim_history(self._thread(persona.id), self._history_turns(), budget)
        self._histories[persona.id] = thread
        clock = self._personality() or bool(images) or prompts.asks_time(thread[-1].text if thread else "")
        return prompts.build_messages(self._system_prompt(persona), thread, memories, datetime.now(), images=images,
                                      blind=blind, documents=documents, clock=clock,
                                      reply_in=speech_style.REPLY_IN.get(self.style_language))

    async def _generate(self, turn: ActiveTurn, messages: list[dict], *, role: str = "chat",
                        model: str | None = None, persona_id: str | None = None) -> None:
        if self._prime_task is not None and not self._prime_task.done():
            if role == "chat" and persona_id is not None and self._prime_target not in (persona_id, None):
                self._prime_task.cancel()
            else:
                await asyncio.wait({self._prime_task})
        queue = SentenceQueue(TTS_QUEUE_SIZE)
        async with asyncio.TaskGroup() as group:
            group.create_task(self._stream_reply(turn, messages, queue, role=role, model=model))
            group.create_task(self._speak_queue(turn, queue))

    async def _stream_reply(self, turn: ActiveTurn, messages: list[dict], queue: SentenceQueue, *,
                            role: str = "chat", model: str | None = None) -> None:
        pieces = bool(self.cfg.get("audio.speak_pieces", True))
        splitter = PieceSplitter() if pieces else SentenceSplitter(early_flush_chars=EARLY_FLUSH_CHARS)
        max_sentences = self._max_sentences()
        cap = None if self._personality() else max_sentences
        said = 0
        before = self.llm.last_stats
        started = time.monotonic()
        try:
            chosen = {"model": model} if model else {}
            stream = self.llm.chat_stream(messages, role=role, num_predict=REPLY_TOKENS_PER_SENTENCE * max_sentences,
                                          stop=list(prompts.STOP_SEQUENCES), **chosen)
            async with contextlib.aclosing(stream):
                async for piece in stream:
                    if "llm_first_token_ms" not in turn.metrics:
                        turn.metrics["llm_first_token_ms"] = _ms_since(started)
                    await self.hub.broadcast({"type": "assistant_delta", "turn": turn.id, "text": piece})
                    for sentence in splitter.feed(piece):
                        await queue.put(sentence, open=getattr(sentence, "open", False))
                        said += _ends_sentence(sentence)
                        if cap is not None and said >= cap:
                            break
                    if cap is not None and said >= cap:
                        turn.metrics["capped"] = True
                        break
            if not turn.metrics.get("capped"):
                for sentence in splitter.flush():
                    await queue.put(sentence)
            stats = dict(self.llm.last_stats or {}) if self.llm.last_stats is not before else {}
            turn.metrics.update(model=stats.get("model"), prompt_tokens=stats.get("prompt_tokens"),
                                prompt_ms=stats.get("prompt_ms"), output_tokens=stats.get("output_tokens"),
                                llm_total_ms=stats.get("total_ms"))
        except LLMError as exc:
            log.warning("turn %s: %s", turn.id, exc)
            turn.error = str(exc)
            await self._error("ollama_down", str(exc))
            for sentence in split_sentences(FALLBACK_LINE):
                await queue.put(sentence, logged=False)
        await queue.close()

    async def _speak_queue(self, turn: ActiveTurn, queue: SentenceQueue) -> None:
        while (item := await queue.get()) is not None:
            sentence, logged, persona_id, event, open_end = item
            if event is not None and event.get("type") == "stance":
                await self._set_stance(event["persona"], event.get("value"))
            await self._speak(turn, sentence, logged=logged, is_last=lambda: queue.exhausted, persona_id=persona_id,
                              open_end=open_end)
        await self._close_chunks(turn)

    async def _speak_lines(self, turn: ActiveTurn, text: str, *, logged: bool, emotion: str | None = None) -> None:
        sentences = split_sentences(text)
        for index, sentence in enumerate(sentences):
            await self._speak(turn, sentence, logged=logged, is_last=lambda: index == len(sentences) - 1,
                              emotion=emotion)
        await self._close_chunks(turn)

    async def _speak(self, turn: ActiveTurn, raw: str, *, logged: bool, is_last: Callable[[], bool],
                     emotion: str | None = None, persona_id: str | None = None, open_end: bool = False) -> None:
        text = speakable(raw)
        if not text:
            return
        if self.verticals is not None and self.verticals.active_id() != "normal" and self.style_language == "es":
            before = next((c.text for c in reversed(turn.chunks) if not c.reaction), "")
            text = decimal_comma(text, before)
            if not open_end and logged:
                who, said = persona_id or turn.persona_id, [c.text for c in turn.chunks if not c.reaction]
                text += self.verticals.example_tail(who, text, said)
                text += self.verticals.estimate_tail(who, text, said)
        speaker = persona_id or turn.persona_id
        voiced_text = open_for_speech(text, self._open_mark(speaker)) if open_end else text
        audio = await self._synthesize(turn, voiced_text, speaker)
        device = self.hub.count("device") > 0
        async with turn.send_lock:
            seq = len(turn.chunks)
            first = all(c.reaction for c in turn.chunks)
            duration = (audio.duration_s if audio is not None else None) or len(text) / SPEECH_CHARS_PER_S
            chunk = Chunk(text=text, duration_s=duration, sent_at=time.monotonic(), played=not device,
                          logged=logged, last=is_last(), persona=speaker)
            turn.chunks.append(chunk)
            turn.awaiting_playback |= device
            self._echo.append(text)
            if first:
                turn.metrics["to_first_audio_ms"] = _ms_since(turn.arrived_at)
                if turn.kind != "say":
                    emotion = emotion or self._mood.pop(speaker, None)
            if turn.debate and (first or turn.chunks[seq - 1].persona != speaker):
                turn.metrics.setdefault("debate_audio_ms", []).append([speaker, _ms_since(turn.arrived_at)])
            if seq == turn.answer_seq:
                turn.metrics["answer_first_audio_ms"] = _ms_since(turn.arrived_at)
            await self._turn_state(turn, SPEAKING)
            header = {"turn": turn.id, "seq": seq, "text": text, "emotion": emotion or guess_emotion(raw),
                      "last": chunk.last, "persona": speaker}
            if open_end:
                header["open"] = True
            if audio is not None:
                await self.hub.broadcast({"type": "audio", **header, "mime": audio.mime, "bytes": len(audio.data)},
                                         audio.data)
            else:
                await self.hub.broadcast({"type": "speak_text", **header})

    def _open_mark(self, persona_id: str) -> str:
        tell = getattr(self.tts, "open_mark", None)
        if tell is None:
            return OPEN_MARK
        try:
            mark = tell(self._persona(persona_id).voice)
        except Exception:
            return OPEN_MARK
        return mark if isinstance(mark, str) else OPEN_MARK


    def _reaction_on(self) -> bool:
        return bool(self.cfg.get("audio.reaction", True))

    def _fillers(self) -> list[str]:
        configured = self.cfg.get("audio.reaction_fillers")
        items = configured if isinstance(configured, list) and configured else list(REACTION_FILLERS)
        kit = _hum_kit()
        out: list[str] = []
        for item in items:
            text = speakable(str(item or ""))
            if text and kit is not None and kit.is_hum_word(text):
                text = kit.HUM
            elif kit is None or not kit.has_vowel(text):
                continue
            if text and not any(word in STOP_WORDS for word in words(text)) and text not in out:
                out.append(text)
        return out

    def _persona_fillers(self, persona: Persona) -> list[str]:
        out: list[str] = []
        for text in self._fillers():
            if self.style_language != "es" and text not in (REACTION_HUM, REACTION_OKEY):
                continue
            if text == REACTION_HUM and self._reaction_key(persona, text) in self._no_hum:
                text = REACTION_OKEY
            if text not in out:
                out.append(text)
        return out

    def _reaction_style(self) -> tuple[float, float]:
        def number(key: str, default: float, low: float, high: float) -> float:
            try:
                value = float(self.cfg.get(key, default))
            except (TypeError, ValueError):
                return default
            return min(high, max(low, value)) if math.isfinite(value) else default
        return (number("audio.reaction_speed", REACTION_SPEED, 0.5, 1.5),
                number("audio.reaction_gain", REACTION_GAIN, 0.05, 1.5))

    def _reaction_key(self, persona: Persona, text: str) -> tuple:
        return (persona.voice, persona.pitch, persona.speed, text, *self._reaction_style())

    def schedule_reactions(self) -> asyncio.Task | None:
        if not self._reaction_on() or self.tts is None or self._closing:
            return None
        if self._reaction_warm is not None and not self._reaction_warm.done():
            self._reaction_again = True
            return self._reaction_warm
        self._reaction_warm = self._spawn(self._warm_reactions())
        return self._reaction_warm

    async def _warm_reactions(self) -> None:
        while True:
            self._reaction_again = False
            tts = self.tts
            if tts is None:
                return
            if tts is not self._reactions_tts:
                self._reactions, self._reactions_tts, self._no_hum = {}, tts, set()
            cast = [self._styled(p) for p in sorted(self.personas, key=lambda p: p.id != self.personas.active_id)]
            wanted = {self._reaction_key(p, f): p for p in cast for f in self._persona_fillers(p)}
            for key in [k for k in self._reactions if k not in wanted]:
                del self._reactions[key]
            started, made, okey = time.monotonic(), 0, False
            for key, persona in wanted.items():
                if key in self._reactions:
                    continue
                if self.tts is not tts or self._reaction_again:
                    break
                try:
                    audio = await self._filler_audio(tts, persona, key[3])
                except Exception as exc:
                    log.warning("could not synthesise the filler %r for %s: %s", key[3], persona.id, exc)
                    return
                if audio is None and key[3] != REACTION_HUM:
                    continue
                if audio is None:
                    log.info("the voice of %s does not hum: its filler is %s", persona.id, REACTION_OKEY)
                    self._no_hum.add(key)
                    okey = True
                elif self.tts is tts:
                    self._reactions[key] = audio
                    made += 1
            if made:
                log.info("%d reaction fillers ready in %d ms", made, _ms_since(started))
            if not self._reaction_again and not okey:
                return

    async def _filler_audio(self, tts: TTS, persona: Persona, text: str) -> TTSAudio | None:
        kit = _hum_kit()
        if kit is None:
            return None
        speed, gain = self._reaction_style()
        if text != kit.HUM:
            slow = self._synthesis(tts, dataclasses.replace(persona, speed=persona.speed * speed))
            return kit.soften(await _in_thread(self._tts_lock, slow, text), gain)
        spelling = self._hum_text(tts, persona)
        if not spelling:
            return None
        if self.stt is None:
            self._hum_unheard.add(self._reaction_key(persona, text))
        slow = self._synthesis(tts, dataclasses.replace(persona, speed=persona.speed * speed * kit.HUM_SPEED))
        best, best_band = None, 0.0
        for attempt in range(kit.HUM_TAKES + kit.HUM_RETRIES):
            if attempt >= kit.HUM_TAKES and best is not None:
                break
            take = await _in_thread(self._tts_lock, slow, spelling)
            band = await asyncio.to_thread(kit.hum_quality, take)
            if band is not None and await self._hum_heard(kit, take):
                band = None
            if band is not None and (best is None or band < best_band):
                best, best_band = take, band
            if best is not None and best_band <= kit.SURE_BAND_DB:
                break
        return kit.soften(best, gain, max_s=kit.HUM_MAX_S, trim=True) if best is not None else None

    def stt_ready(self) -> None:
        if not self._hum_unheard or self.stt is None:
            return
        for key in self._hum_unheard:
            self._reactions.pop(key, None)
        self._hum_unheard.clear()
        self.schedule_reactions()

    async def _hum_heard(self, kit: Any, audio: TTSAudio) -> str:
        stt, found = self.stt, kit.wav_pcm(audio)
        if stt is None or found is None:
            return ""
        language = self._stt_language()
        try:
            transcript = await _in_thread(self._stt_lock, stt.transcribe, found[0], found[1],
                                          None if language == "auto" else language)
        except Exception as exc:
            log.warning("could not check the hum with the STT: %s", exc)
            return ""
        return "".join(ch for ch in str(transcript.text or "") if ch.isalpha())

    def _hum_text(self, tts: TTS, persona: Persona) -> str:
        tell = getattr(tts, "hum_text", None)
        if not callable(tell):
            return ""
        try:
            spelling = tell(persona.voice)
        except Exception:
            return ""
        return spelling if isinstance(spelling, str) else ""

    def _arm_reaction(self, turn: ActiveTurn, persona: Persona) -> None:
        if not turn.voiced or turn.debate or not self._reaction_on() or self.tts is None:
            return
        try:
            chance = float(self.cfg.get("audio.reaction_chance", REACTION_CHANCE))
            delay = float(self.cfg.get("audio.reaction_delay_ms", REACTION_DELAY_MS)) / 1000
        except (TypeError, ValueError):
            chance, delay = REACTION_CHANCE, REACTION_DELAY_MS / 1000
        if self._random.random() >= chance:
            return
        ready = [(f, audio) for f in self._persona_fillers(persona) if f != self._last_reaction
                 if (audio := self._reactions.get(self._reaction_key(persona, f))) is not None]
        if not ready:
            self.schedule_reactions()
            return
        filler, audio = self._random.choice(ready)
        wait = max(0.0, turn.accepted_at + delay - time.monotonic())
        turn.reaction_task = asyncio.create_task(self._react(turn, filler, audio, wait), name=f"reaction-{turn.id}")

    async def _react(self, turn: ActiveTurn, filler: str, audio: TTSAudio, wait: float) -> None:
        if wait:
            await asyncio.sleep(wait)
        async with turn.send_lock:
            if self._turn is not turn or turn.interrupted or turn.done_sent or turn.chunks:
                return
            device = self.hub.count("device") > 0
            seq = len(turn.chunks)
            turn.chunks.append(Chunk(text="", duration_s=audio.duration_s or 0.0, sent_at=time.monotonic(),
                                     played=not device, logged=False, last=False, persona=turn.persona_id,
                                     reaction=True))
            turn.awaiting_playback |= device
            self._last_reaction = filler
            turn.metrics.update(reaction_ms=_ms_since(turn.arrived_at), reaction=filler)
            await self.hub.broadcast({"type": "audio", "turn": turn.id, "seq": seq, "text": "", "emotion": "neutral",
                                      "last": False, "persona": turn.persona_id, "reaction": True,
                                      "mime": audio.mime, "bytes": len(audio.data)}, audio.data)

    async def _close_chunks(self, turn: ActiveTurn) -> None:
        if turn.chunks and not turn.chunks[-1].last:
            seq = len(turn.chunks)
            speaker = turn.chunks[-1].persona or turn.persona_id
            turn.chunks.append(Chunk("", 0.0, time.monotonic(), played=True, logged=False, last=True, persona=speaker))
            await self.hub.broadcast({"type": "speak_text", "turn": turn.id, "seq": seq, "text": "",
                                      "emotion": "neutral", "last": True, "persona": speaker})

    def _synthesis(self, tts: TTS, persona: Persona) -> Callable[[str], TTSAudio]:
        if self._voice_support is None or self._voice_support[0] is not tts:
            self._voice_support = (tts, _accepts(tts, "voice"), _accepts(tts, "speed"))
        options: dict[str, Any] = {}
        if persona.voice and self._voice_support[1]:
            options["voice"] = persona.voice
        if persona.speed != 1.0 and self._voice_support[2]:
            options["speed"] = persona.speed
        synthesize = functools.partial(tts.synthesize, **options) if options else tts.synthesize
        return _pitched(synthesize, persona.pitch) if persona.pitch else synthesize

    async def _synthesize(self, turn: ActiveTurn, text: str, persona_id: str | None = None) -> TTSAudio | None:
        tts = self.tts
        if tts is None:
            return None
        started = time.monotonic()
        try:
            synthesize = self._synthesis(tts, self._persona(persona_id or turn.persona_id))
            audio = await _in_thread(self._tts_lock, synthesize, text)
        except Exception as exc:
            log.warning("text-to-speech failed: %s", exc)
            if not turn.tts_failed:
                turn.tts_failed = True
                await self._error("tts_failed", f"No pude sintetizar la voz: {exc}")
            return None
        if "tts_first_audio_ms" not in turn.metrics:
            turn.metrics["tts_first_audio_ms"] = _ms_since(started)
        return audio

    async def _send_done(self, turn: ActiveTurn) -> None:
        turn.done_sent = True
        await self.hub.broadcast({"type": "assistant_done", "turn": turn.id, "text": turn.spoken(),
                                  "interrupted": turn.interrupted, "persona": turn.persona_id})
        if turn.switch is None:
            self._resolve(turn)

    async def _await_playback(self, turn: ActiveTurn) -> None:
        if not turn.awaiting_playback:
            return
        end = 0.0
        for chunk in turn.chunks:
            end = max(end, chunk.sent_at) + chunk.duration_s
        timeout = max(0.5, end + PLAYBACK_MARGIN_S - time.monotonic())
        try:
            await asyncio.wait_for(turn.drained.wait(), timeout)
        except TimeoutError:
            log.info("turn %s: the device never reported 'drained', assuming it played everything", turn.id)

    async def _finalize(self, turn: ActiveTurn) -> None:
        turn.finalizing = True
        if turn.reaction_task is not None:
            turn.reaction_task.cancel()
        try:
            if turn.announced:
                if not turn.done_sent:
                    await self._send_done(turn)
                if turn.debate:
                    await self._log_debate(turn)
                    await self._send_metrics(turn)
                elif turn.kind != "say":
                    reply = turn.spoken(logged_only=True)
                    if reply:
                        assistant_turn = await self._log(turn.person_id, "assistant", reply, turn.persona_id)
                        if turn.person_id == self.person.id:
                            self._thread(turn.persona_id).append(assistant_turn)
                        if turn.exchange:
                            self._record_exchange(turn.person_id, turn.persona_id)
                    await self._send_metrics(turn)
            self._bound_threads()
            if turn.switch is not None:
                await self._complete_switch(turn)
        except Exception:
            log.exception("could not finish turn %s", turn.id)
        finally:
            greeting = self._greeting_turn(turn) if self._turn is turn else None
            self._resolve(turn)
            if self._turn is turn:
                self._turn = None
                await self._set_state(IDLE)
                if turn.kind != "say":
                    self.schedule_prime()
                self._arm_attention()
            elif greeting is None and self._turn is None:
                self._arm_attention()
            self._arm_idle()

    async def _log_debate(self, turn: ActiveTurn) -> None:
        groups: list[tuple[str, list[str]]] = []
        for chunk in turn.chunks:
            if chunk.text and chunk.logged and (chunk.played or not turn.interrupted):
                if groups and groups[-1][0] == chunk.persona:
                    groups[-1][1].append(chunk.text)
                else:
                    groups.append((chunk.persona, [chunk.text]))
        for persona_id, texts in groups:
            assistant_turn = await self._log(turn.person_id, "assistant", " ".join(texts), persona_id)
            if turn.person_id == self.person.id:
                self._thread(persona_id).append(assistant_turn)

    def _greeting_turn(self, turn: ActiveTurn) -> ActiveTurn | None:
        plan = turn.switch
        if (plan is None or plan.silent or turn.interrupted or turn.error or self._closing
                or self.personas.active_id != plan.target):
            return None
        greeting = ActiveTurn(id=f"t{next(self._turn_ids)}", kind="greet", person_id=self.person.id,
                              text=prompts.greeting_instruction(self.person, self.personas.name_of(plan.previous),
                                                                plan.utterance),
                              arrived_at=turn.arrived_at, persona_id=plan.target, result=turn.result,
                              utterance=plan.utterance, prelude=turn.spoken())
        greeting.metrics.update(switch_from=plan.previous, switch_ms=turn.metrics.get("switch_ms"))
        turn.result = None
        self._turn = greeting
        greeting.task = asyncio.create_task(self._run_turn(greeting, None), name=f"turn-{greeting.id}")
        greeting.task.add_done_callback(lambda _: self._resolve(greeting))
        return greeting

    def _resolve(self, turn: ActiveTurn) -> None:
        if turn.result is not None and not turn.result.done():
            reply = " ".join(part for part in (turn.prelude, turn.spoken()) if part)
            turn.result.set_result((reply, turn.id, turn.error))

    async def _send_metrics(self, turn: ActiveTurn) -> None:
        m = turn.metrics
        message = {"type": "metrics", "turn": turn.id, "stt_ms": m.get("stt_ms"), "recall_ms": m.get("recall_ms"),
                   "llm_first_token_ms": m.get("llm_first_token_ms"),
                   "tts_first_audio_ms": m.get("tts_first_audio_ms"),
                   "to_first_audio_ms": m.get("to_first_audio_ms"), "model": m.get("model"),
                   "prompt_tokens": m.get("prompt_tokens"), "prompt_ms": m.get("prompt_ms"),
                   "output_tokens": m.get("output_tokens"), "llm_total_ms": m.get("llm_total_ms"),
                   "turn_ms": _ms_since(turn.arrived_at), "interrupted": turn.interrupted,
                   "persona": turn.persona_id, "switch_from": m.get("switch_from"), "switch_ms": m.get("switch_ms")}
        if "docs_ms" in m:
            message.update(docs_ms=m.get("docs_ms"), docs=m.get("docs"))
        if m.get("stopped_by"):
            message["stopped_by"] = m["stopped_by"]
        if m.get("capped"):
            message["capped"] = True
        if m.get("reaction"):
            message.update(reaction=m["reaction"], reaction_ms=m.get("reaction_ms"))
        if "draft_stt_ms" in m:
            message.update(draft_stt_ms=m["draft_stt_ms"], draft_ready_ms=m.get("draft_ready_ms"))
        if m.get("debate_audio_ms"):
            message.update(debate=m.get("debate"), debate_audio_ms=m.get("debate_audio_ms"),
                           debate_end=m.get("debate_end"))
        if m.get("looked"):
            message.update(looked=True, vision_model=m.get("vision_model"), filler_ms=m.get("filler_ms"),
                           look_ms=m.get("look_ms"), frame_bytes=m.get("frame_bytes"), frame_size=m.get("frame_size"),
                           answer_first_audio_ms=m.get("answer_first_audio_ms"))
        log.info("turn %s metrics: %s", turn.id,
                 ", ".join(f"{k}={v}" for k, v in message.items() if k not in ("type", "turn") and v is not None))
        await self.hub.broadcast(message)


    async def _turn_state(self, turn: ActiveTurn, state: str) -> None:
        if self._turn is turn:
            await self._set_state(state, turn.id)

    async def _set_state(self, state: str, turn_id: str | None = None) -> None:
        if state == self.state:
            return
        if self.state == SPEAKING:
            self._speaking_ended_at = max(self._speaking_ended_at, time.monotonic())
        self.state = state
        message = {"type": "state", "state": state}
        if turn_id is not None:
            message["turn"] = turn_id
        await self.hub.broadcast(message)

    async def _error(self, code: str, message: str) -> None:
        await self.hub.broadcast({"type": "error", "code": code, "message": message})

    async def _log(self, person_id: str, role: str, text: str, persona: str | None = None) -> Turn:
        if not self._remembers():
            return Turn(id=f"ram-{next(self._ram_ids)}", ts=datetime.now().isoformat(timespec="seconds"),
                        role=role, text=text, persona=persona)
        try:
            return await self.memory.log_turn(person_id, role, text, persona=persona)
        except Exception:
            log.exception("could not log a %s turn", role)
            return Turn(id=f"unlogged-{next(self._unlogged_ids)}", ts=datetime.now().isoformat(timespec="seconds"),
                        role=role, text=text, persona=persona)

    def _mark_dirty(self, person_id: str) -> None:
        if self._remembers():
            self._dirty.add(person_id)

    def _restore(self, person_id: str, persona_id: str | None = None) -> list[Turn]:
        if not self._remembers():
            return []
        try:
            return list(self.memory.recent_turns(person_id, limit=self._history_turns(),
                                                 persona=persona_id or self.personas.active_id))
        except Exception:
            log.exception("could not restore the recent turns of %s", person_id)
            return []

    def _history_turns(self) -> int:
        return int(self.cfg.get("memory.history_turns", 6) or 6)

    def _max_sentences(self) -> int:
        return int(self.cfg.get("personas.max_sentences", 2) or 2)

    def _thread(self, persona_id: str) -> list[Turn]:
        if persona_id not in self._histories:
            self._histories[persona_id] = self._restore(self.person.id, persona_id)
        return self._histories[persona_id]

    def _bound_threads(self) -> None:
        if self._remembers():
            return
        budget = prompts.history_budget(int(self.cfg.get("llm.num_ctx", 4096)))
        for persona_id, thread in list(self._histories.items()):
            self._histories[persona_id] = prompts.trim_history(thread, self._history_turns(), budget)

    def ram_turns(self, limit: int = 50) -> list[Turn]:
        def order(turn: Turn) -> tuple[str, int]:
            number = turn.id.removeprefix("ram-")
            return turn.ts, int(number) if number.isdigit() else 0
        turns = sorted((t for thread in self._histories.values() for t in thread), key=order)
        return turns[-limit:] if limit > 0 else []

    @property
    def _history(self) -> list[Turn]:
        return self._thread(self.personas.active_id)

    @_history.setter
    def _history(self, turns: list[Turn]) -> None:
        self._histories[self.personas.active_id] = turns

    def _persona(self, persona_id: str | None) -> Persona:
        return self._styled(self.personas.get(persona_id) or self.personas.active)

    def _stt_language(self) -> str:
        if self.style_language != "es":
            return self.style_language
        return str(self.cfg.get("stt.language") or "auto")

    @staticmethod
    def _voice_gender(persona: Persona) -> str:
        voice = str(persona.voice or "")
        if voice.startswith("auto:"):
            return "f" if voice.endswith("f") else "m"
        try:
            from .speech import catalog
            found = catalog.find_voice(voice)
        except Exception:
            found = None
        if found is not None:
            return found.gender
        return persona.gender if persona.gender in ("f", "m") else "m"

    def _styled(self, persona: Persona) -> Persona:
        if self.style_gender is None and self.style_language == "es":
            return persona
        key = (persona, self.style_gender, self.style_language)
        if key not in self._styles:
            gender = self.style_gender or self._voice_gender(persona)
            voice = self._style_voice(self.style_language, gender)
            pitch = 0.0 if self.style_gender is not None else persona.pitch
            self._styles[key] = persona.with_voice(voice, pitch) if voice else persona
        return self._styles[key]

    @staticmethod
    def _style_voice(language: str, gender: str) -> str | None:
        try:
            from .speech import catalog
        except Exception:
            return None
        voice_id = catalog.LANGUAGE_VOICES.get(language, {}).get(gender)
        voice = catalog.find_voice(voice_id) if voice_id else None
        return voice.id if voice is not None and voice.installed() else None

    async def _style_gate(self, turn: ActiveTurn) -> bool:
        request = speech_style.parse(turn.text)
        if request is None:
            return False
        turn.text_handled = True
        language = request.language or self.style_language
        gender = request.gender if request.gender is not None else (None if request.reset_voice else self.style_gender)
        wanted = gender or self._voice_gender(self.personas.get(turn.persona_id) or self.personas.active)
        if (gender is not None or language != "es") and self._style_voice(language, wanted) is None:
            await self._speak_lines(turn, speech_style.missing(self.style_language), logged=False)
            return True
        self.style_language, self.style_gender = language, gender
        self._styles.clear()
        turn.metrics["style"] = {"language": language, "gender": gender}
        log.info("voice style: language %s, voice %s", language, gender or "own")
        await self._speak_lines(turn, speech_style.confirmation(request, language), logged=False)
        self.schedule_reactions()
        return True

    def _profile(self) -> list[str]:
        if not self._remembers():
            return []
        try:
            return list(self.memory.core_profile(self.person.id))
        except Exception:
            log.exception("could not read the core profile")
            return []

    def _system_prompt(self, persona: Persona | None = None) -> str:
        persona = persona or self.personas.active
        if not self._personality():
            remembers = self._remembers()
            return prompts.neutral_prompt(persona, max_sentences=self._max_sentences(),
                                          documents=self._has_documents(), person=self.person if remembers else None,
                                          profile=self._profile())
        return prompts.system_prompt(persona, self.person, self._profile(), max_sentences=self._max_sentences(),
                                     relation=self._relation_block(persona), team=self.personas.others(persona.id))

    def _relation_block(self, persona: Persona) -> str | None:
        if len(self.personas) < 2:
            return None
        relation = self._relation(self.person.id, persona.id)
        other = self.personas.name_of(relation.last_left_for) if relation.last_left_for else None
        name = None if self.person.is_guest else self.person.name
        return characters.describe(relation, persona, name, other, datetime.now())


    def _relation(self, person_id: str, persona_id: str) -> Relation:
        getter = getattr(self.memory, "get_relation", None)
        if getter is None:
            return copy.deepcopy(self._relations.get((person_id, persona_id))) or Relation(persona_id=persona_id)
        try:
            relation = getter(person_id, persona_id)
        except Exception as exc:
            log.warning("could not read the relation of %s with %s: %s", persona_id, person_id, exc)
            relation = None
        return relation if isinstance(relation, Relation) else Relation(persona_id=persona_id)

    def _save_relation(self, person_id: str, persona_id: str, relation: Relation) -> None:
        saver = getattr(self.memory, "save_relation", None)
        if saver is None:
            self._relations[(person_id, persona_id)] = copy.deepcopy(relation)
            return
        try:
            saver(person_id, persona_id, relation)
        except Exception as exc:
            log.warning("could not save the relation of %s with %s: %s", persona_id, person_id, exc)

    def _record_left(self, outgoing: Persona, target_id: str) -> Relation:
        relation = characters.on_left(self._relation(self.person.id, outgoing.id), target_id, datetime.now(),
                                      outgoing.sensitivity)
        self._save_relation(self.person.id, outgoing.id, relation)
        return relation

    def _record_exchange(self, person_id: str, persona_id: str) -> None:
        if len(self.personas) < 2 or not self._personality():
            return
        relation = characters.on_exchange(self._relation(person_id, persona_id), datetime.now())
        self._save_relation(person_id, persona_id, relation)

    async def _complete_switch(self, turn: ActiveTurn) -> None:
        plan = turn.switch
        if self.personas.active_id != plan.previous or self.personas.get(plan.target) is None:
            return
        turn.metrics["switch_ms"] = _ms_since(turn.arrived_at)
        await self._activate_persona(plan.target, plan.previous, plan.reason)

    async def _activate_persona(self, target_id: str, previous_id: str, reason: str) -> None:
        self.personas.active_id = target_id
        self._persist_active(target_id)
        mood = characters.mood_emotion(self._relation(self.person.id, target_id)) if self._personality() else None
        if mood:
            self._mood[target_id] = mood
        else:
            self._mood.pop(target_id, None)
        log.info("character: %s -> %s (%s)", previous_id, target_id, reason)
        await self._broadcast_persona(previous_id, reason)

    def _persist_active(self, persona_id: str) -> None:
        if not self._remembers():
            return
        try:
            self.cfg.patch({"personas": {"active": persona_id}})
        except Exception:
            log.exception("could not save the active character")

    async def _broadcast_persona(self, previous_id: str, reason: str) -> None:
        await self.hub.broadcast({"type": "persona", "persona": self.personas.public(), "previous": previous_id,
                                  "reason": reason, "personas": self.personas_view()})


    def _listen_by_name(self) -> bool:
        return str(self.cfg.get("audio.listen_mode") or "always") == "name"

    async def _announce_attention(self) -> None:
        await self.hub.broadcast({"type": "attention", "awake": self.awake})

    async def _wake(self) -> None:
        self._cancel_attention()
        if not self.awake:
            self._awake = True
            await self._announce_attention()

    def _arm_attention(self) -> None:
        self._cancel_attention()
        if self._closing or not self._listen_by_name() or not self._awake:
            return
        delay = max(0.05, float(self.cfg.get("audio.attention_s", 45) or 45))
        self._attention_timer = asyncio.get_running_loop().call_later(
            delay, lambda: self._spawn(self._attention_expired()))

    def _cancel_attention(self) -> None:
        if self._attention_timer is not None:
            self._attention_timer.cancel()
            self._attention_timer = None

    async def _attention_expired(self) -> None:
        async with self._control:
            self._attention_timer = None
            if not self._awake or not self._listen_by_name():
                return
            if self._turn is not None or self._transcriptions or self.state != IDLE:
                self._arm_attention()
                return
            self._awake = False
            await self._announce_attention()

    async def _switch_person(self, person: Person) -> None:
        self.person = person
        self._pending_forget = None
        self._mood.clear()
        self._histories = {}
        self._history = self._restore(person.id)
        await self.hub.broadcast({"type": "person", "person": person.to_dict()})

    async def _apply_forget(self, person_id: str, result: ForgetResult) -> None:
        removed = set(result.removed_turn_ids)
        if person_id == self.person.id and removed:
            for persona_id, thread in self._histories.items():
                self._histories[persona_id] = [t for t in thread if t.id not in removed]
        self._echo.clear()
        count = result.forgotten_memories + result.forgotten_turns
        await self.hub.broadcast({**memory_event("forgotten", [], count), "memories": result.forgotten_memories,
                                  "turns": result.forgotten_turns})
        if count:
            self.schedule_prime()

    async def _announce_memories(self, items: list[Memory]) -> None:
        added = [m for m in items if m.created_at == m.updated_at]
        updated = [m for m in items if m.created_at != m.updated_at]
        for event, group in (("added", added), ("updated", updated)):
            if group:
                await self.hub.broadcast(memory_event(event, group))

    def _next_prefix(self, persona_id: str | None = None) -> list[dict]:
        if persona_id == COUNCIL:
            return [{"role": "system", "content": self._council_system()}]
        persona = self._persona(persona_id)
        budget = prompts.history_budget(int(self.cfg.get("llm.num_ctx", 4096)))
        next_user = Turn(id="", ts="", role="user", text="")
        history = prompts.trim_history([*self._thread(persona.id), next_user], self._history_turns(), budget)[:-1]
        return prompts.prefix_messages(self._system_prompt(persona), history)

    async def _prime(self, persona_id: str | None = None, after: asyncio.Task | None = None) -> bool:
        if after is not None:
            await asyncio.wait({after})
        started = time.monotonic()
        try:
            ok = bool(await self.llm.warmup("chat", self._next_prefix(persona_id)))
        except Exception:
            log.exception("warm-up failed")
            ok = False
        log.info("warm-up of %s %s in %d ms", persona_id or self.personas.active_id, "done" if ok else "failed",
                 _ms_since(started))
        return ok

    def _prime_after_consolidation(self) -> None:
        if not self._closing and self._turn is None:
            self.schedule_prime()


    def _touch(self) -> None:
        self._cancel_idle()

    def _cancel_idle(self) -> None:
        if self._idle_task is not None:
            self._idle_task.cancel()
            self._idle_task = None

    def _arm_idle(self, delay: float | None = None) -> None:
        if self._closing or not self._dirty or self._turn is not None or not self._remembers():
            return
        self._cancel_idle()
        wait = float(self.cfg.get("memory.consolidate_idle_s", 12)) if delay is None else delay
        self._idle_task = asyncio.create_task(self._consolidate_after(wait))

    async def _consolidate_after(self, delay: float) -> None:
        await asyncio.sleep(delay)
        await self._consolidate_dirty()

    async def _consolidate_dirty(self) -> None:
        for person_id in list(self._dirty):
            started = time.monotonic()
            try:
                items = list(await self.memory.consolidate(person_id))
            except Exception as exc:
                log.warning("consolidation of %s failed: %s", person_id, exc)
                return
            self._dirty.discard(person_id)
            log.info("consolidated %s in %d ms: %d memories", person_id, _ms_since(started), len(items))
            await self._announce_memories(items)
        self._prime_after_consolidation()

    def _spawn(self, coro: Any) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        return task
