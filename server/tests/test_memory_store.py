import asyncio
import hashlib
import json
import re
import time
from datetime import datetime, timedelta

import numpy as np
import pytest

from fakes import LEGACY_PERSONAS
from jotahcron.config import load_config
from jotahcron.interfaces import Relation
from jotahcron.llm import LLMError, LLMUnavailable
from jotahcron.memory import build_memory, forgetting, store
from jotahcron.memory.memfile import CATEGORIES
from jotahcron.memory.textutil import fold, words


class FakeLLM:

    def __init__(self, dims: int = 512):
        self.dims = dims
        self.replies: list = []
        self.chat_calls: list[list[dict]] = []
        self.embed_calls: list[list[str]] = []
        self.embed_error: Exception | None = None
        self.chat_gate: asyncio.Event | None = None
        self.chat_started = asyncio.Event()

    def vector(self, text: str) -> list[float]:
        v = np.zeros(self.dims)
        for w in words(text):
            v[int(hashlib.sha1(w.encode()).hexdigest(), 16) % self.dims] += 1
        return v.tolist()

    async def embed(self, texts):
        self.embed_calls.append(list(texts))
        if self.embed_error:
            raise self.embed_error
        return [self.vector(t) for t in texts]

    async def chat_json(self, messages, schema, *, role="memory", **kw):
        assert role == "memory"
        self.chat_calls.append(messages)
        self.chat_started.set()
        if self.chat_gate is not None:
            await self.chat_gate.wait()
        reply = self.replies.pop(0) if self.replies else {}
        if isinstance(reply, Exception):
            raise reply
        return reply(messages) if callable(reply) else reply


def facts(*items):
    reply = {c: [] for c in CATEGORIES}
    for text, category in items:
        reply[category].append(text)
    return reply


@pytest.fixture
def cfg(tmp_path):
    cfg = load_config(tmp_path / "no-config.json", persist=False)
    cfg.patch({"memory": {"kb_dir": str(tmp_path / "kb")}, "personas": LEGACY_PERSONAS})
    return cfg


@pytest.fixture
def llm():
    return FakeLLM()


@pytest.fixture
def mem(cfg, llm):
    return build_memory(cfg, llm)


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = datetime(2026, 11, 21, 10, 0, 0)

        def tick(self, seconds=1.0):
            self.now += timedelta(seconds=seconds)

    c = Clock()
    monkeypatch.setattr(store, "_now", lambda: c.now)
    return c


def kb_hits(root, *needles):
    hits = []
    for path in root.rglob("*"):
        if path.is_file():
            content = fold(path.read_bytes().decode("utf-8", "ignore"))
            hits += [(str(path), n) for n in needles if re.search(r"" + re.escape(fold(n)) + r"", content)]
    return hits


async def chat(mem, pid, *pairs):
    for user, assistant in pairs:
        await mem.log_turn(pid, "user", user)
        if assistant:
            await mem.log_turn(pid, "assistant", assistant)


def test_people_slugs_and_matching(mem, cfg):
    guest = mem.guest()
    assert guest.id == "invitado" and guest.is_guest
    mario = mem.get_or_create_person("Mario")
    assert mario.id == "mario" and mario.name == "Mario" and not mario.is_guest
    assert mem.get_or_create_person("MARIO").id == "mario"
    assert mem.get_or_create_person("  mario! ").id == "mario"
    (cfg.path("memory.kb_dir") / "people" / "luis").mkdir()
    assert mem.get_or_create_person("Luis").id == "luis-2"
    assert mem.get_or_create_person("Con").id == "con-2"
    assert mem.get_or_create_person("Invitado").id == "invitado-2"
    assert {p.id for p in mem.list_people()} >= {"invitado", "mario", "con-2", "invitado-2"}
    assert mem.list_people()[-1].is_guest
    assert mem.get_person("nadie") is None and mem.get_person("../etc") is None
    with pytest.raises(ValueError):
        mem.get_or_create_person("  ")
    profile = json.loads((cfg.path("memory.kb_dir") / "people" / "mario" / "profile.json").read_text("utf-8"))
    assert profile["name"] == "Mario"


async def test_delete_person_removes_everything(mem, cfg, llm):
    ana = mem.get_or_create_person("Ana")
    await mem.log_turn(ana.id, "user", "mi clave secreta es zanahoria")
    await mem.add_memory(ana.id, "Su clave es zanahoria.")
    mem.delete_person(ana.id)
    assert mem.get_person(ana.id) is None
    assert kb_hits(cfg.path("memory.kb_dir"), "zanahoria") == []
    with pytest.raises(KeyError):
        await mem.log_turn(ana.id, "user", "hola")


async def test_log_and_recent_turns(mem, clock, cfg):
    pid = mem.get_or_create_person("Ana").id
    ids = []
    for i in range(5):
        ids.append((await mem.log_turn(pid, "user" if i % 2 == 0 else "assistant", f"mensaje {i}")).id)
        clock.tick(0)
    assert ids == sorted(ids) and len(set(ids)) == 5
    recent = mem.recent_turns(pid, 3)
    assert [t.text for t in recent] == ["mensaje 2", "mensaje 3", "mensaje 4"]
    assert mem.recent_turns(pid, 0) == [] and mem.recent_turns("nadie") == []
    day = cfg.path("memory.kb_dir") / "people" / pid / "turns" / "2026-11-21.jsonl"
    rows = [json.loads(line) for line in day.read_text("utf-8").splitlines()]
    assert [r["text"] for r in rows] == [f"mensaje {i}" for i in range(5)]
    with pytest.raises(ValueError):
        await mem.log_turn(pid, "system", "x")


async def test_turn_ids_stay_monotonic_when_the_clock_goes_back(mem, clock):
    pid = mem.guest().id
    first = await mem.log_turn(pid, "user", "uno")
    clock.tick(-3600)
    second = await mem.log_turn(pid, "user", "dos")
    assert second.id > first.id
    assert [t.text for t in mem.recent_turns(pid)] == ["uno", "dos"]


def test_torn_last_line_is_ignored(mem, cfg):
    pid = mem.get_or_create_person("Ana").id
    folder = cfg.path("memory.kb_dir") / "people" / pid / "turns"
    folder.mkdir(parents=True)
    good = {"id": "20261121-100000-000", "ts": "2026-11-21T10:00:00", "role": "user", "text": "hola"}
    (folder / "2026-11-21.jsonl").write_text(json.dumps(good) + '\n{"id": "2026', encoding="utf-8")
    assert [t.text for t in mem.recent_turns(pid)] == ["hola"]


async def test_recall_ranks_facts_first_then_dated_turns(mem, clock, cfg):
    pid = mem.get_or_create_person("Mario").id
    for text in ("Su perro se llama Toby.", "Le gusta el café sin azúcar.", "Su hermana se llama Ana."):
        await mem.add_memory(pid, text)
    clock.now = datetime(2026, 11, 3, 18, 0)
    await mem.log_turn(pid, "user", "mi perro se llama Toby y es muy juguetón")
    await mem.log_turn(pid, "user", "mi perro se llama Toby y es muy juguetón")
    clock.now = datetime(2026, 11, 21, 10, 0)
    for i in range(12):
        await mem.log_turn(pid, "user" if i % 2 == 0 else "assistant", f"mi perro come croquetas número {i}")
    out = await mem.recall(pid, "¿cómo se llama mi perro?", k=6)
    assert out[0] == "Su perro se llama Toby."
    assert "Le gusta el café sin azúcar." not in out
    snippets = [line for line in out if "dijo" in line]
    assert snippets == ["El 3 de noviembre dijo: «mi perro se llama Toby y es muy juguetón»"]
    assert not any("croquetas" in line for line in out)
    assert len(out) == len(set(out)) <= 6
    assert await mem.recall(pid, "¿cómo se llama mi perro?", k=1) == ["Su perro se llama Toby."]
    assert await mem.recall("nadie", "hola") == [] and await mem.recall(pid, "  ") == []


async def test_recall_uses_one_embedding_call_and_caches_the_query_turn(mem, llm):
    pid = mem.get_or_create_person("Ana").id
    await mem.add_memory(pid, "Le gusta el café sin azúcar.")
    turn = await mem.log_turn(pid, "user", "¿qué café me gusta tomar?")
    llm.embed_calls.clear()
    await mem.recall(pid, turn.text)
    assert len(llm.embed_calls) == 1 and llm.embed_calls[0] == [turn.text]
    llm.embed_calls.clear()
    await mem.recall(pid, turn.text)
    assert llm.embed_calls == []


async def test_recall_falls_back_to_keywords_when_embeddings_fail(mem, llm):
    pid = mem.get_or_create_person("Ana").id
    await mem.add_memory(pid, "Su perro se llama Toby.")
    await mem.add_memory(pid, "Le gusta el café sin azúcar.")
    llm.embed_error = LLMUnavailable("down")
    assert await mem.recall(pid, "háblame de mi perro") == ["Su perro se llama Toby."]


async def test_recall_is_fast_for_a_few_hundred_items(mem, clock):
    pid = mem.get_or_create_person("Ana").id
    for i in range(200):
        await mem.add_memory(pid, f"Dato número {i} sobre su vida y sus cosas favoritas del tema {i % 17}.")
    for i in range(200):
        await mem.log_turn(pid, "user", f"te cuento algo del día {i} con detalles variados {i % 13}")
        clock.tick()
    await mem.consolidate(pid)
    await mem.recall(pid, "algo del día 50")
    started = time.perf_counter()
    for _ in range(5):
        await mem.recall(pid, "algo del día 50")
    assert (time.perf_counter() - started) / 5 < 0.15


async def test_core_profile_is_stable_and_capped(mem, clock):
    pid = mem.get_or_create_person("Mario").id
    for text, category in [("Le gusta el café.", "gustos"), ("Tiene un perro.", "familia"),
                           ("Nació en Cusco.", "identidad"), ("Juega ajedrez.", "gustos")]:
        await mem.add_memory(pid, text, category)
        clock.tick()
    assert mem.core_profile(pid) == ["Se llama Mario.", "Nació en Cusco.", "Le gusta el café.", "Tiene un perro.",
                                     "Juega ajedrez."]
    assert mem.core_profile(pid, max_items=2) == ["Se llama Mario.", "Nació en Cusco."]
    assert mem.core_profile(mem.guest().id) == []


async def test_consolidate_extracts_cleans_and_records_sources(mem, llm, clock):
    pid = mem.get_or_create_person("Mario").id
    await chat(mem, pid,
               ("hola, me llamo Mario", "¡Hola Mario!"),
               ("me encanta el café sin azúcar", "A mí me gusta el jazz."),
               ("y juego fútbol los sábados", "¡Qué bien!"))
    llm.replies = [facts(
        ("Mario se llama Mario.", "identidad"),
        ("Le encanta el café sin azúcar.", "gustos"),
        ("le encanta el cafe sin azucar", "gustos"),
        ("A Marina le gusta el jazz.", "gustos"),
        ("Le gusta el jazz.", "gustos"),
        ("Es alérgico a las nueces.", "salud"),
        ("¿Juega fútbol?", "gustos"),
        ("", "otros"),
        ("Juega fútbol los sábados.", "rutina"),
    )]
    added = await mem.consolidate(pid)
    assert [(m.text, m.category) for m in added] == [
        ("Se llama Mario.", "identidad"), ("Le encanta el café sin azúcar.", "gustos"),
        ("Juega fútbol los sábados.", "rutina")]
    turns = {t.text: t.id for t in mem.recent_turns(pid)}
    by_text = {m.text: m for m in mem.list_memories(pid)}
    assert by_text["Le encanta el café sin azúcar."].source_turns == [turns["me encanta el café sin azúcar"]]
    assert by_text["Juega fútbol los sábados."].source_turns == [turns["y juego fútbol los sábados"]]
    prompt = llm.chat_calls[0][-1]["content"]
    assert prompt.startswith("Usuario: hola, me llamo Mario") and "Marina: A mí me gusta el jazz." in prompt
    assert await mem.consolidate(pid) == [] and len(llm.chat_calls) == 1


async def test_consolidate_batches_dedupes_and_supersedes(mem, llm, clock):
    pid = mem.get_or_create_person("Ana").id
    for i in range(10):
        said = "ahora vivo en Cusco" if i >= 8 else "vivo en Lima y me gusta el café"
        await mem.log_turn(pid, "user", f"{said}, mensaje {i}")
        await mem.log_turn(pid, "assistant", "Entiendo.")
    llm.replies = [
        facts(("Vive en Lima.", "otros"), ("Le gusta el café sin azúcar.", "gustos")),
        facts(("Le gusta el café sin azúcar.", "gustos"), ("Le gusta mucho el café sin azúcar.", "gustos")),
        facts(("Vive en Cusco.", "otros")),
    ]
    changed = await mem.consolidate(pid)
    assert len(llm.chat_calls) == 3
    assert all(len([ln for ln in call[-1]["content"].splitlines() if not ln.startswith("(antes)")]) <= 8
               for call in llm.chat_calls)
    assert llm.chat_calls[1][-1]["content"].splitlines()[0] == "(antes) Marina: Entiendo."
    memories = mem.list_memories(pid)
    assert sorted(m.text for m in memories) == ["Le gusta el café sin azúcar.", "Vive en Cusco."]
    lima_id = next(m.id for m in changed if m.text == "Vive en Lima.")
    cusco = next(m for m in memories if m.text == "Vive en Cusco.")
    assert cusco.id == lima_id
    coffee = next(m for m in memories if m.text.startswith("Le gusta"))
    assert len(coffee.source_turns) > 2


async def test_consolidate_is_safe_to_cancel(mem, llm, cfg):
    pid = mem.get_or_create_person("Ana").id
    await chat(mem, pid, ("me gusta el té verde", "¡Rico!"))
    llm.chat_gate = asyncio.Event()
    llm.replies = [facts(("Le gusta el té verde.", "gustos"))]
    task = asyncio.create_task(mem.consolidate(pid))
    await llm.chat_started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    folder = cfg.path("memory.kb_dir") / "people" / pid
    assert mem.list_memories(pid) == [] and not (folder / "state.json").exists()
    llm.chat_gate = None
    llm.replies = [facts(("Le gusta el té verde.", "gustos"))]
    assert [m.text for m in await mem.consolidate(pid)] == ["Le gusta el té verde."]
    assert json.loads((folder / "state.json").read_text("utf-8"))["cursor"] == mem.recent_turns(pid)[-1].id


async def test_consolidate_cancelled_while_embedding(mem, llm):
    pid = mem.get_or_create_person("Ana").id
    await chat(mem, pid, ("me gusta el té verde", None))
    gate = asyncio.Event()
    original = llm.embed

    async def slow_embed(texts):
        await gate.wait()
        return await original(texts)

    llm.embed = slow_embed
    llm.replies = [facts(("Le gusta el té verde.", "gustos"))]
    task = asyncio.create_task(mem.consolidate(pid))
    await llm.chat_started.wait()
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert mem.list_memories(pid) == []


async def test_consolidate_never_writes_what_was_forgotten_meanwhile(mem, llm, cfg):
    pid = mem.get_or_create_person("Ana").id
    await chat(mem, pid, ("me gusta el té verde", "Anotado."), ("mi pin es 7391", "Vale."))
    llm.chat_gate = asyncio.Event()
    llm.replies = [facts(("Le gusta el té verde.", "gustos"), ("Su pin es 7391.", "otros"))]
    task = asyncio.create_task(mem.consolidate(pid))
    await llm.chat_started.wait()
    result = await mem.forget(pid, "olvida eso")
    assert result.forgotten_turns == 2
    llm.chat_gate.set()
    assert await task == []
    assert kb_hits(cfg.path("memory.kb_dir"), "7391") == []
    llm.chat_gate = None
    llm.replies = [facts(("Le gusta el té verde.", "gustos"))]
    assert [m.text for m in await mem.consolidate(pid)] == ["Le gusta el té verde."]
    assert "7391" not in llm.chat_calls[-1][-1]["content"]


async def test_consolidate_degrades_on_llm_errors(mem, llm, cfg):
    pid = mem.get_or_create_person("Ana").id
    await chat(mem, pid, ("me gusta el té verde", None))
    state = cfg.path("memory.kb_dir") / "people" / pid / "state.json"
    llm.replies = [LLMUnavailable("down")]
    assert await mem.consolidate(pid) == [] and not state.exists()
    llm.replies = [LLMError("bad json"), LLMError("bad json")]
    assert await mem.consolidate(pid) == [] and await mem.consolidate(pid) == []
    assert json.loads(state.read_text("utf-8"))["failures"] == 2
    llm.replies = [LLMError("bad json")]
    assert await mem.consolidate(pid) == []
    assert json.loads(state.read_text("utf-8")) == {"cursor": mem.recent_turns(pid)[-1].id}
    llm.embed_error = LLMUnavailable("down")
    await mem.log_turn(pid, "user", "tengo un gato llamado Michi")
    llm.replies = [facts(("Tiene un gato llamado Michi.", "familia"))]
    assert [m.text for m in await mem.consolidate(pid)] == ["Tiene un gato llamado Michi."]


async def test_hand_edited_memories_file(mem, llm, cfg):
    pid = mem.get_or_create_person("Mario").id
    kept = await mem.add_memory(pid, "Le gusta el café.", "gustos")
    doomed = await mem.add_memory(pid, "Odia el brócoli.", "gustos")
    path = cfg.path("memory.kb_dir") / "people" / pid / "memories.md"
    cache = cfg.path("memory.kb_dir") / ".cache" / pid
    assert len(list(cache.glob("*.f32"))) == 2
    text = path.read_text("utf-8")
    lines = [ln for ln in text.splitlines() if "brócoli" not in ln]
    lines = [ln.replace("Le gusta el café.", "Le gusta el café con canela.") for ln in lines]
    lines += ["", "## Salud", "", "- tiene asma leve", "Es alérgico a la penicilina"]
    path.write_text("\n".join(lines), encoding="utf-8")
    memories = mem.list_memories(pid)
    assert [(m.text, m.category) for m in memories] == [
        ("Le gusta el café con canela.", "gustos"), ("Tiene asma leve.", "salud"),
        ("Es alérgico a la penicilina.", "salud")]
    assert memories[0].id == kept.id and doomed.id not in {m.id for m in memories}
    assert all("id=" in ln for ln in path.read_text("utf-8").splitlines() if ln.startswith("- "))
    assert len(list(cache.glob("*.f32"))) == 0
    out = await mem.recall(pid, "¿con qué tomo el café?")
    assert out[0] == "Le gusta el café con canela."
    assert mem.get_person(pid).memory_count == 3
    assert kb_hits(cfg.path("memory.kb_dir"), "brócoli") == []


def test_memories_file_saved_as_windows_ansi(mem, cfg):
    pid = mem.get_or_create_person("Ana").id
    path = cfg.path("memory.kb_dir") / "people" / pid / "memories.md"
    path.write_bytes("## Gustos\n- Le gusta el café y el pingüino de peluche\n".encode("cp1252"))
    assert [m.text for m in mem.list_memories(pid)] == ["Le gusta el café y el pingüino de peluche."]
    assert "pingüino" in path.read_text("utf-8")


async def test_forget_last(mem, llm, cfg):
    pid = mem.get_or_create_person("Ana").id
    await chat(mem, pid, ("me gusta el té verde", "¡Rico!"), ("mi número de cuenta es 4455-QX", "Anotado."))
    llm.replies = [facts(("Le gusta el té verde.", "gustos"), ("Su número de cuenta es 4455-QX.", "otros"))]
    await mem.consolidate(pid)
    turns = mem.recent_turns(pid)
    result = await mem.forget(pid, "olvida lo que te acabo de decir")
    assert result.handled and result.scope == "last" and not result.needs_confirmation
    assert result.forgotten_turns == 2 and result.forgotten_memories == 1
    assert result.removed_turn_ids == [turns[2].id, turns[3].id]
    assert "4455" not in result.spoken_reply and "cuenta" not in result.spoken_reply
    assert [m.text for m in mem.list_memories(pid)] == ["Le gusta el té verde."]
    assert [t.text for t in mem.recent_turns(pid)] == ["me gusta el té verde", "¡Rico!"]
    assert kb_hits(cfg.path("memory.kb_dir"), "4455", "número de cuenta") == []
    log = (cfg.path("memory.kb_dir") / "people" / pid / "forget.log").read_text("utf-8")
    assert "scope=last memories=1 turns=2" in log


async def test_forget_topic_with_search_postcondition(mem, llm, cfg):
    pid = mem.get_or_create_person("Ana").id
    await chat(mem, pid,
               ("tengo diabetes desde los veinte años", "¿Cómo llevas la diabetes?"),
               ("bien, con insulina", "Me alegro."),
               ("me gusta el café sin azúcar", "¡Rico!"))
    llm.replies = [facts(("Tiene diabetes desde los veinte años.", "salud"), ("Le gusta el café sin azúcar.", "gustos"))]
    await mem.consolidate(pid)
    llm.replies = [{"borrar": []}]
    result = await mem.forget(pid, "olvida que tengo diabetes")
    assert result.handled and result.scope == "topic"
    assert result.forgotten_memories == 1 and result.forgotten_turns == 2
    assert "diabetes" not in result.spoken_reply
    assert [m.text for m in mem.list_memories(pid)] == ["Le gusta el café sin azúcar."]
    assert kb_hits(cfg.path("memory.kb_dir"), "diabetes") == []
    assert "me gusta el café sin azúcar" in [t.text for t in mem.recent_turns(pid)]
    assert await mem.recall(pid, "diabetes") == []


async def test_forget_topic_asks_the_llm_only_about_ambiguous_items(mem, llm, cfg):
    pid = mem.get_or_create_person("Ana").id
    await mem.add_memory(pid, "Trabaja como enfermera en un hospital.", "trabajo")
    await mem.add_memory(pid, "Su trabajo queda lejos de casa.", "trabajo")
    await mem.add_memory(pid, "Le gusta el cine.", "gustos")
    llm.chat_calls.clear()
    llm.replies = [{"borrar": [1]}]
    result = await mem.forget(pid, "borra lo que sabes sobre mi trabajo")
    assert result.forgotten_memories == 2
    assert [m.text for m in mem.list_memories(pid)] == ["Le gusta el cine."]
    asked = llm.chat_calls[0][-1]["content"]
    assert "enfermera" in asked and "cine" not in asked and "lejos" not in asked


async def test_forget_topic_asks_about_candidates_sharing_words_first(mem, llm, monkeypatch):
    monkeypatch.setattr(forgetting, "TOPIC_LOW", 0.45)
    pid = mem.get_or_create_person("Ana").id
    await mem.add_memory(pid, "Trabaja como electricista.", "trabajo")
    for noun in ["casa", "perro", "gato", "coche", "barrio", "jardín", "cuarto", "silla", "mesa", "tele", "radio",
                 "bici", "moto", "casa", "casa"]:
        await mem.log_turn(pid, "user", f"mi {noun}")

    def pick(messages):
        lines = messages[-1]["content"].splitlines()[1:]
        return {"borrar": [i for i, line in enumerate(lines, 1) if "electricista" in line]}

    llm.replies = [pick]
    result = await mem.forget(pid, "borra lo de mi trabajo la otra vez")
    assert result.forgotten_memories == 1
    asked = llm.chat_calls[-1][-1]["content"].splitlines()
    assert asked[0] == "Tema: mi trabajo" and "electricista" in asked[1]
    assert len(asked) == 1 + 12 and sum(line.endswith("mi casa") for line in asked) == 1


async def test_forget_topic_without_llm_uses_rules(mem, llm, cfg):
    pid = mem.get_or_create_person("Ana").id
    await mem.add_memory(pid, "Trabaja como enfermera en un hospital.", "trabajo")
    await mem.add_memory(pid, "Le gusta el cine.", "gustos")
    llm.embed_error = LLMUnavailable("down")
    llm.replies = [LLMUnavailable("down")]
    result = await mem.forget(pid, "borra lo que sabes sobre mi trabajo")
    assert result.forgotten_memories == 1
    assert kb_hits(cfg.path("memory.kb_dir"), "enfermera") == []


async def test_forget_topic_with_no_match(mem, llm):
    pid = mem.get_or_create_person("Ana").id
    await mem.add_memory(pid, "Le gusta el cine.")
    result = await mem.forget(pid, "olvida lo de mi coche rojo")
    assert result.handled and result.scope == "topic"
    assert (result.forgotten_memories, result.forgotten_turns, result.removed_turn_ids) == (0, 0, [])
    assert "coche" not in result.spoken_reply and result.spoken_reply
    assert len(mem.list_memories(pid)) == 1


async def test_forget_all_needs_confirmation(mem, llm, cfg, monkeypatch):
    pid = mem.get_or_create_person("Ana").id
    await chat(mem, pid, ("mi color favorito es el turquesa", "¡Bonito!"))
    await mem.add_memory(pid, "Su color favorito es el turquesa.")
    asked = await mem.forget(pid, "olvida todo lo que sabes de mí")
    assert asked.handled and asked.needs_confirmation and asked.confirm_token
    assert asked.forgotten_memories == 0 and len(mem.list_memories(pid)) == 1
    wrong = await mem.forget(pid, "sí", confirm_token="inventado")
    assert wrong.handled and not wrong.forgotten_memories and len(mem.list_memories(pid)) == 1
    done = await mem.forget(pid, "sí", confirm_token=asked.confirm_token)
    assert done.handled and done.scope == "all" and done.forgotten_memories == 1 and done.forgotten_turns == 2
    assert len(done.removed_turn_ids) == 2
    assert mem.list_memories(pid) == [] and mem.recent_turns(pid) == []
    person = mem.get_person(pid)
    assert person is not None and person.name == "Ana" and person.memory_count == 0
    assert kb_hits(cfg.path("memory.kb_dir"), "turquesa") == []
    assert not (cfg.path("memory.kb_dir") / ".cache" / pid).exists()
    replay = await mem.forget(pid, "sí", confirm_token=asked.confirm_token)
    assert replay.handled and replay.forgotten_memories == 0


async def test_forget_all_token_expires(mem, llm, monkeypatch):
    pid = mem.get_or_create_person("Ana").id
    await mem.add_memory(pid, "Le gusta el cine.")
    monkeypatch.setattr(store, "CONFIRM_TTL_S", 0.0)
    asked = await mem.forget(pid, "olvídame")
    done = await mem.forget(pid, "sí", confirm_token=asked.confirm_token)
    assert done.handled and done.forgotten_memories == 0 and len(mem.list_memories(pid)) == 1


async def test_forget_unsure_requests_ask_the_llm(mem, llm):
    pid = mem.get_or_create_person("Ana").id
    await chat(mem, pid, ("ayer hablamos de mi viaje a Cusco", "¡Qué bonito!"))
    llm.replies = [{"alcance": "nada", "tema": ""}]
    assert not (await mem.forget(pid, "olvida lo que hablamos ayer")).handled
    llm.replies = [{"alcance": "tema", "tema": "mi viaje a Cusco"}]
    result = await mem.forget(pid, "olvida lo que hablamos ayer")
    assert result.scope == "topic" and result.forgotten_turns == 1
    llm.replies = [LLMUnavailable("down")]
    assert (await mem.forget(pid, "olvida lo que hablamos ayer")).scope == "last"
    assert not (await mem.forget(pid, "¿qué tiempo hace?")).handled


async def test_adopt_guest(mem, llm, cfg, clock):
    mario = mem.get_or_create_person("Mario").id
    await chat(mem, mario, ("me gusta el ajedrez", "¡Genial!"))
    await mem.add_memory(mario, "Le gusta el ajedrez.", "gustos")
    llm.replies = [facts(("Le gusta el ajedrez.", "gustos"))]
    await mem.consolidate(mario)
    clock.tick(60)
    guest = mem.guest().id
    await chat(mem, guest, ("tengo una gata llamada Luna", "¡Qué lindo!"), ("y me gusta el ajedrez", None))
    llm.replies = [facts(("Tiene una gata llamada Luna.", "familia"), ("Le gusta el ajedrez.", "gustos"))]
    await mem.consolidate(guest)
    await mem.log_turn(guest, "user", "trabajo de noche")
    mem.adopt_guest(mario)
    assert mem.list_memories(guest) == [] and mem.recent_turns(guest) == []
    assert sorted(m.text for m in mem.list_memories(mario)) == ["Le gusta el ajedrez.", "Tiene una gata llamada Luna."]
    assert [t.text for t in mem.recent_turns(mario)][-1] == "trabajo de noche"
    assert len(mem.recent_turns(mario)) == 6
    llm.chat_calls.clear()
    llm.replies = [facts(("Trabaja de noche.", "trabajo"))]
    assert [m.text for m in await mem.consolidate(mario)] == ["Trabaja de noche."]
    assert len(llm.chat_calls) == 1 and "gata" not in llm.chat_calls[0][-1]["content"]
    assert not (cfg.path("memory.kb_dir") / ".cache" / guest).exists()
    mem.adopt_guest(mario)
    mem.adopt_guest(guest)


async def test_panel_methods_keep_the_cache_in_sync(mem, llm, cfg):
    pid = mem.get_or_create_person("Ana").id
    cache = cfg.path("memory.kb_dir") / ".cache" / pid
    memory = await mem.add_memory(pid, "  le gusta el   jazz ", "GUSTOS")
    assert (memory.text, memory.category) == ("Le gusta el jazz.", "gustos")
    assert len(list(cache.glob("*.f32"))) == 1
    updated = await mem.update_memory(pid, memory.id, "Le gusta el jazz de los años cincuenta.")
    assert updated.id == memory.id and updated.text == "Le gusta el jazz de los años cincuenta."
    assert len(list(cache.glob("*.f32"))) == 1
    assert await mem.update_memory(pid, "m-nope", "x") is None
    assert mem.delete_memory(pid, memory.id) and not mem.delete_memory(pid, memory.id)
    assert list(cache.glob("*.f32")) == [] and mem.list_memories(pid) == []
    with pytest.raises(ValueError):
        await mem.add_memory(pid, "   ")
    with pytest.raises(KeyError):
        await mem.add_memory("nadie", "algo")
    assert await mem.add_memory(pid, "Odia <!-- el --> ruido.") and "<!--" not in mem.list_memories(pid)[0].text


async def test_panel_works_when_embeddings_are_down(mem, llm):
    pid = mem.get_or_create_person("Ana").id
    llm.embed_error = LLMUnavailable("down")
    memory = await mem.add_memory(pid, "Le gusta el jazz.")
    assert mem.list_memories(pid)[0].id == memory.id
    llm.embed_error = None
    assert await mem.recall(pid, "me gusta el jazz") == ["Le gusta el jazz."]


def relation_files(cfg, pid):
    folder = cfg.path("memory.kb_dir") / "people" / pid / "personas"
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


def left(persona_id, *, hurt=0.4, times=2, at="2026-11-21T10:00:00", other="jotah"):
    return Relation(persona_id=persona_id, affinity=0.47, hurt=hurt, switched_away=times, last_left_at=at,
                    last_left_for=other, last_active_at=at, updated_at=at,
                    events=[{"ts": at, "type": "left", "other": other}] * times)


async def test_turns_carry_the_character_and_threads_filter_by_it(mem, cfg, clock):
    pid = mem.get_or_create_person("Ana").id
    folder = cfg.path("memory.kb_dir") / "people" / pid / "turns"
    folder.mkdir(parents=True)
    old = {"id": "20261121-090000-000", "ts": "2026-11-21T09:00:00", "role": "user", "text": "hola desde antes"}
    (folder / "2026-11-21.jsonl").write_text(json.dumps(old) + "\n", encoding="utf-8")
    said = [("user", "hola Marina", "marina"), ("assistant", "¡Hola Ana!", "marina"),
            ("user", "quiero hablar con Jotah", "marina"), ("assistant", "Te paso con Jotah.", "marina"),
            ("assistant", "Hola, Ana. Aquí estoy.", "jotah"), ("user", "hola Jotah", "jotah"),
            ("assistant", "Sin personaje.", None)]
    for role, text, persona in said:
        turn = await mem.log_turn(pid, role, text, persona=persona)
        assert turn.persona == persona
        clock.tick()
    assert [t.text for t in mem.recent_turns(pid)] == [old["text"], *(text for _, text, _ in said)]
    assert [t.text for t in mem.recent_turns(pid, persona="jotah")] == [
        "hola desde antes", "Hola, Ana. Aquí estoy.", "hola Jotah", "Sin personaje."]
    assert [t.text for t in mem.recent_turns(pid, 2, persona="marina")] == ["Te paso con Jotah.", "Sin personaje."]
    assert [t.persona for t in mem.recent_turns(pid, 3)] == ["jotah", "jotah", None]
    assert [t.text for t in mem.recent_turns(pid, persona="nadie")] == ["hola desde antes", "Sin personaje."]
    rows = [json.loads(line) for line in (folder / "2026-11-21.jsonl").read_text("utf-8").splitlines()]
    assert rows[1]["persona"] == "marina" and rows[5]["persona"] == "jotah"
    assert "persona" not in rows[0] and "persona" not in rows[-1]
    result = await mem.forget(pid, "olvida eso")
    assert result.forgotten_turns == 2
    assert [t.persona for t in mem.recent_turns(pid)] == [None, "marina", "marina", "marina", "marina", "jotah"]


def test_relation_defaults_and_round_trip(mem, cfg):
    pid = mem.get_or_create_person("Ana").id
    assert mem.get_relation(pid, "marina") == Relation(persona_id="marina")
    assert mem.get_relation("nadie", "marina") == Relation(persona_id="marina")
    assert mem.get_relation(pid, "") == Relation(persona_id="")
    rel = left("marina")
    mem.save_relation(pid, "marina", rel)
    assert mem.get_relation(pid, "marina") == rel
    assert mem.get_relation(pid, "jotah") == Relation(persona_id="jotah")
    assert relation_files(cfg, pid) == ["marina.json"]
    path = cfg.path("memory.kb_dir") / "people" / pid / "personas" / "marina.json"
    assert json.loads(path.read_text("utf-8"))["switched_away"] == 2
    rel.hurt, rel.updated_at = 0.1, None
    mem.save_relation(pid, "marina", rel)
    stored = mem.get_relation(pid, "marina")
    assert stored.hurt == 0.1 and stored.updated_at and rel.updated_at is None
    mem.save_relation(pid, "../../fuera", left("../../fuera"))
    assert mem.get_relation(pid, "../../fuera").switched_away == 2
    assert relation_files(cfg, pid) == ["fuera.json", "marina.json"]
    with pytest.raises(ValueError):
        mem.save_relation(pid, "", rel)
    with pytest.raises(KeyError):
        mem.save_relation("nadie", "marina", rel)
    assert not (cfg.path("memory.kb_dir") / "people" / "nadie").exists()


def test_damaged_or_hand_edited_relation_files(mem, cfg):
    pid = mem.get_or_create_person("Ana").id
    folder = cfg.path("memory.kb_dir") / "people" / pid / "personas"
    folder.mkdir(parents=True)
    (folder / "marina.json").write_text("{\"hurt\": 0.9, \"affin", encoding="utf-8")
    (folder / "jotah.json").write_text("[1, 2]", encoding="utf-8")
    (folder / "raro.json").mkdir()
    for persona_id in ("marina", "jotah", "raro"):
        assert mem.get_relation(pid, persona_id) == Relation(persona_id=persona_id)
    events = [{"ts": f"2026-11-21T10:{i:02d}:00", "type": "left", "other": "jotah", "text": "mi secreto"}
              for i in range(25)]
    (folder / "marina.json").write_text(json.dumps({
        "persona_id": "otra", "affinity": "mucha", "hurt": 7, "switched_away": -3, "last_left_for": 5,
        "updated_at": "2026-11-21T10:00:00", "events": events + ["basura"], "extra": True}), encoding="utf-8")
    rel = mem.get_relation(pid, "marina")
    assert (rel.persona_id, rel.affinity, rel.hurt, rel.switched_away, rel.last_left_for) == (
        "marina", 0.5, 1.0, 0, None)
    assert len(rel.events) == 20 and rel.events[-1] == {"ts": "2026-11-21T10:24:00", "type": "left", "other": "jotah"}
    mem.save_relation(pid, "marina", rel)
    assert kb_hits(folder, "secreto") == []


async def test_forget_all_deletes_the_relations_too(mem, llm, cfg):
    pid = mem.get_or_create_person("Ana").id
    await mem.log_turn(pid, "user", "mi color favorito es el turquesa", persona="marina")
    await mem.log_turn(pid, "assistant", "¡Bonito!", persona="marina")
    await mem.log_turn(pid, "user", "quiero hablar con Jotah", persona="marina")
    await mem.log_turn(pid, "assistant", "Hola, Ana. El turquesa es un color sereno.", persona="jotah")
    llm.replies = [facts(("Su color favorito es el turquesa.", "gustos"))]
    await mem.consolidate(pid)
    mem.save_relation(pid, "marina", left("marina"))
    mem.save_relation(pid, "jotah", left("jotah", hurt=0.0, times=0, other=None))
    for phrase in ("olvida lo que te acabo de decir", "olvida lo de mi coche"):
        assert (await mem.forget(pid, phrase)).handled
        assert relation_files(cfg, pid) == ["jotah.json", "marina.json"]
    asked = await mem.forget(pid, "olvida todo lo que sabes de mí")
    assert relation_files(cfg, pid) == ["jotah.json", "marina.json"]
    done = await mem.forget(pid, "sí", confirm_token=asked.confirm_token)
    assert done.scope == "all" and done.forgotten_memories == 1
    folder = cfg.path("memory.kb_dir") / "people" / pid
    assert not (folder / "personas").exists()
    for persona_id in ("marina", "jotah"):
        assert mem.get_relation(pid, persona_id) == Relation(persona_id=persona_id)
    assert mem.recent_turns(pid) == [] and mem.recent_turns(pid, persona="jotah") == []
    assert kb_hits(cfg.path("memory.kb_dir"), "turquesa", "jotah", "marina") == []
    assert sorted(p.name for p in folder.iterdir()) == ["forget.log", "memories.md", "profile.json", "state.json"]


async def test_adopt_guest_moves_the_relations(mem, cfg, clock):
    mario = mem.get_or_create_person("Mario").id
    guest = mem.guest().id
    mem.save_relation(mario, "marina", left("marina", hurt=0.1, at="2026-11-21T10:00:00"))
    mem.save_relation(mario, "jotah", left("jotah", hurt=0.3, at="2026-11-21T12:00:00"))
    mem.save_relation(guest, "marina", left("marina", hurt=0.6, times=3, at="2026-11-21T10:05:00"))
    mem.save_relation(guest, "jotah", left("jotah", hurt=0.0, at="2026-11-21T09:00:00"))
    mem.save_relation(guest, "luna", left("luna", hurt=0.2, at="2026-11-21T08:00:00"))
    mem.adopt_guest(mario)
    assert (mem.get_relation(mario, "marina").hurt, mem.get_relation(mario, "marina").switched_away) == (0.6, 3)
    assert mem.get_relation(mario, "jotah").hurt == 0.3
    assert mem.get_relation(mario, "luna").hurt == 0.2
    assert relation_files(cfg, guest) == [] and mem.get_relation(guest, "marina") == Relation(persona_id="marina")
    await mem.log_turn(guest, "user", "tengo una gata", persona="jotah")
    mem.adopt_guest(mario)
    assert [(t.text, t.persona) for t in mem.recent_turns(mario, persona="jotah")] == [("tengo una gata", "jotah")]


async def test_delete_person_removes_the_relations(mem, cfg):
    ana = mem.get_or_create_person("Ana").id
    mem.save_relation(ana, "marina", left("marina"))
    mem.delete_person(ana)
    assert not (cfg.path("memory.kb_dir") / "people" / ana).exists()
    assert mem.get_relation(ana, "marina") == Relation(persona_id="marina")
    guest = mem.guest().id
    mem.save_relation(guest, "jotah", left("jotah"))
    mem.delete_person(guest)
    assert relation_files(cfg, guest) == [] and mem.get_person(guest) is not None


async def test_consolidation_ignores_the_character(mem, llm, cfg):
    pid = mem.get_or_create_person("Mario").id
    await mem.log_turn(pid, "user", "me encanta el café sin azúcar", persona="marina")
    await mem.log_turn(pid, "assistant", "¡A mí también!", persona="marina")
    await mem.log_turn(pid, "user", "quiero hablar con Jotah, juego ajedrez con él", persona="marina")
    await mem.log_turn(pid, "assistant", "Hola, Mario. ¿Jugamos ajedrez?", persona="jotah")
    await mem.log_turn(pid, "user", "sí, y los sábados juego fútbol", persona="jotah")
    await mem.log_turn(pid, "assistant", "Sin personaje.", persona="desconocido")
    llm.replies = [facts(("Le encanta el café sin azúcar.", "gustos"), ("Juega ajedrez con Jotah.", "gustos"),
                         ("Juega fútbol los sábados.", "rutina"))]
    added = await mem.consolidate(pid)
    assert len(llm.chat_calls) == 1
    assert [m.text for m in added] == ["Le encanta el café sin azúcar.", "Juega fútbol los sábados."]
    lines = llm.chat_calls[0][-1]["content"].splitlines()
    assert lines[1] == "Marina: ¡A mí también!" and lines[3] == "Jotah: Hola, Mario. ¿Jugamos ajedrez?"
    assert lines[5] == "Marina: Sin personaje."
    cfg.patch({"personas": {"active": "jotah"}})
    assert {m.text for m in mem.list_memories(pid)} == {"Le encanta el café sin azúcar.", "Juega fútbol los sábados."}
    assert "Juega fútbol los sábados." in await mem.recall(pid, "¿qué hago los sábados?")


async def test_recall_reaches_what_was_said_to_the_other_character(mem, cfg, clock):
    pid = mem.get_or_create_person("Ana").id
    await mem.log_turn(pid, "user", "mi perro se llama Toby y es muy juguetón", persona="marina")
    await mem.log_turn(pid, "assistant", "¡Qué lindo!", persona="marina")
    for i in range(6):
        await mem.log_turn(pid, "user" if i % 2 == 0 else "assistant", f"hablemos de libros número {i}",
                           persona="jotah")
    query = "¿cómo se llama mi perro?"
    assert await mem.recall(pid, query) == []
    cfg.patch({"personas": {"active": "jotah"}})
    assert await mem.recall(pid, query) == ["Hoy, más temprano, dijo: «mi perro se llama Toby y es muy juguetón»"]
    assert not any("libros" in line for line in await mem.recall(pid, "hablemos de libros"))


async def test_intents_know_every_character_and_their_aliases(mem):
    for said in ("oye Jotah olvida eso", "Marina borra lo que te dije", "marinna olvida eso", "hota olvídalo"):
        assert mem.is_forget_request(said), said
    assert not mem.is_forget_request("mi mamá borra todo")
    assert mem.detect_identity("hola Jotah soy Ana") == "Ana"
    assert mem.detect_identity("oye marina me llamo Luis") == "Luis"
    result = await mem.forget(mem.guest().id, "oye Jotah olvida eso")
    assert result.handled and result.scope == "last"


async def test_a_single_character_install_behaves_as_before(mem, llm, cfg):
    cfg.patch({"personas": {"active": "luna", "list": [{"id": "luna", "name": "Luna", "gender": "f"}]}})
    pid = mem.get_or_create_person("Ana").id
    await chat(mem, pid, ("me gusta el té verde", "A Luna le encanta el té."))
    assert [t.persona for t in mem.recent_turns(pid, persona="luna")] == [None, None]
    assert mem.is_forget_request("Luna olvida eso") and not mem.is_forget_request("Jotah olvida eso")
    llm.replies = [facts(("Le gusta el té verde.", "gustos"), ("Luna adora el té.", "gustos"))]
    assert [m.text for m in await mem.consolidate(pid)] == ["Le gusta el té verde."]
    assert "Luna: A Luna le encanta el té." in llm.chat_calls[0][-1]["content"]
    cfg.patch({"personas": {"list": []}})
    await chat(mem, pid, ("y tomo café por la mañana", "Anotado."))
    llm.replies = [facts()]
    await mem.consolidate(pid)
    assert "Alma: Anotado." in llm.chat_calls[-1][-1]["content"]
