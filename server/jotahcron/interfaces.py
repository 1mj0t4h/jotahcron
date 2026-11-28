from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Protocol, runtime_checkable

import numpy as np


@dataclass
class Transcript:
    text: str
    language: str | None
    audio_s: float
    elapsed_s: float


@runtime_checkable
class STT(Protocol):
    name: str

    def transcribe(self, pcm16: np.ndarray, sample_rate: int = 16000, language: str | None = None) -> Transcript:
        ...


@dataclass
class TTSAudio:
    data: bytes
    mime: str
    sample_rate: int
    duration_s: float | None
    elapsed_s: float


@runtime_checkable
class TTS(Protocol):
    name: str

    def synthesize(self, text: str, voice: str | None = None) -> TTSAudio:
        ...

    def voices(self) -> list[dict]:
        ...


@dataclass
class Person:
    id: str
    name: str
    created_at: str
    last_seen: str
    memory_count: int = 0
    is_guest: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Memory:
    id: str
    text: str
    category: str
    created_at: str
    updated_at: str
    source_turns: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Turn:
    id: str
    ts: str
    role: str
    text: str
    persona: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Relation:
    persona_id: str
    affinity: float = 0.5
    hurt: float = 0.0
    switched_away: int = 0
    last_left_at: str | None = None
    last_left_for: str | None = None
    last_active_at: str | None = None
    updated_at: str | None = None
    events: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ForgetResult:
    handled: bool
    scope: str = "none"
    needs_confirmation: bool = False
    confirm_token: str | None = None
    forgotten_memories: int = 0
    forgotten_turns: int = 0
    removed_turn_ids: list[str] = field(default_factory=list)
    spoken_reply: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@runtime_checkable
class MemoryStore(Protocol):
    def list_people(self) -> list[Person]: ...
    def get_person(self, person_id: str) -> Person | None: ...
    def get_or_create_person(self, name: str) -> Person: ...
    def guest(self) -> Person:
        ...
    def adopt_guest(self, person_id: str) -> None:
        ...
    def delete_person(self, person_id: str) -> None: ...

    async def log_turn(self, person_id: str, role: str, text: str, persona: str | None = None) -> Turn: ...
    def recent_turns(self, person_id: str, limit: int = 12, persona: str | None = None) -> list[Turn]:
        ...

    def get_relation(self, person_id: str, persona_id: str) -> Relation:
        ...
    def save_relation(self, person_id: str, persona_id: str, relation: Relation) -> None: ...

    def core_profile(self, person_id: str, max_items: int = 12) -> list[str]:
        ...
    async def recall(self, person_id: str, query: str, k: int = 6) -> list[str]:
        ...

    async def consolidate(self, person_id: str) -> list[Memory]:
        ...

    def detect_identity(self, text: str) -> str | None:
        ...
    def is_forget_request(self, text: str) -> bool:
        ...
    async def forget(self, person_id: str, utterance: str, *, confirm_token: str | None = None) -> ForgetResult: ...

    def list_memories(self, person_id: str) -> list[Memory]: ...
    async def add_memory(self, person_id: str, text: str, category: str = "otros") -> Memory: ...
    async def update_memory(self, person_id: str, memory_id: str, text: str) -> Memory | None: ...
    def delete_memory(self, person_id: str, memory_id: str) -> bool: ...
