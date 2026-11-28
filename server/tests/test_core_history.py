import asyncio
import hashlib
import json
import time
from datetime import datetime, timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fakes import FakeLLM, FakeMemory, FakeSocket, FakeSTT, FakeTTS, make_config, until
from jotahcron import personas
from jotahcron.app import NO_HISTORY, create_app
from jotahcron.hub import Hub
from jotahcron.interfaces import Relation
from jotahcron.memory import build_memory, store
from jotahcron.memory.textutil import fold, words
from jotahcron.session import Session

NOW = datetime(2026, 11, 22, 12, 0, 0)


class KbLLM(FakeLLM):

    def __init__(self, *replies, **kw):
        super().__init__(*replies, **kw)
        self.extractions: list[dict] = []

    async def embed(self, texts):
        out = []
        for text in texts:
            v = np.zeros(256)
            for w in words(text):
                v[int(hashlib.sha1(w.encode()).hexdigest(), 16) % 256] += 1
            out.append(v.tolist())
        return out

    async def chat_json(self, messages, schema, **kw):
        return self.extractions.pop(0) if self.extractions else {}


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        base = now = datetime.now().replace(microsecond=0)

    c = Clock()
    monkeypatch.setattr(store, "_now", lambda: c.now)
    return c


def kb_hits(root, *needles):
    found = []
    for path in root.rglob("*"):
        if path.is_file():
            content = fold(path.read_bytes().decode("utf-8", "ignore"))
            found += [(path.name, n) for n in needles if fold(n) in content]
    return found


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_forget_since_drops_the_switches_in_the_range_and_their_hurt():
    rel = personas.on_left(Relation(persona_id="marina"), "jotah", NOW - timedelta(minutes=70), 0.7)
    rel = personas.on_exchange(rel, NOW - timedelta(minutes=40))
    rel = personas.on_left(rel, "mateo", NOW - timedelta(minutes=10), 0.7)
    assert personas.bucket(personas.decay(rel, NOW)) == "mild"
    calmer = personas.forget_since(rel, NOW - timedelta(hours=1), NOW, 0.7)
    older = personas.on_left(Relation(persona_id="marina"), "jotah", NOW - timedelta(minutes=70), 0.7)
    assert calmer.events == rel.events[:1] and calmer.switched_away == 1
    assert (calmer.last_left_at, calmer.last_left_for) == (rel.events[0]["ts"], "jotah")
    assert calmer.hurt == personas.decay(older, NOW).hurt
    assert personas.bucket(calmer) == "none" and calmer.affinity == rel.affinity
    said = personas.describe(calmer, personas.Persona(id="marina", name="Marina"), "Ana", "Jotah", NOW)
    assert "Hace una hora Ana te dejó para hablar con Jotah" in said and "veces" not in said


def test_forget_since_keeps_a_relation_with_nothing_in_the_range():
    rel = personas.on_left(Relation(persona_id="jotah"), "marina", NOW - timedelta(days=3), 0.15)
    assert personas.forget_since(rel, NOW - timedelta(hours=24), NOW, 0.15) is rel
    everything = personas.forget_since(rel, datetime.min, NOW, 0.15)
    assert everything.events == [] and everything.switched_away == 0 and everything.hurt == 0.0
    assert everything.last_left_at is None and everything.last_left_for is None


def test_forget_since_never_adds_hurt_nor_counts_below_mateyo():
    rel = Relation(persona_id="marina", hurt=0.05, updated_at=NOW.isoformat(), switched_away=1,
                   events=[{"ts": (NOW - timedelta(minutes=50)).isoformat(), "type": "left", "other": "jotah"},
                           {"ts": (NOW - timedelta(minutes=5)).isoformat(), "type": "left", "other": "mateo"}])
    calmer = personas.forget_since(rel, NOW - timedelta(minutes=30), NOW, 1.0)
    assert calmer.hurt == 0.05 and calmer.switched_away == 0 and calmer.last_left_for == "jotah"


@pytest.fixture
def web(tmp_path):
    folder = tmp_path / "web"
    folder.mkdir()
    (folder / "index.html").write_text("<!doctype html><title>holo</title>", encoding="utf-8")
    (folder / "panel.html").write_text("<!doctype html><title>panel</title>", encoding="utf-8")
    return folder


@pytest.fixture
def kb(tmp_path):
    return tmp_path / "kb"


SAID = [(timedelta(days=3), "jotah", "mi bicicleta es azul y se llama Rayo", "Rayo, qué buen nombre."),
        (timedelta(hours=5), "marina", "me gusta mucho el kiwi", "El kiwi es delicioso."),
        (timedelta(minutes=20), "marina", "vivo en el piso catorce B", "Anotado el catorce B.")]


async def seed(memory, llm, clock) -> str:
    pid = memory.get_or_create_person("Ana").id
    for age, persona, user, reply in SAID:
        clock.now = clock.base - age
        await memory.log_turn(pid, "user", user, persona=persona)
        clock.now += timedelta(seconds=2)
        await memory.log_turn(pid, "assistant", reply, persona=persona)
    clock.now = clock.base
    llm.extractions = [{"gustos": ["Le gusta mucho el kiwi."], "otros": ["Vive en el piso catorce B."]}]
    await memory.consolidate(pid)
    memory.save_relation(pid, "marina", personas.on_left(Relation(persona_id="marina"), "jotah",
                                                         clock.base - timedelta(minutes=10), 0.7))
    return pid


@pytest.fixture
def rig(web, kb, clock):
    cfg = make_config({"memory": {"kb_dir": str(kb)}})
    llm = KbLLM()
    memory = build_memory(cfg, llm)
    pid = asyncio.run(seed(memory, llm, clock))
    with TestClient(create_app(cfg, llm=llm, stt=FakeSTT(), tts=FakeTTS(), memory=memory, warmup=False,
                               web_dir=web)) as client:
        yield client, pid, llm


def test_history_shows_what_each_character_remembers(rig):
    client, pid, _ = rig
    url = f"/api/people/{pid}/history"
    page = client.get(url, params={"persona": "marina"}).json()
    assert list(page) == ["person", "persona", "facts", "turns", "next_before", "feelings"]
    assert page["person"]["id"] == pid and page["persona"] == "marina" and page["next_before"] is None
    assert [(f["text"], f["learned_with"]) for f in page["facts"]] == [
        ("Le gusta mucho el kiwi.", ["marina"]), ("Vive en el piso catorce B.", ["marina"])]
    assert set(page["facts"][0]) == {"id", "text", "category", "created_at", "updated_at", "learned_with"}
    assert [t["text"] for t in page["turns"]] == [
        "Anotado el catorce B.", "vivo en el piso catorce B", "El kiwi es delicioso.", "me gusta mucho el kiwi"]
    assert set(page["turns"][0]) == {"id", "ts", "role", "text", "persona"}
    feelings = page["feelings"]
    assert set(feelings) == {"bucket", "hurt", "affinity", "switched_away", "last_left_for"}
    assert (feelings["bucket"], feelings["switched_away"], feelings["last_left_for"]) == ("mild", 1, "jotah")

    everyone = client.get(url).json()
    assert everyone["persona"] == "all" and everyone["feelings"] is None and len(everyone["turns"]) == 6
    first = client.get(url, params={"persona": "all", "limit": 4}).json()
    rest = client.get(url, params={"persona": "all", "limit": 4, "before": first["next_before"]}).json()
    assert len(first["turns"]) == 4 and rest["next_before"] is None and rest["facts"] == []
    assert [t["id"] for t in first["turns"] + rest["turns"]] == [t["id"] for t in everyone["turns"]]

    assert client.get("/api/people/nadie/history").status_code == 404
    unknown = client.get(url, params={"persona": "nadie"})
    assert unknown.status_code == 404 and unknown.json() == {"error": "No existe el personaje «nadie»."}
    assert client.get(url, params={"before": "ayer"}).status_code == 400
    assert client.get(url, params={"limit": 0}).status_code == 400


def test_clear_counts_first_then_clears_exactly_that(rig, kb):
    client, pid, _ = rig
    url = f"/api/people/{pid}/clear"
    before = snapshot(kb)
    preview = client.post(url, json={"range": "1h", "persona": "marina", "dry_run": True}).json()
    assert preview == {"range": "1h", "persona": "marina", "dry_run": True, "turns": 2, "memories": 1,
                       "feelings_reset": ["marina"], "person_deleted": False}
    assert snapshot(kb) == before
    done = client.post(url, json={"range": "1h", "persona": "marina", "dry_run": False}).json()
    assert done == {**preview, "dry_run": False}
    assert kb_hits(kb, "catorce") == []
    page = client.get(f"/api/people/{pid}/history", params={"persona": "marina"}).json()
    assert [f["text"] for f in page["facts"]] == ["Le gusta mucho el kiwi."]
    assert (page["feelings"]["bucket"], page["feelings"]["switched_away"]) == ("none", 0)

    week = client.post(url, json={"range": "7d", "persona": "all"}).json()
    assert (week["turns"], week["memories"], week["feelings_reset"], week["person_deleted"]) == (4, 1, [], False)
    assert client.get(f"/api/people/{pid}/history").json()["turns"] == []
    assert kb_hits(kb, "kiwi", "Rayo", "bicicleta") == []


def test_clear_refuses_bad_requests(rig, kb):
    client, pid, _ = rig
    url = f"/api/people/{pid}/clear"
    before = snapshot(kb)
    for bad in ({"range": "2h", "persona": "all"}, {"range": 5, "persona": "all"}, {"range": "", "persona": "all"},
                {"persona": "all"}):
        response = client.post(url, json=bad)
        assert response.status_code == 422, bad
        assert response.json() == {"error": "Rango no válido: usa 1h, 24h, 7d, 30d o all."}
    unknown = client.post(url, json={"range": "1h", "persona": "nadie"})
    assert unknown.status_code == 404 and unknown.json() == {"error": "No existe el personaje «nadie»."}
    nobody = client.post("/api/people/nadie/clear", json={"range": "all", "persona": "all"})
    assert nobody.status_code == 404 and nobody.json() == {"error": "No existe la persona «nadie»."}
    assert client.post(url, json={"range": "1h"}).status_code == 400
    assert snapshot(kb) == before


def test_forgetting_the_active_person_completely_brings_back_the_guest(rig, kb):
    client, pid, llm = rig
    assert client.post(f"/api/people/{pid}/activate").json()["id"] == pid
    session = client.app.state.runtime.session
    session._thread("jotah")
    assert "Rayo" in " ".join(t.text for thread in session._histories.values() for t in thread)
    warmups = len(llm.warmups)
    with client.websocket_connect("/ws?role=panel") as panel:
        panel.receive_json()
        result = client.post(f"/api/people/{pid}/clear", json={"range": "all", "persona": "all", "dry_run": False})
        assert result.json() == {"range": "all", "persona": "all", "dry_run": False, "turns": 6, "memories": 2,
                                 "feelings_reset": ["marina"], "person_deleted": True}
        kinds = [panel.receive_json()]
        while kinds[-1]["type"] != "memory":
            kinds.append(panel.receive_json())
    person = next(m for m in kinds if m["type"] == "person")
    assert person["person"]["id"] == "invitado" and kinds[-1]["event"] == "forgotten" and kinds[-1]["count"] == 8
    people = client.get("/api/people").json()
    assert people["active"] == "invitado" and [p["id"] for p in people["people"]] == ["invitado"]
    assert not (kb / "people" / pid).exists() and not (kb / ".cache" / pid).exists()
    assert kb_hits(kb, "kiwi", "catorce", "Rayo") == []
    assert session.person.id == "invitado"
    assert "Rayo" not in " ".join(t.text for thread in session._histories.values() for t in thread)
    deadline = time.monotonic() + 3
    while len(llm.warmups) == warmups or not session._prime_task.done():
        assert time.monotonic() < deadline, "the model's cached prompt was not overwritten"
        time.sleep(0.02)
    assert not any(word in json.dumps(llm.warmups[-1], ensure_ascii=False) for word in ("kiwi", "catorce", "Rayo"))


def test_history_needs_the_knowledge_base(web):
    with TestClient(create_app(make_config(), llm=FakeLLM(), stt=FakeSTT(), tts=FakeTTS(), memory=FakeMemory(),
                               warmup=False, web_dir=web)) as client:
        for response in (client.get("/api/people/invitado/history"),
                         client.post("/api/people/invitado/clear", json={"range": "all", "persona": "all"})):
            assert response.status_code == 503 and response.json() == {"error": NO_HISTORY}


def session_rig(kb, llm):
    cfg = make_config({"memory": {"kb_dir": str(kb)}})
    hub = Hub()
    panel = FakeSocket()
    hub.add(panel, "panel")
    session = Session(cfg, hub, llm, build_memory(cfg, llm), tts=FakeTTS())
    session.start()
    return session, panel


async def talk(session, text):
    await session.chat(text)
    await until(lambda: session._turn is None and session.state == "idle", message="idle")


def in_ram(session):
    return " ".join([t.text for thread in session._histories.values() for t in thread] + list(session._echo))


async def test_a_cleared_range_leaves_the_session_and_the_model(kb, clock):
    llm = KbLLM("Qué bonita tu bici roja.", "Guardo lo del pez espada.", "Hola, Ana. Aquí Jotah.",
                "Anotado lo del tren.", "Me contaste que tu bici es roja.")
    session, panel = session_rig(kb, llm)
    try:
        pid = (await session.activate(session.memory.get_or_create_person("Ana"))).id
        clock.now = clock.base - timedelta(hours=3)
        await talk(session, "mi bicicleta es roja")
        clock.now = clock.base - timedelta(minutes=10)
        await talk(session, "mi clave secreta es pez espada")
        clock.now = clock.base - timedelta(minutes=5)
        await talk(session, "quiero hablar con Jotah, te cuento lo del pez espada")
        await talk(session, "el tren sale a las nueve")
        clock.now = clock.base
        assert session.personas.active_id == "jotah"
        assert "pez espada" in " ".join(t.text for t in session._histories["jotah"])
        warmups = len(llm.warmups)

        result = await session.clear_history(pid, timedelta(hours=1), "marina")
        assert result == {"turns": 4, "memories": 0, "feelings_reset": ["marina"], "person_deleted": False}
        assert "pez espada" not in in_ram(session) and not session._echo
        assert [t.text for t in session._thread("marina")] == ["mi bicicleta es roja", "Qué bonita tu bici roja."]
        assert [t.text for t in session._thread("jotah")] == [
            "Hola, Ana. Aquí Jotah.", "el tren sale a las nueve", "Anotado lo del tren."]
        await until(lambda: len(llm.warmups) > warmups and session._prime_task.done(), message="a fresh warm-up")
        assert "pez espada" not in json.dumps(llm.warmups[-1], ensure_ascii=False)
        calls = len(llm.calls)
        await talk(session, "¿te acuerdas de mi bici?")
        assert "pez espada" not in json.dumps(llm.calls[calls:], ensure_ascii=False)
        assert kb_hits(kb, "pez espada") == []
        assert panel.messages("persona")[-1]["personas"][0]["relation"]["switched_away"] == 0
        assert panel.messages("memory")[-1] == {"type": "memory", "event": "forgotten", "count": 4, "items": [],
                                                "memories": 0, "turns": 4}
    finally:
        await session.stop()


async def test_a_clear_ends_the_turn_in_flight_first(kb, clock):
    llm = KbLLM("Tu número secreto queda guardado. Lo cuido mucho y no lo olvido. Hasta pronto, amiga.", delay=0.03)
    session, panel = session_rig(kb, llm)
    try:
        pid = (await session.activate(session.memory.get_or_create_person("Ana"))).id
        await session.on_text("mi número secreto es 4455", "panel")
        await until(lambda: panel.messages("audio"), message="the reply started")
        dry = await session.clear_history(pid, timedelta(hours=1), None, dry_run=True)
        other = await session.clear_history(pid, timedelta(hours=1), "jotah", dry_run=True)
        result = await session.clear_history(pid, timedelta(hours=1), None)
        assert result["turns"] == 2
        assert dry == result and other["turns"] == 0
        assert llm.cancelled == 1 and session._turn is None and session.state == "idle"
        assert session.memory.recent_turns(pid) == [] and kb_hits(kb, "4455", "número secreto") == []
        assert "secreto" not in in_ram(session)
    finally:
        await session.stop()
