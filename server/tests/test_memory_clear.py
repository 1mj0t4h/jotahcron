import asyncio
import hashlib
from datetime import datetime, timedelta

import numpy as np
import pytest

from jotahcron import personas
from fakes import LEGACY_PERSONAS
from jotahcron.config import load_config
from jotahcron.interfaces import Memory, Relation
from jotahcron.memory import build_memory, memfile, store
from jotahcron.memory.textutil import fold, words
from jotahcron.memory.vectors import VectorCache

NOW = datetime(2026, 11, 22, 12, 0, 0)
AGES = {"mes": timedelta(days=40), "quincena": timedelta(days=20), "semana": timedelta(days=3),
        "dia": timedelta(hours=5), "hora": timedelta(minutes=20)}
RANGES = {"1h": timedelta(hours=1), "24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30),
          "all": None}
CAST = ("marina", "jotah", "mateo")
WHO = (*CAST, None)
PERSONAS = (*CAST, None)


class FakeLLM:

    def __init__(self, dims: int = 256):
        self.dims = dims
        self.replies: list = []
        self.chat_gate: asyncio.Event | None = None
        self.chat_started = asyncio.Event()

    async def embed(self, texts):
        out = []
        for text in texts:
            v = np.zeros(self.dims)
            for w in words(text):
                v[int(hashlib.sha1(w.encode()).hexdigest(), 16) % self.dims] += 1
            out.append(v.tolist())
        return out

    async def chat_json(self, messages, schema, **kw):
        self.chat_started.set()
        if self.chat_gate is not None:
            await self.chat_gate.wait()
        return self.replies.pop(0) if self.replies else {}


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
        now = NOW

    c = Clock()
    monkeypatch.setattr(store, "_now", lambda: c.now)
    return c


def code(who, age, role="user"):
    return f"{role[0]}{who or 'todos'}{age}"


def in_range(age, span):
    return RANGES[span] is None or AGES[age] < RANGES[span]


def files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def hits(root, *needles):
    found = []
    for path in root.rglob("*"):
        if path.is_file():
            content = fold(path.read_bytes().decode("utf-8", "ignore"))
            found += [(path.name, n) for n in needles if fold(n) in content]
    return found


FACTS = {
    "kiwi": ("Le gusta el kiwi.", "gustos", "hora", [("marina", "hora")]),
    "gata": ("Tiene una gata llamada Mora.", "familia", "semana", [("jotah", "semana"), ("marina", "hora")]),
    "noche": ("Trabaja de noche.", "trabajo", "dia", [(None, "dia")]),
    "verde": ("Su color favorito es el verde.", "gustos", "semana", []),
    "ajedrez": ("Juega ajedrez los domingos.", "rutina", "mes", [("mateo", "mes")]),
    "sellos": ("Colecciona sellos.", "otros", timedelta(hours=2), ["20200101-000000-000"]),
}
FACTS_GONE = {
    **{("marina", span): {"kiwi"} for span in RANGES},
    **{("jotah", span): set() for span in RANGES},
    **{("mateo", span): set() for span in RANGES}, ("mateo", "all"): {"ajedrez"},
    (None, "1h"): {"kiwi"}, (None, "24h"): {"kiwi", "noche", "sellos"},
    (None, "7d"): {"kiwi", "gata", "noche", "verde", "sellos"},
    (None, "30d"): {"kiwi", "gata", "noche", "verde", "sellos"},
    (None, "all"): set(FACTS),
}
FEELINGS = {
    **{("marina", span): ["marina"] for span in RANGES},
    ("jotah", "1h"): [], **{("jotah", span): ["jotah"] for span in ("24h", "7d", "30d", "all")},
    **{("mateo", span): [] for span in RANGES},
    (None, "1h"): ["marina"], **{(None, span): ["marina", "jotah"] for span in ("24h", "7d", "30d", "all")},
}


def left(at, other):
    return {"ts": at.isoformat(timespec="seconds"), "type": "left", "other": other}


async def seed(mem, clock, cfg, *, warm=False):
    pid = mem.get_or_create_person("Ana").id
    turns = {}
    for age in AGES:
        for offset, who in enumerate(WHO):
            clock.now = NOW - AGES[age] + timedelta(seconds=10 * offset)
            user = await mem.log_turn(pid, "user", f"recuerda esta clave {code(who, age)}", persona=who)
            clock.now += timedelta(seconds=1)
            reply = await mem.log_turn(pid, "assistant", f"vale, guardo {code(who, age, 'assistant')}", persona=who)
            turns[(who, age)] = (user, reply)
    clock.now = NOW
    memories = []
    for key, (text, category, age, sources) in FACTS.items():
        created = (NOW - (AGES[age] if isinstance(age, str) else age)).isoformat(timespec="seconds")
        ids = [s if isinstance(s, str) else turns[s][0].id for s in sources]
        memories.append(Memory(id=f"m{key}", text=text, category=category, created_at=created, updated_at=created,
                               source_turns=ids))
    path = cfg.path("memory.kb_dir") / "people" / pid / "memories.md"
    path.write_text(memfile.render(memories, "Recuerdos de Ana"), encoding="utf-8")
    marina = [left(NOW - AGES["mes"], "jotah"), left(NOW - AGES["semana"], "mateo"),
              left(NOW - timedelta(minutes=30), "jotah"), left(NOW - timedelta(minutes=10), "mateo")]
    mem.save_relation(pid, "marina", Relation(
        persona_id="marina", affinity=0.44, hurt=0.55, switched_away=5, last_left_at=marina[-1]["ts"],
        last_left_for="mateo", last_active_at=marina[-1]["ts"], updated_at=marina[-1]["ts"], events=marina))
    jotah = [left(NOW - AGES["dia"], "marina")]
    mem.save_relation(pid, "jotah", Relation(
        persona_id="jotah", affinity=0.5, hurt=0.05, switched_away=1, last_left_at=jotah[0]["ts"],
        last_left_for="marina", updated_at=jotah[0]["ts"], events=jotah))
    if warm:
        await mem.consolidate(pid)
    return pid, turns


def vector_path(cfg, pid, text):
    return cfg.path("memory.kb_dir") / ".cache" / pid / f"{VectorCache.key('embeddinggemma', text)}.f32"


@pytest.mark.parametrize("span", RANGES)
@pytest.mark.parametrize("persona", PERSONAS)
async def test_clear_every_range(mem, cfg, clock, persona, span):
    pid, turns = await seed(mem, clock, cfg)
    kb = cfg.path("memory.kb_dir")
    gone = {key for key in turns if in_range(key[1], span) and (persona is None or key[0] == persona)}
    gone_facts = FACTS_GONE[(persona, span)]
    whole = persona is None and span == "all"

    before = files(kb)
    preview = mem.clear(pid, within=RANGES[span], persona=persona, dry_run=True)
    assert files(kb) == before
    assert preview == {"turns": 2 * len(gone), "memories": len(gone_facts), "feelings_reset": FEELINGS[(persona, span)],
                       "person_deleted": whole}

    assert mem.clear(pid, within=RANGES[span], persona=persona) == preview
    if whole:
        assert mem.get_person(pid) is None and not (kb / "people" / pid).exists() and not (kb / ".cache" / pid).exists()
        return
    kept = [t for key, pair in turns.items() if key not in gone for t in pair]
    assert [t.id for t in mem.recent_turns(pid, limit=1000)] == sorted(t.id for t in kept)
    assert {m.id for m in mem.list_memories(pid)} == {f"m{k}" for k in FACTS if k not in gone_facts}
    deleted = [code(who, age, role) for who, age in gone for role in ("user", "assistant")]
    deleted += [FACTS[k][0] for k in gone_facts]
    assert hits(kb, *deleted) == []
    log = (kb / "people" / pid / "forget.log").read_text("utf-8")
    assert f"scope=clear since={'all' if span == 'all' else (NOW - RANGES[span]).isoformat()}" in log
    assert f"persona={persona or 'all'} memories={len(gone_facts)} turns={2 * len(gone)}" in log
    assert not any(fold(c) in fold(log) for c in deleted)


@pytest.mark.parametrize("persona", ["marina", None])
async def test_cleared_text_leaves_no_trace_in_files_or_cache(mem, cfg, clock, persona):
    pid, turns = await seed(mem, clock, cfg, warm=True)
    mem.clear(pid, within=RANGES["7d"], persona=persona)
    gone = {key for key in turns if in_range(key[1], "7d") and (persona is None or key[0] == persona)}
    gone_facts = FACTS_GONE[(persona, "7d")]
    deleted = [turns[key][0].text for key in gone] + [FACTS[k][0] for k in gone_facts]
    assert hits(cfg.path("memory.kb_dir"), *deleted) == []
    for text in deleted:
        assert not vector_path(cfg, pid, text).exists(), text
    for key in turns.keys() - gone:
        assert vector_path(cfg, pid, turns[key][0].text).exists()
    assert [m.id for m in mem.list_memories(pid) if not vector_path(cfg, pid, m.text).exists()] == []


async def test_one_character_keeps_what_the_others_were_told(mem, cfg, clock):
    pid, turns = await seed(mem, clock, cfg)
    mem.clear(pid, within=None, persona="marina")
    left_turns = mem.recent_turns(pid, limit=1000)
    assert not any(t.persona == "marina" for t in left_turns)
    assert {t.persona for t in left_turns} == {"jotah", "mateo", None}
    gata = next(m for m in mem.list_memories(pid) if m.id == "mgata")
    assert gata.source_turns == [turns[("jotah", "semana")][0].id]
    assert next(f for f in mem.history(pid)["facts"] if f["id"] == "mgata")["learned_with"] == ["jotah"]


async def test_clear_does_nothing_when_nothing_is_in_range(mem, cfg, clock):
    pid = mem.get_or_create_person("Ana").id
    clock.now = NOW - timedelta(days=2)
    await mem.log_turn(pid, "user", "hola Mateo", persona="mateo")
    clock.now = NOW
    kb = cfg.path("memory.kb_dir")
    before = files(kb)
    assert mem.clear(pid, within=RANGES["1h"], persona="mateo") == {
        "turns": 0, "memories": 0, "feelings_reset": [], "person_deleted": False}
    assert files(kb) == before
    with pytest.raises(KeyError):
        mem.clear("nadie", within=None, persona=None)
    with pytest.raises(KeyError):
        mem.history("nadie")


async def test_clearing_the_guest_completely_keeps_its_profile(mem, cfg, clock):
    guest = mem.guest().id
    await mem.log_turn(guest, "user", "mi clave del wifi es tortuga", persona="marina")
    mem.save_relation(guest, "marina", Relation(persona_id="marina", hurt=0.3,
                                                events=[left(NOW - timedelta(minutes=5), "jotah")]))
    assert mem.clear(guest, within=None, persona=None, dry_run=True)["person_deleted"] is False
    assert mem.clear(guest, within=None, persona=None) == {
        "turns": 1, "memories": 0, "feelings_reset": ["marina"], "person_deleted": False}
    assert mem.get_person(guest) is not None and mem.recent_turns(guest) == []
    assert mem.get_relation(guest, "marina") == Relation(persona_id="marina")
    assert hits(cfg.path("memory.kb_dir"), "tortuga") == []
    assert "scope=clear since=all persona=all memories=0 turns=1 feelings=1" in (
        cfg.path("memory.kb_dir") / "people" / guest / "forget.log").read_text("utf-8")


async def test_feelings_drop_the_switches_in_the_range(mem, cfg, clock):
    pid, _ = await seed(mem, clock, cfg)
    stored = mem.get_relation(pid, "marina")
    assert personas.bucket(personas.decay(stored, NOW)) == "hurt"
    mem.clear(pid, within=RANGES["1h"], persona="marina")
    marina = mem.get_relation(pid, "marina")
    assert [e["ts"] for e in marina.events] == [e["ts"] for e in stored.events[:2]]
    assert marina.switched_away == 3
    assert (marina.last_left_at, marina.last_left_for) == (stored.events[1]["ts"], "mateo")
    assert marina.hurt == 0.0 and marina.affinity == stored.affinity
    assert marina.updated_at == NOW.isoformat()
    assert mem.get_relation(pid, "jotah").events == [left(NOW - AGES["dia"], "marina")]

    mem.clear(pid, within=RANGES["7d"], persona=None)
    assert [len(mem.get_relation(pid, p).events) for p in ("marina", "jotah")] == [1, 0]
    assert mem.get_relation(pid, "jotah").last_left_for is None

    mem.clear(pid, within=None, persona="marina")
    assert mem.get_relation(pid, "marina") == Relation(persona_id="marina")
    folder = cfg.path("memory.kb_dir") / "people" / pid / "personas"
    assert sorted(p.name for p in folder.iterdir()) == ["jotah.json"]


async def test_the_hurt_keeps_what_older_switches_explain(mem, cfg, clock):
    pid = mem.get_or_create_person("Ana").id
    rel = personas.on_left(Relation(persona_id="marina"), "jotah", NOW - timedelta(minutes=70), 0.7)
    rel = personas.on_left(rel, "mateo", NOW - timedelta(minutes=10), 0.7)
    mem.save_relation(pid, "marina", rel)
    mem.clear(pid, within=RANGES["1h"], persona="marina")
    older = personas.on_left(Relation(persona_id="marina"), "jotah", NOW - timedelta(minutes=70), 0.7)
    calmer = mem.get_relation(pid, "marina")
    assert 0 < calmer.hurt == personas.decay(older, NOW).hurt < personas.decay(rel, NOW).hurt
    assert calmer.last_left_for == "jotah" and calmer.switched_away == 1


async def test_history_facts_name_who_learned_them(mem, cfg, clock):
    pid, turns = await seed(mem, clock, cfg)
    page = mem.history(pid, persona="marina")
    assert [(f["id"], f["learned_with"]) for f in page["facts"]] == [
        ("mkiwi", ["marina"]), ("mverde", []), ("mgata", ["jotah", "marina"]), ("mnoche", []),
        ("majedrez", ["mateo"]), ("msellos", [])]
    assert set(page["facts"][0]) == {"id", "text", "category", "created_at", "updated_at", "learned_with"}
    assert mem.history(pid)["facts"] == page["facts"]


@pytest.mark.parametrize("persona", PERSONAS)
async def test_history_pages_through_a_thread_newest_first(mem, cfg, clock, persona):
    pid, turns = await seed(mem, clock, cfg)
    thread = sorted((t for (who, _), pair in turns.items() for t in pair if persona is None or who in (persona, None)),
                    key=lambda t: t.id, reverse=True)
    pages, before = [], None
    while True:
        page = mem.history(pid, persona=persona, before=before, limit=3)
        pages.append(page)
        if page["next_before"] is None:
            break
        before = datetime.fromisoformat(page["next_before"])
    assert [t["id"] for p in pages for t in p["turns"]] == [t.id for t in thread]
    assert pages[0]["facts"] and all(p["facts"] == [] for p in pages[1:])
    assert pages[0]["turns"][0] == thread[0].to_dict()
    assert set(pages[0]["turns"][0]) == {"id", "ts", "role", "text", "persona"}


async def test_history_never_splits_one_second(mem, clock):
    pid = mem.get_or_create_person("Ana").id
    for second, count in ((0, 2), (5, 3)):
        clock.now = NOW + timedelta(seconds=second)
        for i in range(count):
            await mem.log_turn(pid, "user", f"turno {second}-{i}")
    first = mem.history(pid, limit=2)
    assert [t["text"] for t in first["turns"]] == ["turno 5-2", "turno 5-1", "turno 5-0"]
    assert first["next_before"] == (NOW + timedelta(seconds=5)).isoformat()
    second = mem.history(pid, before=datetime.fromisoformat(first["next_before"]), limit=2)
    assert [t["text"] for t in second["turns"]] == ["turno 0-1", "turno 0-0"] and second["next_before"] is None
    assert mem.history(pid, before=NOW)["turns"] == []


async def test_a_consolidation_in_flight_never_brings_back_what_was_cleared(mem, llm, cfg, clock):
    pid = mem.get_or_create_person("Ana").id
    clock.now = NOW - timedelta(hours=3)
    await mem.log_turn(pid, "user", "me gusta el té verde", persona="marina")
    clock.now = NOW - timedelta(minutes=5)
    await mem.log_turn(pid, "user", "mi pin del banco es 7391", persona="marina")
    clock.now = NOW
    llm.chat_gate = asyncio.Event()
    llm.replies = [{"gustos": ["Le gusta el té verde."], "otros": ["Su pin del banco es 7391."]}]
    task = asyncio.create_task(mem.consolidate(pid))
    await llm.chat_started.wait()
    assert mem.clear(pid, within=RANGES["1h"], persona=None)["turns"] == 1
    llm.chat_gate.set()
    assert await task == []
    assert hits(cfg.path("memory.kb_dir"), "7391") == []
    llm.chat_gate = None
    llm.replies = [{"gustos": ["Le gusta el té verde."]}]
    assert [m.text for m in await mem.consolidate(pid)] == ["Le gusta el té verde."]
