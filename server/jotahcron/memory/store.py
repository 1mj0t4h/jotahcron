from __future__ import annotations

import asyncio
import logging
import re
import secrets
import threading
import time
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any, Iterable

import numpy as np

from ..config import Config
from ..interfaces import ForgetResult, Memory, Person, Relation, Turn
from ..llm import LLMError, LLMUnavailable
from ..personas import forget_since
from . import forgetting
from .extraction import FACTS_SCHEMA, extraction_messages, parse_facts, slot
from .intents import ForgetIntent, detect_identity, is_forget_request, parse_forget
from .memfile import memory_text, new_memory_id, normalise_category
from .person import PersonFiles
from .textutil import fold, is_reserved_slug, keyword_similarity, keywords, overlap, slugify, snippet, words
from .vectors import VectorCache, unit

log = logging.getLogger("jotahcron.memory")

GUEST_ID = "invitado"
GUEST_NAME = "Invitado"
CONFIRM_TTL_S = 120.0
BATCH_TURNS = 8
MAX_BATCH_FAILURES = 3
RECALL_MIN_SIMILARITY = 0.45
RECALL_WINDOW = 0.15
RECALL_NEW_VECTORS = 16
NEAR_DUPLICATE = 0.95
FORGET_NEW_VECTORS = 256
MIN_RECALL_WORDS = 3
MAX_RELATION_EVENTS = 20
_EVENT_KEYS = ("ts", "type", "other")

_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
_MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
           "noviembre", "diciembre")


def _now() -> datetime:
    return datetime.now()


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def _turn_id(moment: datetime) -> str:
    return moment.strftime("%Y%m%d-%H%M%S-") + f"{moment.microsecond // 1000:03d}"


def _merged_cursor(*logs: tuple[list[Turn], str | None]) -> str | None:
    tagged = sorted((t.id, bool(cursor) and t.id <= cursor) for turns, cursor in logs for t in turns)
    cursor = None
    for turn_id, done in tagged:
        if not done:
            break
        cursor = turn_id
    return cursor


def _union(a: list[str], b: Iterable[str]) -> list[str]:
    return list(dict.fromkeys([*a, *b]))


def _same_text(a: str, b: str) -> bool:
    return words(a) == words(b)


def _thread(turns: list[Turn], persona: str | None) -> list[Turn]:
    return [t for t in turns if t.persona is None or t.persona == persona] if persona else turns


def _relation_file(persona_id: Any) -> str | None:
    if not isinstance(persona_id, str) or not persona_id.strip():
        return None
    return persona_id if _ID_RE.fullmatch(persona_id) else slugify(persona_id)


def _unit_interval(value: Any, default: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        return default
    return min(1.0, max(0.0, float(value)))


def _field(value: Any) -> str | None:
    if isinstance(value, datetime):
        return _iso(value)
    return value if isinstance(value, str) and value else None


def _relation(persona_id: str, data: Any) -> Relation:
    rel = Relation(persona_id=persona_id)
    if not isinstance(data, dict):
        return rel
    rel.affinity = _unit_interval(data.get("affinity"), rel.affinity)
    rel.hurt = _unit_interval(data.get("hurt"), rel.hurt)
    count = data.get("switched_away")
    rel.switched_away = count if isinstance(count, int) and not isinstance(count, bool) and count > 0 else 0
    for key in ("last_left_at", "last_left_for", "last_active_at", "updated_at"):
        setattr(rel, key, _field(data.get(key)))
    events = data.get("events")
    rel.events = [{k: v for k in _EVENT_KEYS if (v := _field(e.get(k))) is not None}
                  for e in (events if isinstance(events, list) else []) if isinstance(e, dict)][-MAX_RELATION_EVENTS:]
    return rel


def _moment(value: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return moment.astimezone().replace(tzinfo=None) if moment.tzinfo else moment


def _updated_at(data: dict | None) -> datetime:
    return _moment((data or {}).get("updated_at")) or datetime.min


def _within(moment: datetime | None, since: datetime | None) -> bool:
    return since is None or (moment is not None and moment >= since)


def _taught_only_by(memory: Memory, live: set[str], doomed: set[str]) -> bool:
    sources = live.intersection(memory.source_turns)
    return bool(sources) and sources <= doomed


def _learned_with(memory: Memory, turns: dict[str, Turn]) -> list[str]:
    sources = sorted(t for t in memory.source_turns if t in turns)
    return list(dict.fromkeys(persona for t in sources if (persona := turns[t].persona)))


@dataclass
class _Person:
    files: PersonFiles
    cache: VectorCache
    lock: threading.RLock = field(default_factory=threading.RLock)
    consolidating: asyncio.Lock = field(default_factory=asyncio.Lock)
    forgetting: asyncio.Lock = field(default_factory=asyncio.Lock)
    epoch: int = 0
    forgets_running: int = 0
    reloads_seen: int = -1

    def unchanged_since(self, epoch: int) -> bool:
        return self.forgets_running == 0 and self.epoch == epoch


@dataclass
class _Candidate:
    is_fact: bool
    text: str
    line: str


class KnowledgeBase:
    def __init__(self, cfg: Config, llm: Any):
        self.cfg = cfg
        self.llm = llm
        self.root = cfg.path("memory.kb_dir")
        self.people_dir = self.root / "people"
        self.cache_dir = self.root / ".cache"
        self.people_dir.mkdir(parents=True, exist_ok=True)
        self._people: dict[str, _Person] = {}
        self._registry_lock = threading.Lock()
        self._create_lock = threading.Lock()
        self._turn_id_lock = threading.Lock()
        self._last_turn_id: str | None = None
        self._confirmations: dict[str, tuple[str, float]] = {}
        self.guest()


    def _slot(self, person_id: str) -> _Person:
        with self._registry_lock:
            p = self._people.get(person_id)
            if p is None:
                p = _Person(PersonFiles(self.people_dir / person_id), VectorCache(self.cache_dir / person_id))
                self._people[person_id] = p
            return p

    def _existing(self, person_id: str) -> _Person | None:
        if not isinstance(person_id, str) or not _ID_RE.fullmatch(person_id):
            return None
        p = self._slot(person_id)
        return p if p.files.profile_path.exists() else None

    def _require(self, person_id: str) -> _Person:
        p = self._existing(person_id)
        if p is None:
            raise KeyError(f"No existe la persona {person_id!r}")
        return p

    def _characters(self) -> list[dict]:
        items = self.cfg.get("personas.list")
        return [c for c in items if isinstance(c, dict) and c.get("id")] if isinstance(items, list) else []

    def _active_persona(self) -> str | None:
        active = self.cfg.get("personas.active")
        return active if isinstance(active, str) and active else None

    def _assistant(self) -> str:
        characters = self._characters()
        active = next((c for c in characters if c["id"] == self._active_persona()), characters[0] if characters else {})
        return str(active.get("name") or "").strip() or "Alma"

    def _speakers(self) -> dict[str, str]:
        return {str(c["id"]): str(c.get("name") or c["id"]) for c in self._characters()}

    def _character_names(self) -> str:
        return " ".join(dict.fromkeys([self._assistant(), *self._speakers().values()]))

    def _addressed_names(self) -> str:
        names = [self._character_names()]
        for c in self._characters():
            aliases = c.get("aliases")
            names += [str(a) for a in aliases] if isinstance(aliases, list) else []
        return " ".join(names)

    def _embed_model(self) -> str:
        return str(self.cfg.get("llm.embed_model") or "embeddinggemma")

    def _key(self, text: str) -> str:
        return VectorCache.key(self._embed_model(), text)

    def _memories(self, p: _Person) -> list[Memory]:
        memories = p.files.memories()
        if p.files.reloads != p.reloads_seen:
            p.reloads_seen = p.files.reloads
            self._prune(p)
        return memories

    def _prune(self, p: _Person) -> None:
        live = {self._key(m.text) for m in p.files.memories()}
        live |= {self._key(t.text) for t in p.files.turns() if t.role == "user"}
        p.cache.retain(live)

    def _profiles(self) -> list[dict]:
        out = []
        for folder in sorted(self.people_dir.iterdir()):
            if folder.is_dir() and _ID_RE.fullmatch(folder.name):
                profile = self._slot(folder.name).files.profile()
                if profile:
                    out.append({**profile, "id": folder.name})
        return out

    def _name(self, p: _Person) -> str:
        profile = p.files.profile() or {}
        return "" if profile.get("is_guest") else str(profile.get("name") or "")

    def _last_turn_of(self, person_id: str) -> str:
        p = self._slot(person_id)
        with p.lock:
            turns = p.files.turns()
        return turns[-1].id if turns else ""

    def _next_turn_id(self, moment: datetime) -> str:
        with self._turn_id_lock:
            if self._last_turn_id is None:
                self._last_turn_id = max((self._last_turn_of(prof["id"]) for prof in self._profiles()), default="")
            candidate = _turn_id(moment)
            if candidate <= self._last_turn_id:
                try:
                    last = datetime.strptime(self._last_turn_id, "%Y%m%d-%H%M%S-%f")
                    candidate = _turn_id(last + timedelta(milliseconds=1))
                except ValueError:
                    pass
            self._last_turn_id = candidate
            return candidate

    async def _vectors(self, p: _Person, texts: Iterable[str], *, extra: Iterable[str] = (), limit: int | None = None,
                       since: int | None = None) -> tuple[dict[str, np.ndarray], list[np.ndarray]]:
        extra = list(extra)
        found: dict[str, np.ndarray] = {}
        missing: list[str] = []
        for text in dict.fromkeys(texts):
            vec = p.cache.get(self._key(text))
            if vec is None:
                missing.append(text)
            else:
                found[text] = vec
        if limit is not None:
            missing = missing[:limit]
        batch = [*extra, *missing]
        if not batch:
            return found, []
        epoch = p.epoch if since is None else since
        vectors = [unit(v) for v in await self.llm.embed(batch)]
        keep = p.unchanged_since(epoch)
        for text, vec in zip(missing, vectors[len(extra):]):
            found[text] = vec
            if keep:
                p.cache.put(self._key(text), vec)
        return found, vectors[: len(extra)]


    def _person(self, person_id: str, p: _Person) -> Person | None:
        with p.lock:
            profile = p.files.profile()
            count = len(self._memories(p)) if profile else 0
        if not profile:
            return None
        return Person(
            id=person_id,
            name=str(profile.get("name") or person_id),
            created_at=str(profile.get("created_at") or ""),
            last_seen=str(profile.get("last_seen") or ""),
            memory_count=count,
            is_guest=person_id == GUEST_ID,
        )

    def list_people(self) -> list[Person]:
        people = [p for prof in self._profiles() if (p := self.get_person(prof["id"]))]
        people.sort(key=lambda person: person.last_seen, reverse=True)
        people.sort(key=lambda person: person.is_guest)
        return people

    def get_person(self, person_id: str) -> Person | None:
        p = self._existing(person_id)
        return self._person(person_id, p) if p else None

    def _touch(self, p: _Person) -> None:
        with p.lock:
            profile = p.files.profile()
            now = _iso(_now())
            if profile and str(profile.get("last_seen", ""))[:16] != now[:16]:
                p.files.save_profile({**profile, "last_seen": now})

    def get_or_create_person(self, name: str) -> Person:
        display = " ".join(str(name or "").split())[:60]
        if not words(display):
            raise ValueError("El nombre está vacío")
        with self._create_lock:
            for profile in self._profiles():
                if not profile.get("is_guest") and words(str(profile.get("name", ""))) == words(display):
                    p = self._slot(profile["id"])
                    self._touch(p)
                    return self._person(profile["id"], p)
            base = slugify(display)
            person_id, n = base, 2
            while person_id == GUEST_ID or is_reserved_slug(person_id) or (self.people_dir / person_id).exists():
                person_id, n = f"{base}-{n}", n + 1
            now = _iso(_now())
            p = self._slot(person_id)
            with p.lock:
                p.files.save_profile({"id": person_id, "name": display, "created_at": now, "last_seen": now,
                                      "is_guest": False})
            return self._person(person_id, p)

    def guest(self) -> Person:
        p = self._slot(GUEST_ID)
        with p.lock:
            if not p.files.profile():
                now = _iso(_now())
                p.files.save_profile({"id": GUEST_ID, "name": GUEST_NAME, "created_at": now, "last_seen": now,
                                      "is_guest": True})
        return self._person(GUEST_ID, p)

    def _wipe(self, p: _Person) -> None:
        p.epoch += 1
        p.files.clear_turns()
        p.files.save_memories([])
        p.files.save_state({})
        p.files.clear_relations()
        p.cache.clear()

    def _relation_ids(self, p: _Person) -> list[str]:
        return [i for i in p.files.relation_ids() if _ID_RE.fullmatch(i)]

    def adopt_guest(self, person_id: str) -> None:
        if person_id == GUEST_ID:
            return
        target, guest = self._require(person_id), self._slot(GUEST_ID)
        first, second = (target, guest) if person_id < GUEST_ID else (guest, target)
        with first.lock, second.lock:
            guest_turns, guest_memories = guest.files.turns(), self._memories(guest)
            guest_relations = {i: guest.files.relation(i) for i in self._relation_ids(guest)}
            if not guest_turns and not guest_memories and not guest_relations:
                return
            for persona_id, data in guest_relations.items():
                mine = target.files.relation(persona_id)
                if data is not None and (mine is None or _updated_at(data) > _updated_at(mine)):
                    target.files.save_relation(persona_id, _relation(persona_id, data).to_dict())
            target.epoch += 1
            target_turns = target.files.turns()
            for text in [m.text for m in guest_memories] + [t.text for t in guest_turns]:
                vec = guest.cache.get(self._key(text))
                if vec is not None:
                    target.cache.put(self._key(text), vec)
            if guest_turns:
                target.files.add_turns(guest_turns)
            memories = self._memories(target)
            memories += [m for m in guest_memories if not any(_same_text(m.text, o.text) for o in memories)]
            target.files.save_memories(memories)
            cursor = _merged_cursor((target_turns, target.files.state().get("cursor")),
                                    (guest_turns, guest.files.state().get("cursor")))
            target.files.save_state({"cursor": cursor} if cursor else {})
            self._wipe(guest)

    def delete_person(self, person_id: str) -> None:
        p = self._existing(person_id)
        if p is None:
            return
        with p.lock:
            if person_id == GUEST_ID:
                self._wipe(p)
            else:
                p.epoch += 1
                p.files.remove_all()
                p.cache.clear()
        self._confirmations = {k: v for k, v in self._confirmations.items() if v[0] != person_id}


    async def log_turn(self, person_id: str, role: str, text: str, persona: str | None = None) -> Turn:
        if role not in ("user", "assistant"):
            raise ValueError(f"Rol desconocido: {role!r}")
        p = self._require(person_id)
        text = " ".join(str(text or "").split())
        now = _now()
        turn = Turn(id=self._next_turn_id(now), ts=_iso(now), role=role, text=text,
                    persona=persona if isinstance(persona, str) and persona else None)
        if text:
            with p.lock:
                if not p.files.profile_path.exists():
                    raise KeyError(f"No existe la persona {person_id!r}")
                p.files.append_turn(turn)
            if role == "user":
                self._touch(p)
        return replace(turn)

    def recent_turns(self, person_id: str, limit: int = 12, persona: str | None = None) -> list[Turn]:
        p = self._existing(person_id)
        if p is None or limit <= 0:
            return []
        with p.lock:
            turns = p.files.turns()
        return [replace(t) for t in _thread(turns, persona)[-limit:]]


    def get_relation(self, person_id: str, persona_id: str) -> Relation:
        name = _relation_file(persona_id)
        fresh = Relation(persona_id=persona_id if isinstance(persona_id, str) else "")
        p = self._existing(person_id)
        if p is None or name is None:
            return fresh
        with p.lock:
            data = p.files.relation(name)
        return _relation(fresh.persona_id, data)

    def save_relation(self, person_id: str, persona_id: str, relation: Relation) -> None:
        name = _relation_file(persona_id)
        if name is None:
            raise ValueError(f"Identificador de personaje no válido: {persona_id!r}")
        p = self._require(person_id)
        row = _relation(persona_id, relation.to_dict() if isinstance(relation, Relation) else relation).to_dict()
        row["updated_at"] = row["updated_at"] or _iso(_now())
        with p.lock:
            if not p.files.profile_path.exists():
                raise KeyError(f"No existe la persona {person_id!r}")
            p.files.save_relation(name, row)


    def core_profile(self, person_id: str, max_items: int = 12) -> list[str]:
        p = self._existing(person_id)
        if p is None or max_items <= 0:
            return []
        with p.lock:
            memories = self._memories(p)
            name = self._name(p)
        ordered = sorted(enumerate(memories), key=lambda im: (im[1].category != "identidad", im[1].created_at, im[0]))
        lines = [m.text for _, m in ordered]
        if name and not any(fold(m.text).startswith("se llama") for m in memories if m.category == "identidad"):
            lines.insert(0, f"Se llama {name}.")
        return lines[:max_items]

    @staticmethod
    def _turn_line(turn: Turn, today: date) -> str:
        try:
            day = date.fromisoformat(turn.ts[:10])
        except ValueError:
            return f"Dijo: «{snippet(turn.text)}»"
        if day == today:
            when = "Hoy, más temprano,"
        elif day == today - timedelta(days=1):
            when = "Ayer"
        else:
            when = f"El {day.day} de {_MONTHS[day.month - 1]}" + (f" de {day.year}" if day.year != today.year else "")
        return f"{when} dijo: «{snippet(turn.text)}»"

    async def recall(self, person_id: str, query: str, k: int = 6) -> list[str]:
        p = self._existing(person_id)
        query = " ".join(str(query or "").split())
        if p is None or not query or k <= 0:
            return []
        with p.lock:
            memories = self._memories(p)
            turns = p.files.turns()
        history = max(0, int(self.cfg.get("memory.history_turns", 12) or 0))
        in_prompt = {t.id for t in _thread(turns, self._active_persona())[-history:]} if history else set()
        older = [t for t in turns if t.id not in in_prompt]
        today = _now().date()
        candidates = [_Candidate(True, m.text, m.text) for m in memories]
        candidates += [_Candidate(False, t.text, self._turn_line(t, today)) for t in reversed(older)
                       if t.role == "user" and len(words(t.text)) >= MIN_RECALL_WORDS and not _same_text(t.text, query)]
        if not candidates:
            return []
        user_texts = {t.text for t in turns if t.role == "user"}
        try:
            stored = [query] if query in user_texts else []
            found, extra = await self._vectors(p, [*stored, *(c.text for c in candidates)],
                                               extra=[] if stored else [query], limit=RECALL_NEW_VECTORS + len(stored))
            qvec = found[query] if stored else extra[0]
            scored = [(float(found[c.text] @ qvec), c, found[c.text]) for c in candidates if c.text in found]
            floor_abs = RECALL_MIN_SIMILARITY
        except LLMError:
            qkw = keywords(query)
            scored = [(keyword_similarity(qkw, keywords(c.text)), c, None) for c in candidates]
            floor_abs = 0.1
        scored = [s for s in scored if s[0] > 0]
        if not scored:
            return []
        scored.sort(key=lambda s: -s[0])
        floor = max(floor_abs, scored[0][0] - RECALL_WINDOW)
        picked: list[tuple[_Candidate, np.ndarray | None]] = []
        seen: set[tuple[str, ...]] = set()
        for score, c, vec in scored:
            if score < floor or len(picked) >= k:
                break
            key = tuple(words(c.text))
            if key in seen or (vec is not None and any(v is not None and float(vec @ v) >= NEAR_DUPLICATE
                                                       for _, v in picked)):
                continue
            seen.add(key)
            picked.append((c, vec))
        return [c.line for c, _ in picked if c.is_fact] + [c.line for c, _ in picked if not c.is_fact]


    async def consolidate(self, person_id: str) -> list[Memory]:
        p = self._existing(person_id)
        if p is None:
            return []
        changed: list[Memory] = []
        async with p.consolidating:
            while True:
                with p.lock:
                    turns = p.files.turns()
                    cursor = p.files.state().get("cursor") or ""
                    name = self._name(p)
                    epoch = p.epoch
                start = next((i for i, t in enumerate(turns) if t.id > cursor), None)
                if start is None or p.forgets_running:
                    break
                batch = turns[start : start + BATCH_TURNS]
                context = turns[start - 1] if start else None
                written = await self._consolidate_batch(p, batch, context, name, epoch)
                if written is None:
                    break
                changed += written
            await self._warm_vectors(p)
        return [replace(m) for m in changed]

    async def _consolidate_batch(self, p: _Person, batch: list[Turn], context: Turn | None, name: str,
                                 epoch: int) -> list[Memory] | None:
        user_turns = [t for t in batch if t.role == "user"]
        facts: list[tuple[str, str]] = []
        fact_vectors: list[np.ndarray | None] = []
        found: dict[str, np.ndarray] = {}
        if user_turns:
            messages = extraction_messages(batch, context, self._assistant(), self._speakers())
            try:
                raw = await self.llm.chat_json(messages, FACTS_SCHEMA, role="memory", num_predict=400)
            except LLMUnavailable:
                return None
            except LLMError as exc:
                log.warning("Extracción fallida (%s); se reintentará", type(exc).__name__)
                self._record_failure(p, batch, epoch)
                return None
            said = [t.text for t in ([context] if context else []) + user_turns if t.role == "user"]
            facts = parse_facts(raw, name, self._character_names(), " ".join(said))
            if facts:
                with p.lock:
                    stored = [m.text for m in self._memories(p)]
                try:
                    found, vecs = await self._vectors(p, [*stored, *(t.text for t in user_turns)],
                                                      extra=[f for f, _ in facts], since=epoch)
                    fact_vectors = list(vecs)
                except LLMError:
                    fact_vectors = [None] * len(facts)
        with p.lock:
            if not p.unchanged_since(epoch) or not p.files.profile_path.exists():
                return None
            written = self._merge(p, facts, fact_vectors, user_turns, found) if facts else []
            state = p.files.state()
            p.files.save_state({"cursor": max(state.get("cursor") or "", batch[-1].id)})
        return written

    def _record_failure(self, p: _Person, batch: list[Turn], epoch: int) -> None:
        with p.lock:
            if not p.unchanged_since(epoch):
                return
            state = p.files.state()
            failures = state.get("failures", 0) + 1 if state.get("failed_at") == batch[0].id else 1
            if failures >= MAX_BATCH_FAILURES:
                state = {"cursor": max(state.get("cursor") or "", batch[-1].id)}
            else:
                state.update(failed_at=batch[0].id, failures=failures)
            p.files.save_state(state)

    def _merge(self, p: _Person, facts: list[tuple[str, str]], fact_vectors: list[np.ndarray | None],
               user_turns: list[Turn], found: dict[str, np.ndarray]) -> list[Memory]:
        memories = self._memories(p)
        threshold = float(self.cfg.get("memory.dedupe_similarity", 0.88))
        vectors = {m.id: v for m in memories if (v := found.get(m.text, p.cache.get(self._key(m.text)))) is not None}
        by_id = {m.id: m for m in memories}
        order = [m.id for m in memories]
        now = _iso(_now())
        changed: dict[str, Memory] = {}
        for (text, category), vec in zip(facts, fact_vectors):
            sources = self._sources(text, vec, user_turns, found)
            duplicate = next((m for m in by_id.values() if _same_text(m.text, text) or (
                vec is not None and m.id in vectors and float(vectors[m.id] @ vec) >= threshold)), None)
            if duplicate is not None:
                by_id[duplicate.id] = replace(duplicate, source_turns=_union(duplicate.source_turns, sources))
                continue
            fact_slot = slot(text)
            old = next((m for m in by_id.values() if fact_slot and slot(m.text) == fact_slot), None)
            if old is not None:
                memory = replace(old, text=text, category=category, updated_at=now,
                                 source_turns=_union(old.source_turns, sources))
            else:
                memory = Memory(id=new_memory_id(), text=text, category=category, created_at=now, updated_at=now,
                                source_turns=sources)
                order.append(memory.id)
            by_id[memory.id] = changed[memory.id] = memory
            if vec is not None:
                vectors[memory.id] = vec
        p.files.save_memories([by_id[i] for i in order])
        for memory in changed.values():
            if memory.id in vectors:
                p.cache.put(self._key(memory.text), vectors[memory.id])
        self._prune(p)
        return list(changed.values())

    @staticmethod
    def _sources(text: str, vec: np.ndarray | None, user_turns: list[Turn], found: dict[str, np.ndarray]) -> list[str]:
        kw = keywords(text)
        hits = [t.id for t in user_turns if sum(overlap(kw, keywords(t.text)))]
        if hits:
            return hits
        scored = [(float(found[t.text] @ vec), t.id) for t in user_turns if vec is not None and t.text in found]
        return [max(scored)[1]] if scored else [t.id for t in user_turns]

    async def _warm_vectors(self, p: _Person) -> None:
        with p.lock:
            texts = [m.text for m in self._memories(p)]
            texts += [t.text for t in p.files.turns() if t.role == "user" and len(words(t.text)) >= MIN_RECALL_WORDS]
            epoch = p.epoch
        missing = [t for t in dict.fromkeys(texts) if p.cache.get(self._key(t)) is None]
        for start in range(0, len(missing), 32):
            try:
                await self._vectors(p, missing[start : start + 32], since=epoch)
            except LLMError:
                return
            if not p.unchanged_since(epoch):
                return


    def detect_identity(self, text: str) -> str | None:
        names = [str(prof.get("name", "")) for prof in self._profiles() if not prof.get("is_guest")]
        return detect_identity(text, names, self._addressed_names())

    def is_forget_request(self, text: str) -> bool:
        return is_forget_request(text, self._addressed_names())

    async def forget(self, person_id: str, utterance: str, *, confirm_token: str | None = None) -> ForgetResult:
        p = self._existing(person_id)
        if p is None:
            return ForgetResult(handled=False)
        now = time.monotonic()
        self._confirmations = {k: v for k, v in self._confirmations.items() if v[1] > now}
        if confirm_token is not None:
            return self._forget_all(person_id, p, confirm_token)
        intent = parse_forget(utterance, self._addressed_names())
        if intent is not None and not intent.sure:
            intent = await self._ask_scope(utterance, intent)
        if intent is None:
            return ForgetResult(handled=False)
        if intent.scope == "all":
            token = secrets.token_urlsafe(12)
            self._confirmations[token] = (person_id, now + CONFIRM_TTL_S)
            return ForgetResult(handled=True, scope="all", needs_confirmation=True, confirm_token=token,
                                spoken_reply=forgetting.reply("confirm_all"))
        async with p.forgetting:
            with p.lock:
                p.forgets_running += 1
                p.epoch += 1
            try:
                if intent.scope == "last":
                    with p.lock:
                        return self._forget_last(p)
                return await self._forget_topic(p, intent.topic)
            finally:
                with p.lock:
                    p.forgets_running -= 1
                    p.epoch += 1

    async def _ask_scope(self, utterance: str, guess: ForgetIntent) -> ForgetIntent | None:
        try:
            raw = await self.llm.chat_json(forgetting.scope_messages(utterance), forgetting.SCOPE_SCHEMA,
                                           role="memory", num_predict=60)
        except LLMError:
            return guess
        return forgetting.scope_from_llm(raw, guess)

    def _forget_all(self, person_id: str, p: _Person, token: str) -> ForgetResult:
        entry = self._confirmations.pop(token, None)
        if entry is None or entry[0] != person_id:
            return ForgetResult(handled=True, scope="all", spoken_reply=forgetting.reply("expired"))
        with p.lock:
            memories = len(self._memories(p))
            turn_ids = [t.id for t in p.files.turns()]
            self._wipe(p)
            p.files.audit(f"{_iso(_now())} scope=all memories={memories} turns={len(turn_ids)}")
        return ForgetResult(handled=True, scope="all", forgotten_memories=memories, forgotten_turns=len(turn_ids),
                            removed_turn_ids=turn_ids, spoken_reply=forgetting.reply("all"))

    def _forget_last(self, p: _Person) -> ForgetResult:
        turns = p.files.turns()
        last_user = next((i for i in range(len(turns) - 1, -1, -1) if turns[i].role == "user"), None)
        if last_user is None:
            return ForgetResult(handled=True, scope="last", spoken_reply=forgetting.reply("nothing_last"))
        turn_ids = {t.id for t in turns[last_user:]}
        memory_ids = {m.id for m in self._memories(p) if turn_ids & set(m.source_turns)}
        return self._delete(p, "last", memory_ids, turn_ids)

    async def _forget_topic(self, p: _Person, topic: str) -> ForgetResult:
        topic_kw = keywords(topic)
        with p.lock:
            memories = self._memories(p)
            turns = p.files.turns()
        items: list[tuple[str, str, str]] = [("memory", m.id, m.text) for m in memories]
        items += [("turn", t.id, t.text) for t in turns]
        similarity: list[float | None] = [None] * len(items)
        if topic_kw and items:
            try:
                found, (tvec,) = await self._vectors(p, [text for _, _, text in items], extra=[topic],
                                                     limit=FORGET_NEW_VECTORS)
                similarity = [float(found[text] @ tvec) if text in found else None for _, _, text in items]
            except LLMError:
                pass
        item_kw = [keywords(text) for _, _, text in items]
        verdicts = [forgetting.classify(topic_kw, kw, s) if topic_kw else "no" for kw, s in zip(item_kw, similarity)]
        unsure = sorted((i for i, v in enumerate(verdicts) if v == "maybe"),
                        key=lambda i: (-sum(overlap(topic_kw, item_kw[i])), -(similarity[i] or 0)))
        same_text: dict[tuple[str, ...], list[int]] = {}
        for i in unsure:
            same_text.setdefault(tuple(words(items[i][2])), []).append(i)
        asked = list(same_text.values())[: forgetting.MAX_ASK]
        answers: dict[int, bool] = {}
        if asked:
            try:
                raw = await self.llm.chat_json(forgetting.pick_messages(topic, [items[g[0]][2] for g in asked]),
                                               forgetting.PICK_SCHEMA, role="memory", num_predict=60)
                chosen = forgetting.picked(raw, len(asked))
                answers = {i: j in chosen for j, group in enumerate(asked) for i in group}
            except LLMError:
                pass
        doomed = [i for i, v in enumerate(verdicts) if v == "yes" or (v == "maybe" and answers.get(
            i, forgetting.fallback(topic_kw, item_kw[i], similarity[i])))]
        memory_ids = {items[i][1] for i in doomed if items[i][0] == "memory"}
        turn_ids = {items[i][1] for i in doomed if items[i][0] == "turn"}
        turn_ids |= {t for m in memories if m.id in memory_ids for t in m.source_turns}
        with p.lock:
            return self._delete(p, "topic", memory_ids, turn_ids)

    def _delete(self, p: _Person, scope: str, memory_ids: set[str], turn_ids: set[str]) -> ForgetResult:
        forgotten, removed = self._remove(p, memory_ids, turn_ids)
        p.files.audit(f"{_iso(_now())} scope={scope} memories={forgotten} turns={len(removed)}")
        if not forgotten and not removed:
            return ForgetResult(handled=True, scope=scope, spoken_reply=forgetting.reply(f"nothing_{scope}"))
        return ForgetResult(handled=True, scope=scope, forgotten_memories=forgotten, forgotten_turns=len(removed),
                            removed_turn_ids=removed, spoken_reply=forgetting.reply("done"))

    def _remove(self, p: _Person, memory_ids: set[str], turn_ids: set[str]) -> tuple[int, list[str]]:
        memories = self._memories(p)
        removed = set(p.files.remove_turns(turn_ids)) if turn_ids else set()
        kept = [replace(m, source_turns=[t for t in m.source_turns if t not in removed])
                for m in memories if m.id not in memory_ids]
        forgotten = len(memories) - len(kept)
        if forgotten or removed:
            p.files.save_memories(kept)
            self._prune(p)
        return forgotten, sorted(removed)


    def history(self, person_id: str, *, persona: str | None = None, before: datetime | None = None,
                limit: int = 50) -> dict:
        p = self._require(person_id)
        with p.lock:
            memories = self._memories(p)
            turns = p.files.turns()
        by_id = {t.id: t for t in turns}
        facts = [] if before is not None else [
            {"id": m.id, "text": m.text, "category": m.category, "created_at": m.created_at,
             "updated_at": m.updated_at, "learned_with": _learned_with(m, by_id)} for m in memories]
        dated = sorted(((_moment(t.ts) or datetime.min, t) for t in _thread(turns, persona)),
                       key=lambda item: (item[0], item[1].id))
        if before is not None:
            dated = [item for item in dated if item[0] < before]
        start = max(0, len(dated) - max(1, limit))
        while start and dated[start - 1][0] == dated[start][0]:
            start -= 1
        page = dated[start:]
        return {"facts": facts, "turns": [t.to_dict() for _, t in reversed(page)],
                "next_before": page[0][0].isoformat() if start and page else None}

    def clear(self, person_id: str, *, within: timedelta | None = None, persona: str | None = None,
              dry_run: bool = False) -> dict:
        p = self._require(person_id)
        now = _now()
        since = None if within is None else now - within
        with p.lock:
            memories = self._memories(p)
            turns = p.files.turns()
            if since is None and persona is None:
                return self._clear_person(person_id, p, len(memories), len(turns), dry_run=dry_run)
            doomed = {t.id for t in turns
                      if (persona is None or t.persona == persona) and _within(_moment(t.ts), since)}
            live = {t.id for t in turns}
            facts = {m.id for m in memories if _taught_only_by(m, live, doomed)
                     or (persona is None and _within(_moment(m.created_at), since))}
            feelings = self._calmer_relations(p, persona, since, now)
            if not dry_run and (doomed or facts or feelings):
                p.epoch += 1
                self._remove(p, facts, doomed)
                self._save_relations(p, feelings)
                self._audit_clear(p, since, persona, len(facts), len(doomed), len(feelings))
        return {"turns": len(doomed), "memories": len(facts), "feelings_reset": self._cast_order(feelings),
                "person_deleted": False}

    def _clear_person(self, person_id: str, p: _Person, memories: int, turns: int, *, dry_run: bool) -> dict:
        feelings = self._cast_order(self._relation_ids(p))
        if not dry_run:
            self.delete_person(person_id)
            if person_id == GUEST_ID:
                self._audit_clear(p, None, None, memories, turns, len(feelings))
        return {"turns": turns, "memories": memories, "feelings_reset": feelings,
                "person_deleted": person_id != GUEST_ID}

    @staticmethod
    def _save_relations(p: _Person, relations: dict[str, Relation | None]) -> None:
        for name, relation in relations.items():
            if relation is None:
                p.files.remove_relation(name)
            else:
                p.files.save_relation(name, relation.to_dict())

    @staticmethod
    def _audit_clear(p: _Person, since: datetime | None, persona: str | None, memories: int, turns: int,
                     feelings: int) -> None:
        p.files.audit(f"{_iso(_now())} scope=clear since={_iso(since) if since else 'all'} persona={persona or 'all'} "
                      f"memories={memories} turns={turns} feelings={feelings}")

    def _calmer_relations(self, p: _Person, persona: str | None, since: datetime | None,
                          now: datetime) -> dict[str, Relation | None]:
        stored = self._relation_ids(p)
        names = stored if persona is None else [n for n in (_relation_file(persona),) if n in stored]
        changes: dict[str, Relation | None] = {}
        for name in names:
            if since is None:
                changes[name] = None
                continue
            relation = _relation(name, p.files.relation(name))
            calmer = forget_since(relation, since, now, self._sensitivity(name))
            if calmer != relation:
                changes[name] = calmer
        return changes

    def _sensitivity(self, persona_id: str) -> Any:
        return next((c.get("sensitivity") for c in self._characters() if _relation_file(c["id"]) == persona_id), None)

    def _cast_order(self, persona_ids: Iterable[str]) -> list[str]:
        order = {_relation_file(c["id"]): i for i, c in enumerate(self._characters())}
        return sorted(persona_ids, key=lambda i: (order.get(i, len(order)), i))


    def list_memories(self, person_id: str) -> list[Memory]:
        p = self._existing(person_id)
        if p is None:
            return []
        with p.lock:
            return [replace(m, source_turns=list(m.source_turns)) for m in self._memories(p)]

    async def _embed_one(self, text: str) -> np.ndarray | None:
        try:
            return unit((await self.llm.embed([text]))[0])
        except LLMError:
            return None

    async def add_memory(self, person_id: str, text: str, category: str = "otros") -> Memory:
        p = self._require(person_id)
        sentence = memory_text(str(text or ""))
        if not sentence:
            raise ValueError("El recuerdo está vacío")
        vec = await self._embed_one(sentence)
        now = _iso(_now())
        memory = Memory(id=new_memory_id(), text=sentence, category=normalise_category(category), created_at=now,
                        updated_at=now)
        with p.lock:
            if not p.files.profile_path.exists():
                raise KeyError(f"No existe la persona {person_id!r}")
            p.files.save_memories([*self._memories(p), memory])
            if vec is not None:
                p.cache.put(self._key(sentence), vec)
        return replace(memory)

    async def update_memory(self, person_id: str, memory_id: str, text: str) -> Memory | None:
        p = self._existing(person_id)
        sentence = memory_text(str(text or ""))
        if not sentence:
            raise ValueError("El recuerdo está vacío")
        if p is None or not any(m.id == memory_id for m in self.list_memories(person_id)):
            return None
        vec = await self._embed_one(sentence)
        with p.lock:
            memories = self._memories(p)
            index = next((i for i, m in enumerate(memories) if m.id == memory_id), None)
            if index is None:
                return None
            p.epoch += 1
            memories[index] = replace(memories[index], text=sentence, updated_at=_iso(_now()))
            p.files.save_memories(memories)
            if vec is not None:
                p.cache.put(self._key(sentence), vec)
            self._prune(p)
            return replace(memories[index])

    def delete_memory(self, person_id: str, memory_id: str) -> bool:
        p = self._existing(person_id)
        if p is None:
            return False
        with p.lock:
            memories = self._memories(p)
            kept = [m for m in memories if m.id != memory_id]
            if len(kept) == len(memories):
                return False
            p.epoch += 1
            p.files.save_memories(kept)
            self._prune(p)
            return True
