from __future__ import annotations

import asyncio
import copy
import functools
import importlib
import itertools
import json
import logging
import mimetypes
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StringConstraints
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__, prompts, visuals
from .config import ROOT, Config, load_config
from .hub import Connection, Hub
from .interfaces import ForgetResult, Memory, MemoryStore, Person, Relation, Turn
from .knowledge import KnowledgeBase as DocumentBase
from .llm import LLMError, OllamaClient
from .personas import ORB, PORTRAIT_SUFFIXES, find_portrait, portrait_url
from .phone import PhoneLink, RemoteGuard, is_remote, qr_data_uri
from .viewer import VIEWER_SCOPE, ViewerLink
from .session import Session, memory_event
from .text import fold
from .verticals import VerticalState
from .voiceprint import VoiceGate, load_speaker_model

log = logging.getLogger(__name__)

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("model/gltf-binary", ".vrm")
mimetypes.add_type("image/webp", ".webp")

GUEST_ID = "invitado"
NO_PROVIDER = {
    "stt": "No hay reconocimiento de voz local: el dispositivo puede usar el del navegador o escribir.",
    "tts": "No hay voz local: el dispositivo leerá las respuestas con la voz del navegador.",
}
HTTP_ERRORS_ES = {404: "No encontrado", 405: "Método no permitido"}
PROVIDER_LOAD_DELAY_S = 0.5
CLEAR_RANGES = {"1h": timedelta(hours=1), "24h": timedelta(hours=24), "7d": timedelta(days=7),
                "30d": timedelta(days=30), "all": None}
NO_HISTORY = "La memoria no está disponible, así que no hay historial que ver ni que borrar."
MEMORY_OFF = ("La memoria está apagada: los personajes solo recuerdan la conversación desde que se abrió jotahcron, "
              "y no guardan nada sobre ti.")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class NullMemory:

    name = "NullMemory"
    MAX_TURNS_PER_PERSON = 200

    def __init__(self) -> None:
        now = _now()
        self._people: dict[str, Person] = {GUEST_ID: Person(GUEST_ID, "Invitado", now, now, is_guest=True)}
        self._turns: dict[str, list[Turn]] = {}
        self._memories: dict[str, dict[str, Memory]] = {}
        self._relations: dict[str, dict[str, Relation]] = {}
        self._ids = itertools.count(1)

    def list_people(self) -> list[Person]:
        return list(self._people.values())

    def get_person(self, person_id: str) -> Person | None:
        return self._people.get(person_id)

    def get_or_create_person(self, name: str) -> Person:
        person_id = re.sub(r"[^a-z0-9]+", "-", fold(name)).strip("-") or "persona"
        if person_id not in self._people:
            now = _now()
            self._people[person_id] = Person(person_id, name.strip(), now, now)
        return self._people[person_id]

    def guest(self) -> Person:
        return self._people[GUEST_ID]

    def adopt_guest(self, person_id: str) -> None:
        self._turns.setdefault(person_id, []).extend(self._turns.pop(GUEST_ID, []))
        self._memories.setdefault(person_id, {}).update(self._memories.pop(GUEST_ID, {}))
        mine = self._relations.setdefault(person_id, {})
        for persona_id, relation in self._relations.pop(GUEST_ID, {}).items():
            mine.setdefault(persona_id, relation)

    def delete_person(self, person_id: str) -> None:
        self._turns.pop(person_id, None)
        self._memories.pop(person_id, None)
        self._relations.pop(person_id, None)
        if person_id != GUEST_ID:
            self._people.pop(person_id, None)

    async def log_turn(self, person_id: str, role: str, text: str, persona: str | None = None) -> Turn:
        turn = Turn(f"n{next(self._ids)}", _now(), role, text, persona=persona or None)
        turns = self._turns.setdefault(person_id, [])
        turns.append(turn)
        del turns[: -self.MAX_TURNS_PER_PERSON]
        return turn

    def recent_turns(self, person_id: str, limit: int = 12, persona: str | None = None) -> list[Turn]:
        turns = self._turns.get(person_id, [])
        if persona:
            turns = [t for t in turns if t.persona is None or t.persona == persona]
        return list(turns[-limit:]) if limit > 0 else []

    def get_relation(self, person_id: str, persona_id: str) -> Relation:
        relation = self._relations.get(person_id, {}).get(persona_id)
        return copy.deepcopy(relation) if relation is not None else Relation(persona_id=persona_id)

    def save_relation(self, person_id: str, persona_id: str, relation: Relation) -> None:
        self._relations.setdefault(person_id, {})[persona_id] = copy.deepcopy(relation)

    def core_profile(self, person_id: str, max_items: int = 12) -> list[str]:
        return [m.text for m in self._memories.get(person_id, {}).values()][:max_items]

    async def recall(self, person_id: str, query: str, k: int = 6) -> list[str]:
        return []

    async def consolidate(self, person_id: str) -> list[Memory]:
        return []

    def detect_identity(self, text: str) -> str | None:
        return None

    def is_forget_request(self, text: str) -> bool:
        return False

    async def forget(self, person_id: str, utterance: str, *, confirm_token: str | None = None) -> ForgetResult:
        return ForgetResult(handled=False)

    def list_memories(self, person_id: str) -> list[Memory]:
        return list(self._memories.get(person_id, {}).values())

    async def add_memory(self, person_id: str, text: str, category: str = "otros") -> Memory:
        now = _now()
        memory = Memory(f"m{next(self._ids)}", text, category, now, now)
        self._memories.setdefault(person_id, {})[memory.id] = memory
        return memory

    async def update_memory(self, person_id: str, memory_id: str, text: str) -> Memory | None:
        memory = self._memories.get(person_id, {}).get(memory_id)
        if memory is not None:
            memory.text, memory.updated_at = text, _now()
        return memory

    def delete_memory(self, person_id: str, memory_id: str) -> bool:
        return self._memories.get(person_id, {}).pop(memory_id, None) is not None


def _slot(provider: Any, *, loading: bool) -> dict:
    return {"ok": provider is not None, "name": getattr(provider, "name", None) if provider else None,
            "loading": loading, "error": None}


class Runtime:

    def __init__(self, cfg: Config, *, llm: Any, stt: Any, tts: Any, memory: MemoryStore | None,
                 warmup: bool, web_dir: Path, characters_dir: Path, voice_dir: Any = "auto", speaker: Any = "auto"):
        self.cfg = cfg
        self.owns_llm = llm is None
        self.llm = llm or OllamaClient(cfg)
        self.hub = Hub()
        self.session = Session(cfg, self.hub, self.llm, memory or NullMemory(), stt=stt, tts=tts,
                               avatars_dir=web_dir / "avatars", characters_dir=characters_dir)
        self.knowledge = DocumentBase(cfg, embed=self.llm.embed) if hasattr(self.llm, "embed") else None
        self.session.knowledge = self.knowledge
        real = hasattr(self.llm, "embed")
        self.voice = VoiceGate(cfg, self.hub, self.session,
                               folder=(cfg.path("audio.voice_dir") if real and cfg.get("audio.voice_dir") else None)
                               if voice_dir == "auto" else voice_dir,
                               load_model=(load_speaker_model if real else None) if speaker == "auto" else speaker)
        self.session._system_prompt = prompts.drawings_prompt(
            self.session._system_prompt, lambda: cfg.get("visuals.enabled", True) is not False)
        self.verticals = VerticalState(cfg, names=lambda persona_id: self.session.personas.name_of(persona_id))
        self.verticals.check()
        self.session.verticals = self.verticals
        self.session._system_prompt = prompts.vertical_prompt(
            self.session._system_prompt,
            lambda persona: self.verticals.prompt_block((persona or self.session.personas.active).id))
        self.web_dir = web_dir
        self.characters_dir = characters_dir
        self.warmup = warmup
        self.calibrating = False
        self.started_at = time.monotonic()
        self.memory_enabled = bool(cfg.get("memory.enabled", False))
        load_memory = memory is None and self.memory_enabled
        self._must_load = {"memory": load_memory, "stt": stt is None, "tts": tts is None}
        self.providers: dict[str, dict] = {
            "llm": {"ok": False, "chat": None, "memory": None, "error": None, "loading": True},
            "stt": _slot(stt, loading=stt is None),
            "tts": _slot(tts, loading=tts is None),
            "memory": {**_slot(memory, loading=load_memory),
                       "name": type(memory).__name__ if memory is not None else None},
        }
        self._speech_generation = {"stt": 0, "tts": 0}
        self._tasks: set[asyncio.Task] = set()
        self._vision: dict[str, Any] = {"available": False, "model": None, "reason": "Comprobando los modelos…"}
        self.phone: PhoneLink | None = None
        self.viewer: ViewerLink | None = None


    async def start(self) -> None:
        self.session.start()
        if self.session.tts is not None:
            self.spawn(self.session.preload_voices())
        self.spawn(self._load_providers())
        self.voice.start(delay_s=PROVIDER_LOAD_DELAY_S)
        if self.knowledge is not None and self.knowledge.has_documents():
            self.spawn(self._index_documents())

    async def _index_documents(self) -> None:
        status = await self.knowledge.refresh()
        log.info("documents in kb/: %d found, %d indexed, %d chunks", status["documents"], status["indexed"],
                 status["chunks"])
        if status["chunks"]:
            self.session.schedule_prime(fresh=True)

    async def stop(self) -> None:
        if self.phone is not None:
            await self.phone.stop()
        if self.viewer is not None:
            await self.viewer.stop()
        for task in list(self._tasks):
            task.cancel()
        await self.session.stop()
        await self.voice.aclose()
        if self.knowledge is not None:
            await self.knowledge.aclose()
        if self.owns_llm:
            await self.llm.aclose()

    def spawn(self, coro: Any) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _load_providers(self) -> None:
        if any(self._must_load.values()):
            await asyncio.sleep(PROVIDER_LOAD_DELAY_S)
        speech = [kind for kind in ("stt", "tts") if self._must_load[kind]]
        speech_task = self.spawn(self.load_speech(speech)) if speech else None
        loads = [self.refresh_llm()]
        if self._must_load["memory"]:
            loads.append(self._load_memory())
        await asyncio.gather(*loads)
        await self.refresh_vision()
        if self.warmup and self.providers["llm"]["ok"]:
            self.providers["llm"]["warm"] = await self.session.prime()
            await self.announce()
        if speech_task is not None:
            await speech_task

    async def _load_memory(self) -> None:
        try:
            module = await asyncio.to_thread(importlib.import_module, "jotahcron.memory")
            store = await asyncio.to_thread(module.build_memory, self.cfg, self.llm)
        except Exception as exc:
            log.exception("memory module unavailable, conversation continues without long-term memory")
            self.providers["memory"] = {"ok": False, "name": NullMemory.name, "loading": False,
                                        "error": f"Memoria no disponible ({exc}); la conversación sigue sin recuerdos."}
        else:
            await self.session.use_memory(store)
            self.providers["memory"] = {"ok": True, "name": type(store).__name__, "loading": False, "error": None}
        await self.announce()

    async def load_speech(self, kinds: list[str]) -> None:
        generations = {}
        for kind in kinds:
            self._speech_generation[kind] += 1
            generations[kind] = self._speech_generation[kind]
            self.providers[kind] = {**self.providers[kind], "loading": True}
        await self.announce()
        try:
            module = await asyncio.to_thread(importlib.import_module, "jotahcron.speech")
        except Exception as exc:
            log.exception("speech module unavailable")
            for kind in kinds:
                await self._set_speech(kind, generations[kind], None, f"No se pudo cargar el módulo de voz: {exc}")
            return
        await asyncio.gather(*(self._build_speech(module, kind, generations[kind]) for kind in kinds))

    async def _build_speech(self, module: Any, kind: str, generation: int) -> None:
        try:
            provider = await asyncio.to_thread(getattr(module, f"build_{kind}"), self.cfg)
            error = None if provider is not None else NO_PROVIDER[kind]
        except Exception as exc:
            log.exception("could not load %s", kind)
            provider, error = None, f"No se pudo cargar {kind.upper()}: {exc}"
        await self._set_speech(kind, generation, provider, error)

    async def _set_speech(self, kind: str, generation: int, provider: Any, error: str | None) -> None:
        if generation != self._speech_generation[kind]:
            return
        setattr(self.session, kind, provider)
        self.providers[kind] = {**_slot(provider, loading=False), "error": error}
        log.info("%s: %s", kind, getattr(provider, "name", None) or error)
        await self.announce()
        if kind == "tts" and provider is not None:
            self.spawn(self.session.preload_voices())
        if kind == "stt" and provider is not None:
            self.session.stt_ready()

    async def refresh_llm(self) -> dict:
        status = await self.llm.status()
        previous = self.providers["llm"]
        current = {**previous, "ok": status["ok"], "chat": status.get("chat"), "memory": status.get("memory"),
                   "error": status.get("error"), "loading": False}
        if current != previous:
            self.providers["llm"] = current
            await self.announce()
        return status

    async def apply_llm_change(self) -> None:
        previous = dict(self.providers["llm"])
        status = await self.refresh_llm()
        if not status["ok"]:
            return
        vision = await self.refresh_vision()
        in_use = {status.get(role) for role in ("chat", "memory", "embed")} | {vision.get("model")}
        unload = getattr(self.llm, "unload", None)
        for name in sorted({previous.get("chat"), previous.get("memory")} - in_use - {None}):
            if unload is not None and await unload(name):
                log.info("unloaded %s: no role uses it any more", name)
        if self.warmup and status.get("chat") != previous.get("chat"):
            self.session.schedule_prime()


    def providers_view(self) -> dict:
        return copy.deepcopy(self.providers)

    async def announce(self) -> None:
        await self.hub.broadcast({"type": "providers", "providers": self.providers_view()})


    async def refresh_vision(self, *, announce: bool = True) -> dict:
        resolve = getattr(self.llm, "resolve", None)
        try:
            if resolve is None:
                raise LLMError("Este cliente del modelo no sabe elegir un modelo con visión.")
            current = {"available": True, "model": await resolve("vision"), "reason": None}
        except LLMError as exc:
            current = {"available": False, "model": None, "reason": str(exc)}
        if current != self._vision:
            self._vision = current
            if announce:
                await self.announce_vision()
        return self.vision_view()

    def vision_view(self) -> dict:
        vision = self.cfg.section("vision")
        return {"enabled": bool(vision.get("enabled", False)), **self._vision, "camera": bool(self.hub.cameras()),
                "max_side": int(vision.get("max_side", 512) or 512),
                "jpeg_quality": float(vision.get("jpeg_quality", 0.8) or 0.8)}

    async def announce_vision(self) -> None:
        await self.hub.broadcast({"type": "vision", "vision": self.vision_view()})

    async def set_camera(self, conn: Connection, on: bool) -> None:
        if conn.role != "device" or conn.remote or conn.camera == on:
            return
        conn.camera = on
        log.info("camera %s on %r", "open" if on else "closed", conn)
        self.session.on_camera_change()
        await self.announce_vision()

    def characters(self) -> dict:
        session = self.session
        layout = {k: v for k, v in session.layout_view().items() if k != "type"}
        return {"persona": session.personas.public(), "personas": session.personas_view(), "awake": session.awake,
                "layout": layout, "stances": session.stances_view()}

    def hello(self) -> dict:
        return {"type": "hello", "server": f"jotahcron/{__version__}", "state": self.session.state,
                "person": self.session.person.to_dict(), **self.characters(),
                "providers": self.providers_view(), "vision": self.vision_view(),
                "phone": {"connected": self.hub.phone_connected()}, "voice": self.voice.view(),
                "vertical": self.verticals.view(),
                "config": {"audio": self.cfg.section("audio"), "display": self.cfg.section("display")}}


    def hears(self, conn: Connection) -> bool:
        return conn.remote or not self.hub.phone_connected()

    async def announce_phone(self) -> None:
        await self.hub.broadcast({"type": "phone", "connected": self.hub.phone_connected()})

    def phone_view(self) -> dict:
        view = self.phone.view() if self.phone is not None else {"state": "off", "error": None}
        return {**view, "connected": self.hub.phone_connected()}

    def viewer_view(self) -> dict:
        view = self.viewer.view() if self.viewer is not None else {"state": "off", "error": None}
        return {**view, "watching": self.hub.count("viewer")}

    def display_message(self) -> dict:
        return {"type": "display", "config": self.cfg.section("display"), "calibrate": self.calibrating}


    async def sync_vertical(self) -> bool:
        message = self.verticals.check()
        if message is None:
            return False
        await self.hub.broadcast(message)
        if self.warmup and self.session._turn is None and self.providers["llm"].get("ok"):
            self.session.schedule_prime(fresh=True)
        return True


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class NameBody(BaseModel):
    name: Text


class TextBody(BaseModel):
    text: Text


class MemoryBody(BaseModel):
    text: Text
    category: str | None = None


class ForgetBody(BaseModel):
    text: Text
    confirm_token: str | None = None


class ClearBody(BaseModel):
    range: Any = None
    persona: Text
    dry_run: bool = False


class CalibrateBody(BaseModel):
    on: bool


class FocusBody(BaseModel):
    mode: str | None = None
    lot: str | None = None
    greet: bool = False


class ActivateBody(BaseModel):
    silent: bool = False


class VoiceTestBody(BaseModel):
    voice: str | None = None
    pitch: float | None = None
    speed: float | None = None


def runtime(request: Request) -> Runtime:
    return request.app.state.runtime


Rt = Annotated[Runtime, Depends(runtime)]
router = APIRouter(prefix="/api")


def _person(rt: Runtime, person_id: str) -> Person:
    person = rt.session.memory.get_person(person_id)
    if person is None:
        raise HTTPException(404, f"No existe la persona «{person_id}».")
    return person


def _remembering(rt: Runtime, person_id: str) -> Person:
    if not rt.session.remembers:
        raise HTTPException(503, MEMORY_OFF)
    return _person(rt, person_id)


def _character(rt: Runtime, persona_id: str) -> str | None:
    if persona_id == "all":
        return None
    if rt.session.personas.get(persona_id) is None:
        raise HTTPException(404, f"No existe el personaje «{persona_id}».")
    return persona_id


def _before(value: str) -> datetime | None:
    if not value.strip():
        return None
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError:
        raise HTTPException(400, f"«{value}» no es una fecha válida: usa el next_before de la página "
                                 "anterior.") from None
    return moment.astimezone().replace(tzinfo=None) if moment.tzinfo else moment


@router.get("/status")
async def get_status(rt: Rt) -> dict:
    ollama = await rt.refresh_llm()
    vision = await rt.refresh_vision()
    return {"state": rt.session.state, "person": rt.session.person.to_dict(), **rt.characters(),
            "providers": rt.providers_view(), "vision": vision,
            "ollama": {"ok": ollama["ok"], "version": ollama.get("version"), "models": ollama.get("models", [])},
            "clients": rt.hub.counts(), "uptime_s": round(time.monotonic() - rt.started_at, 1)}


@router.get("/config")
async def get_config(rt: Rt) -> dict:
    return rt.cfg.data


def _check_vertical_patch(rt: Runtime, section: Any) -> None:
    if not isinstance(section, dict):
        raise HTTPException(400, "«vertical» tiene que ser un objeto.")
    if "active" in section and not rt.verticals.is_known(section["active"]):
        raise HTTPException(400, f"No conozco el modo «{section['active']}».")
    for key in ("scenes", "voice_switch", "handoff"):
        if key in section and not isinstance(section[key], bool):
            raise HTTPException(400, f"«vertical.{key}» tiene que ser true o false.")
    for key in ("scene_min_s", "scene_linger_s", "scene_max_s"):
        value = section.get(key, 0)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 600:
            raise HTTPException(400, f"«vertical.{key}» tiene que ser un número de segundos entre 0 y 600.")
    if "dir" in section and section["dir"] != rt.cfg.get("vertical.dir"):
        raise HTTPException(400, "«vertical.dir» se cambia a mano en config.json y pide reiniciar.")


@router.patch("/config")
async def patch_config(rt: Rt, patch: dict = Body(...)) -> dict:
    if "vertical" in patch:
        _check_vertical_patch(rt, patch["vertical"])
        if isinstance(patch["vertical"].get("active"), str):
            patch["vertical"]["active"] = patch["vertical"]["active"].strip().lower()
    data = rt.cfg.patch(patch)
    if "personas" in patch:
        await rt.session.reload_personas()
        rt.spawn(rt.session.preload_voices())
    if "audio" in patch:
        await rt.session.apply_listen_mode()
        await rt.voice.on_audio_patch(patch["audio"])
    if "display" in patch:
        await rt.hub.broadcast(rt.display_message())
    if "vision" in patch:
        await rt.refresh_vision(announce=False)
        await rt.announce_vision()
    reload = [kind for kind in ("stt", "tts") if kind in patch]
    if reload:
        rt.spawn(rt.load_speech(reload))
    if "llm" in patch:
        rt.spawn(rt.apply_llm_change())
    if "vertical" in patch:
        await rt.sync_vertical()
    return data


@router.get("/people")
async def list_people(rt: Rt) -> dict:
    return {"people": [p.to_dict() for p in rt.session.memory.list_people()], "active": rt.session.person.id}


@router.post("/people")
async def create_person(rt: Rt, body: NameBody) -> dict:
    return rt.session.memory.get_or_create_person(body.name).to_dict()


@router.post("/people/{person_id}/activate")
async def activate_person(rt: Rt, person_id: str) -> dict:
    return (await rt.session.activate(_person(rt, person_id))).to_dict()


@router.delete("/people/{person_id}")
async def delete_person(rt: Rt, person_id: str) -> dict:
    _person(rt, person_id)
    await rt.session.delete_person(person_id)
    return {"ok": True}


@router.get("/people/{person_id}/memories")
async def list_memories(rt: Rt, person_id: str) -> dict:
    _remembering(rt, person_id)
    return {"memories": [m.to_dict() for m in rt.session.memory.list_memories(person_id)]}


@router.post("/people/{person_id}/memories")
async def add_memory(rt: Rt, person_id: str, body: MemoryBody) -> dict:
    _remembering(rt, person_id)
    memory = await rt.session.memory.add_memory(person_id, body.text, body.category or "otros")
    await rt.hub.broadcast(memory_event("added", [memory]))
    return memory.to_dict()


@router.patch("/people/{person_id}/memories/{memory_id}")
async def update_memory(rt: Rt, person_id: str, memory_id: str, body: TextBody) -> dict:
    _remembering(rt, person_id)
    memory = await rt.session.memory.update_memory(person_id, memory_id, body.text)
    if memory is None:
        raise HTTPException(404, "No existe ese recuerdo.")
    await rt.hub.broadcast(memory_event("updated", [memory]))
    return memory.to_dict()


@router.delete("/people/{person_id}/memories/{memory_id}")
async def delete_memory(rt: Rt, person_id: str, memory_id: str) -> dict:
    _remembering(rt, person_id)
    if not rt.session.memory.delete_memory(person_id, memory_id):
        raise HTTPException(404, "No existe ese recuerdo.")
    await rt.hub.broadcast(memory_event("forgotten", [], 1))
    return {"ok": True}


@router.get("/people/{person_id}/turns")
async def list_turns(rt: Rt, person_id: str, limit: Annotated[int, Query(ge=1, le=1000)] = 50) -> dict:
    _person(rt, person_id)
    if not rt.session.remembers:
        return {"turns": [t.to_dict() for t in rt.session.ram_turns(limit)]}
    return {"turns": [t.to_dict() for t in rt.session.memory.recent_turns(person_id, limit=limit)]}


@router.post("/people/{person_id}/forget")
async def forget(rt: Rt, person_id: str, body: ForgetBody) -> dict:
    _remembering(rt, person_id)
    result = await rt.session.memory.forget(person_id, body.text, confirm_token=body.confirm_token)
    if result.handled and not result.needs_confirmation:
        await rt.session.apply_forget(person_id, result)
    return result.to_dict()


@router.post("/people/{person_id}/consolidate")
async def consolidate(rt: Rt, person_id: str) -> dict:
    _remembering(rt, person_id)
    return {"memories": [m.to_dict() for m in await rt.session.consolidate_now(person_id)]}


@router.get("/people/{person_id}/history")
async def get_history(rt: Rt, person_id: str, persona: str = "all", before: str = "",
                      limit: Annotated[int, Query(ge=1, le=1000)] = 50) -> dict:
    person = _remembering(rt, person_id)
    character = _character(rt, persona)
    try:
        page = rt.session.history(person_id, character, before=_before(before), limit=limit)
    except NotImplementedError:
        raise HTTPException(503, NO_HISTORY) from None
    return {"person": person.to_dict(), "persona": persona, **page}


@router.post("/people/{person_id}/clear")
async def clear_history(rt: Rt, person_id: str, body: ClearBody) -> dict:
    _remembering(rt, person_id)
    if not isinstance(body.range, str) or body.range not in CLEAR_RANGES:
        raise HTTPException(422, "Rango no válido: usa 1h, 24h, 7d, 30d o all.")
    character = _character(rt, body.persona)
    try:
        result = await rt.session.clear_history(person_id, CLEAR_RANGES[body.range], character,
                                                dry_run=body.dry_run)
    except NotImplementedError:
        raise HTTPException(503, NO_HISTORY) from None
    return {"range": body.range, "persona": body.persona, "dry_run": body.dry_run, **result}


@router.get("/personas")
async def list_personas(rt: Rt) -> dict:
    return {"active": rt.session.personas.active_id, "personas": rt.session.personas_view()}


@router.post("/personas/{persona_id}/activate")
async def activate_persona(rt: Rt, persona_id: str, body: ActivateBody | None = None) -> dict:
    try:
        return await rt.session.set_persona(persona_id, reason="panel", silent=bool(body and body.silent))
    except KeyError:
        raise HTTPException(404, f"No existe el personaje «{persona_id}».") from None


@router.post("/personas/{persona_id}/voice-test")
async def voice_test(rt: Rt, persona_id: str, body: VoiceTestBody | None = None) -> Response:
    wanted = body.model_dump(exclude_none=True) if body else {}
    try:
        audio = await rt.session.voice_sample(persona_id, **wanted)
    except KeyError:
        raise HTTPException(404, f"No existe el personaje «{persona_id}».") from None
    except Exception as exc:
        log.warning("voice test failed: %s", exc)
        raise HTTPException(500, f"No pude sintetizar la voz: {exc}") from None
    if audio is None:
        raise HTTPException(503, "La voz todavía no está lista: espera a que el indicador TTS se ponga verde.")
    return Response(audio.data, media_type=audio.mime, headers={"Cache-Control": "no-store"})


def _gender(value: Any) -> str | None:
    text = fold(str(value or "").strip())
    if text in ("m", "male", "man", "h", "hombre", "masculino"):
        return "m"
    if text in ("f", "female", "woman", "mujer", "femenino"):
        return "f"
    if text in ("n", "neutral", "neutro", "neutra", "x"):
        return "n"
    return None


def _sidecar_genders(folder: Path) -> dict[str, str]:
    try:
        data = json.loads((folder / "avatars.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    entries = data.get("avatars", data) if isinstance(data, dict) else data
    if isinstance(entries, dict):
        pairs = [(name, value.get("gender") if isinstance(value, dict) else value) for name, value in entries.items()]
    elif isinstance(entries, list):
        pairs = [(e.get("id") or e.get("file"), e.get("gender")) for e in entries if isinstance(e, dict)]
    else:
        pairs = []
    return {str(name).lower(): g for name, value in pairs if name and (g := _gender(value))}


def _portraits(folder: Path, cast: list) -> list[dict]:
    try:
        folders = sorted((d for d in folder.iterdir() if d.is_dir()), key=lambda d: d.name.lower())
    except OSError:
        return []
    by_id = {p.id: p for p in cast}
    order = {p.id: i for i, p in enumerate(cast)}
    folders.sort(key=lambda d: order.get(fold(d.name), len(order)))
    portraits = []
    for d in folders:
        image = find_portrait(d)
        if image is None:
            continue
        owner = by_id.get(fold(d.name))
        name = owner.name if owner else d.name.replace("_", " ").replace("-", " ").capitalize()
        entry = {"id": f"{d.name}/{image.name}", "url": portrait_url(d.name, image.name),
                 "label": f"{name} (retrato)", "kind": "photo"}
        if owner is not None:
            entry.update(gender=owner.gender, persona=owner.id)
        portraits.append(entry)
    return portraits


@router.get("/avatars")
async def list_avatars(rt: Rt) -> dict:
    folder = rt.web_dir / "avatars"
    files = sorted(folder.glob("*.vrm"), key=lambda p: p.name.lower()) if folder.is_dir() else []
    sidecar = _sidecar_genders(folder) if folder.is_dir() else {}
    cast = list(rt.session.personas)
    avatars = _portraits(rt.characters_dir, cast)
    for f in files:
        entry = {"id": f.name, "url": f"/avatars/{f.name}", "label": f.stem.replace("_", " ").replace("-", " "),
                 "kind": "vrm"}
        owner = next((p for p in cast if re.match(rf"{re.escape(p.id)}(?![a-z0-9])", fold(f.stem))), None)
        gender = sidecar.get(f.name.lower()) or sidecar.get(f.stem.lower()) or (owner.gender if owner else None)
        if gender:
            entry["gender"] = gender
        avatars.append(entry)
    avatars.append({"id": ORB, "url": None, "label": "Esfera", "kind": "orb"})
    avatars.append({"id": "procedural", "url": None, "label": "Avatar procedural", "kind": "procedural"})
    return {"avatars": avatars}


@router.get("/vertical")
async def get_vertical(rt: Rt) -> dict:
    await rt.sync_vertical()
    return rt.verticals.view()


@router.post("/vertical/focus")
async def focus_vertical(rt: Rt, body: FocusBody) -> dict:
    mode = (body.mode or "").strip().lower()
    if mode:
        if not rt.verticals.is_known(mode):
            raise HTTPException(400, f"No conozco el modo «{mode}».")
        if rt.verticals.active_id() != mode:
            rt.cfg.patch({"vertical": {"active": mode}})
    await rt.sync_vertical()
    lot = (body.lot or "").strip()
    if lot:
        rt.verticals.notice(lot)
    line = rt.verticals.lots_reply(lot or "mis lotes") if body.greet else None
    if line:
        await rt.session.say(line)
    return {"mode": rt.verticals.active_id(), "lot": rt.verticals.focus(), "said": line}


@router.get("/visuals")
async def list_visuals(rt: Rt) -> dict:
    return {"enabled": rt.cfg.get("visuals.enabled", True) is not False,
            "images": visuals.list_images(visuals.images_folder(rt.cfg))}


@router.get("/voices")
async def list_voices(rt: Rt) -> dict:
    tts = rt.session.tts
    return {"voices": list(await asyncio.to_thread(tts.voices)) if tts is not None else []}


@router.post("/say")
async def say(rt: Rt, body: TextBody) -> dict:
    await rt.session.say(body.text)
    return {"ok": True}


@router.post("/chat")
async def chat(rt: Rt, body: TextBody) -> dict:
    reply, turn_id, error = await rt.session.chat(body.text)
    if error:
        raise HTTPException(503, error)
    return {"reply": reply, "turn": turn_id}


@router.post("/interrupt")
async def interrupt(rt: Rt) -> dict:
    await rt.session.interrupt("button")
    return {"ok": True}


@router.post("/display/calibrate")
async def calibrate(rt: Rt, body: CalibrateBody) -> dict:
    rt.calibrating = body.on
    await rt.hub.broadcast(rt.display_message())
    return {"ok": True}


@router.get("/voice")
async def voice_status(rt: Rt) -> dict:
    return rt.voice.view()


@router.post("/voice/calibrate")
async def voice_calibrate(rt: Rt, body: CalibrateBody) -> dict:
    if body.on:
        await rt.voice.begin()
    else:
        await rt.voice.cancel()
    return rt.voice.view()


@router.delete("/voice")
async def voice_clear(rt: Rt, device: str = "all") -> dict:
    if device not in ("all", "pc", "phone"):
        raise HTTPException(400, "device debe ser all, pc o phone.")
    return await rt.voice.clear(None if device == "all" else device)


@router.get("/phone")
async def phone_status(rt: Rt) -> dict:
    return rt.phone_view()


@router.post("/phone")
async def phone_start(rt: Rt) -> dict:
    if rt.phone is not None:
        await rt.phone.start()
    return rt.phone_view()


LINKS = {"instagram": "https://www.instagram.com/1mj0t4h/", "x": "https://x.com/1mj0t4h",
         "github": "https://github.com/1mj0t4h/jotahcron"}


@router.get("/links")
async def links() -> dict:
    return {"links": [{"id": key, "url": url, "qr": qr_data_uri(url)} for key, url in LINKS.items()]}


@router.get("/viewer")
async def viewer_status(rt: Rt) -> dict:
    return rt.viewer_view()


@router.post("/viewer")
async def viewer_start(rt: Rt) -> dict:
    if rt.viewer is not None:
        await rt.viewer.start()
    return rt.viewer_view()


@router.delete("/viewer")
async def viewer_stop(rt: Rt) -> dict:
    if rt.viewer is not None:
        await rt.viewer.stop()
    return rt.viewer_view()


@router.delete("/phone")
async def phone_stop(rt: Rt) -> dict:
    if rt.phone is not None:
        await rt.phone.stop()
    return rt.phone_view()


def _parse(text: str | None) -> dict | None:
    try:
        message = json.loads(text or "")
    except json.JSONDecodeError:
        return None
    return message if isinstance(message, dict) and isinstance(message.get("type"), str) else None


async def websocket_endpoint(ws: WebSocket) -> None:
    rt: Runtime = ws.app.state.runtime
    await ws.accept()
    if ws.scope.get(VIEWER_SCOPE) is True:
        await _watch(rt, ws)
        return
    conn = rt.hub.add(ws, ws.query_params.get("role", "panel"), remote=is_remote(ws.client.host if ws.client else None))
    phone = conn.remote and conn.role == "device"
    header: dict | None = None
    try:
        await rt.sync_vertical()
        if not await rt.hub.send(conn, rt.hello()):
            return
        if phone:
            await rt.announce_phone()
        while True:
            frame = await ws.receive()
            if frame["type"] == "websocket.disconnect":
                break
            if frame.get("bytes") is not None:
                if header is not None:
                    announced, header = header, None
                    if announced["type"] == "frame":
                        rt.session.on_frame(announced, frame["bytes"])
                    elif announced["type"] == "voice_sample":
                        rt.spawn(rt.voice.on_sample(conn, announced, frame["bytes"]))
                    elif rt.hears(conn) and not rt.voice.calibrating:
                        await rt.session.on_utterance(announced, frame["bytes"], source=conn,
                                                      reply=functools.partial(rt.hub.send, conn))
                continue
            header = None
            message = _parse(frame.get("text"))
            if message is None:
                await rt.hub.send(conn, {"type": "error", "code": "bad_request",
                                         "message": "Mensaje no válido: se esperaba un objeto JSON con «type»."})
            elif message["type"] in ("utterance", "voice_sample"):
                header = message
            elif message["type"] == "frame" and conn.role == "device" and not conn.remote:
                if not message.get("error") and isinstance(message.get("bytes"), int) and message["bytes"] > 0:
                    header = message
                else:
                    rt.session.on_frame(message, None)
            else:
                try:
                    await _dispatch(rt, conn, message)
                except Exception as exc:
                    log.exception("could not handle %s", message.get("type"))
                    await rt.hub.send(conn, {"type": "error", "code": "bad_request", "message": str(exc)})
    except WebSocketDisconnect:
        pass
    finally:
        rt.hub.remove(conn)
        rt.session.forget_drafts(conn)
        await rt.voice.forget(conn)
        await rt.session.on_disconnect(conn.role)
        if conn.camera:
            await rt.announce_vision()
        if phone and not rt.hub.phone_connected():
            await rt.announce_phone()


async def _watch(rt: Runtime, ws: WebSocket) -> None:
    conn = rt.hub.add(ws, "viewer", viewer=True)
    try:
        if not await rt.hub.send(conn, rt.hello()):
            return
        while True:
            frame = await ws.receive()
            if frame["type"] == "websocket.disconnect":
                break
            message = _parse(frame.get("text")) if frame.get("text") is not None else None
            if message is not None and message["type"] == "ping":
                await rt.hub.send(conn, {"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        rt.hub.remove(conn)


async def _dispatch(rt: Runtime, conn: Connection, message: dict) -> None:
    kind, session = message["type"], rt.session
    if kind == "ping":
        await rt.hub.send(conn, {"type": "pong"})
    elif kind == "vad":
        if rt.hears(conn):
            await session.on_vad(bool(message.get("speaking")))
    elif kind == "text":
        source = str(message.get("source") or "panel")
        if source != "browser_stt" or rt.hears(conn):
            await session.on_text(str(message.get("text") or ""), source,
                                  during_reply=bool(message.get("during_reply")))
    elif kind == "interrupt":
        await session.interrupt(str(message.get("reason") or "button"))
    elif kind == "playback":
        if rt.hears(conn):
            session.on_playback(message)
    elif kind == "voice_calibration":
        await rt.voice.on_message(conn, message)
    elif kind == "utterance_cancel":
        await session.on_draft_cancel(message.get("id"), source=conn)
    elif kind == "set_person":
        memory = session.memory
        if message.get("id"):
            person = memory.get_person(str(message["id"]))
        elif str(message.get("name") or "").strip():
            person = memory.get_or_create_person(str(message["name"]).strip())
        else:
            person = None
        if person is None:
            await rt.hub.send(conn, {"type": "error", "code": "bad_request", "message": "No conozco a esa persona."})
        else:
            await session.activate(person)
    elif kind == "camera":
        await rt.set_camera(conn, bool(message.get("on")))
    elif kind == "set_persona":
        try:
            await session.set_persona(str(message.get("id") or ""), reason="panel", silent=bool(message.get("silent")))
        except KeyError:
            await rt.hub.send(conn, {"type": "error", "code": "bad_request", "message": "No conozco a ese personaje."})


@asynccontextmanager
async def _lifespan(app: FastAPI):
    rt: Runtime = app.state.runtime
    await rt.start()
    try:
        yield
    finally:
        await rt.stop()


def _error_response(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


class ImageFiles(StaticFiles):

    async def get_response(self, path: str, scope) -> Any:
        if Path(path).suffix.lower() not in PORTRAIT_SUFFIXES:
            raise StarletteHTTPException(404)
        return await super().get_response(path, scope)

    async def check_config(self) -> None:
        pass


def create_app(cfg: Config | None = None, *, llm: Any = None, stt: Any = None, tts: Any = None,
               memory: MemoryStore | None = None, warmup: bool = True, web_dir: Path | None = None,
               characters_dir: Path | None = None, phone_dir: Path | None = None, hotspot: Any = None,
               voice_dir: Any = "auto", speaker: Any = "auto") -> FastAPI:
    cfg = cfg or load_config()
    web_dir = Path(web_dir) if web_dir else ROOT / "web"
    characters_dir = Path(characters_dir) if characters_dir else web_dir.parent / "characters"
    app = FastAPI(title="jotahcron", version=__version__, lifespan=_lifespan,
                  docs_url=None, redoc_url=None)
    rt = app.state.runtime = Runtime(cfg, llm=llm, stt=stt, tts=tts, memory=memory, warmup=warmup, web_dir=web_dir,
                                     characters_dir=characters_dir, voice_dir=voice_dir, speaker=speaker)
    rt.phone = PhoneLink(cfg, app, folder=phone_dir, hotspot=hotspot)
    rt.viewer = ViewerLink(cfg, app, hotspot=rt.phone.hotspot, folder=rt.phone.folder)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        default = HTTP_ERRORS_ES.get(exc.status_code)
        return _error_response(exc.status_code, default if default and detail in ("Not Found", "Method Not Allowed")
                               else detail)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        problems = "; ".join(f"{'.'.join(str(p) for p in e.get('loc', ()))}: {e.get('msg')}" for e in exc.errors())
        return _error_response(400, f"Petición inválida: {problems}")

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error on %s", request.url.path)
        return _error_response(500, f"Error interno: {exc}")

    @app.middleware("http")
    async def no_store(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    app.add_middleware(RemoteGuard, key=lambda: rt.phone.key() if rt.phone is not None else None)

    app.include_router(router)
    app.add_api_websocket_route("/ws", websocket_endpoint)

    @app.get("/panel", include_in_schema=False)
    async def panel() -> FileResponse:
        page = web_dir / "panel.html"
        if not page.is_file():
            raise HTTPException(404, "Falta web/panel.html.")
        return FileResponse(page)

    @app.get("/visuals/{file}", include_in_schema=False)
    async def visual_file(file: str) -> FileResponse:
        path = visuals.find_image(visuals.images_folder(rt.cfg), file)
        if path is None:
            raise HTTPException(404, "No existe esa imagen.")
        suffix = path.suffix.lower()
        headers = {"Content-Security-Policy": visuals.SVG_POLICY} if suffix == ".svg" else None
        return FileResponse(path, media_type=visuals.IMAGE_TYPES[suffix], headers=headers)

    app.mount("/characters", ImageFiles(directory=characters_dir, check_dir=False), name="characters")
    app.mount("/", StaticFiles(directory=web_dir, html=True, check_dir=False), name="web")
    return app
