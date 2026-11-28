import asyncio
import importlib
import json
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

from fakes import FakeLLM, FakeMemory, FakeSocket, FakeSTT, FakeTTS, cast_defaults, default_config, until
from jotahcron import personas as P
from jotahcron import prompts
from jotahcron import session as session_module
from jotahcron.app import MEMORY_OFF, create_app
from jotahcron.config import DEFAULT_PATH, ROOT, upgrade_personas
from jotahcron.hub import Hub
from jotahcron.session import GREETING_LINE, Session

SHIPPED = json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))
REGISTRY = P.Registry(cast_defaults()["personas"])
PERSONALITY_FIELDS = ("role", "description", "temperament", "sensitivity", "farewells")


class FakeKnowledge:

    def __init__(self, snippets=(), *, documents=True, delay=0.0, error=None):
        self.snippets = list(snippets)
        self.documents = documents
        self.delay = delay
        self.error = error
        self.queries: list[str] = []

    def has_documents(self):
        return self.documents

    async def search(self, query):
        self.queries.append(query)
        await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return list(self.snippets)


class Rig:
    def __init__(self, *, llm=None, config=None, memory=None, device=True):
        self.cfg = default_config(config)
        self.hub = Hub()
        self.device, self.panel = FakeSocket(), FakeSocket()
        if device:
            self.hub.add(self.device, "device")
        self.hub.add(self.panel, "panel")
        self.llm = llm or FakeLLM()
        self.tts = FakeTTS()
        self.memory = memory or FakeMemory()
        self.session = Session(self.cfg, self.hub, self.llm, self.memory, tts=self.tts)
        self.session.start()

    def done(self):
        return self.panel.messages("assistant_done")

    def chunks(self):
        return [m for m in self.panel.messages() if m["type"] in ("audio", "speak_text") and m.get("text")]

    async def say(self, text):
        count = len(self.done())
        await self.session.on_text(text, "panel")
        await until(lambda: len(self.done()) > count, message="assistant_done")
        self.session.on_playback({"type": "playback", "turn": self.done()[-1]["turn"], "event": "drained"})
        await until(lambda: self.session.state == "idle" and self.session._turn is None, message="idle")
        return self.done()[-1]


@pytest.fixture
async def make_rig():
    rigs = []

    def build(**kw):
        rigs.append(Rig(**kw))
        return rigs[-1]

    yield build
    for rig in rigs:
        await rig.session.stop()


def test_the_shipped_defaults_are_the_fast_plain_companion():
    personas, audio, memory = SHIPPED["personas"], SHIPPED["audio"], SHIPPED["memory"]
    assert personas["active"] == "jota" and [p["id"] for p in personas["list"]] == ["jota"]
    assert (personas["start_mode"], personas["trio"], personas["personality"], personas["max_sentences"]) == (
        "solo", False, False, 2)
    assert memory["enabled"] is False and memory["history_turns"] == 6
    assert audio["vad_silence_ms"] == 650 and audio["stop_word_only"] is True and audio["barge_in"] is True
    for entry in personas["list"]:
        assert not set(entry) & set(PERSONALITY_FIELDS), entry["id"]


def test_jota_is_a_neutral_orb_and_the_others_use_automatic_voices():
    jota, marina, bruno, mateo = (REGISTRY.get(i) for i in ("jota", "marina", "bruno", "mateo"))
    assert (jota.name, jota.gender, jota.avatar, jota.voice, jota.pitch) == (
        "Jota", "n", "orb", "es_ES-sharvard-medium-m", 5.5)
    assert REGISTRY.active_id == "jota" and REGISTRY.public()["avatar"] == "orb"
    assert (bruno.name, bruno.gender, bruno.voice, bruno.pitch, bruno.speed) == ("Bruno", "m", "auto:m", 0, 1)
    assert (marina.voice, marina.pitch, mateo.voice, mateo.pitch) == ("auto:f", 0, "auto:m", -3)


def test_a_neutral_gender_is_accepted_wherever_a_character_is_read():
    assert [P.parse_gender(g) for g in ("n", "Neutro", "neutral", "x", "m", "hombre", "mujer", "f", None)] == [
        "n", "n", "n", "n", "m", "m", "f", "f", "f"]
    neutral = P.Persona.from_config({"id": "nadie", "gender": "neutral"})
    assert neutral.gender == "n" and neutral.voice == "auto:f"
    assert P.Registry({"list": [{"id": "nadie", "gender": "n"}]}).public()["avatar"] == "orb"
    assert P.FALLBACK.id == "jota" and P.Registry({}).active.avatar == "orb"
    saved = {"personas": {"list": [dict(SHIPPED["personas"]["list"][0], pitch=-1)]}}
    upgraded = upgrade_personas(SHIPPED, saved)["personas"]["list"]
    assert upgraded[0]["gender"] == "n" and upgraded[0]["avatar"] == "orb" and upgraded[0]["pitch"] == -1


def test_no_name_or_alias_of_one_character_reaches_another():
    for persona in REGISTRY:
        name, aliases = persona.keys
        for key in {name, *aliases}:
            assert P.mentions(key, REGISTRY) == [persona.id], (persona.id, key)


@pytest.mark.parametrize("text, target", [
    ("quiero hablar con Marina", "marina"), ("pásame con Mateo", "mateo"), ("Bruno", "bruno"),
    ("quiero hablar con Bruni", "bruno"), ("hola Brunno", "bruno"), ("pásame con Vruno.", "bruno"),
])
def test_asking_for_another_character_from_jota(text, target):
    assert P.detect_switch(text, REGISTRY, "jota") == target


@pytest.mark.parametrize("text", ["quiero hablar con Jota", "pásame con Yota", "Jota", "hola J", "Quiero hablar con J.",
                                  "pásame con Jotah"])
def test_asking_for_jota_goes_back(text):
    assert P.detect_switch(text, REGISTRY, "marina") == "jota"


@pytest.mark.parametrize("text, asks", [
    ("quiero hablar con Marina", False), ("pásame con Mateo, por favor", False), ("hola Bruno", False),
    ("Oye, ponme con Marina un momento", False), ("Marina, ¿qué hora es?", True), ("Mateo, que hora es", True),
    ("quiero hablar con Mateo de mi negocio", True), ("¿Qué opinas tú, Bruno?", True),
])
def test_a_request_for_a_character_may_carry_a_question(text, asks):
    assert P.carries_request(text, REGISTRY) is asks


async def test_nothing_about_the_person_is_logged_recalled_or_consolidated(make_rig):
    memory = FakeMemory(recall=["Le gusta el café."], profile={"invitado": ["Vive en Lima."]})
    rig = make_rig(memory=memory, config={"memory": {"consolidate_idle_s": 0}})
    await rig.say("me llamo Ana y me gusta el jazz")
    await rig.say("olvida eso")
    await asyncio.sleep(0.1)
    assert memory.logged == [] and memory.recall_queries == [] and memory.consolidated == []
    assert memory.adopted == [] and memory.forget_calls == [] and rig.session.person.is_guest
    assert len(rig.llm.calls) == 2
    system = rig.llm.calls[0][0]["content"]
    assert "Vive en Lima" not in system and "Ana" not in system and "Recuerdos" not in rig.llm.calls[0][-1]["content"]
    assert rig.panel.messages("metrics")[0]["recall_ms"] is None


async def test_the_thread_of_this_run_is_kept_in_ram_and_cut_in_blocks(make_rig):
    rig = make_rig()
    for text in ("uno", "dos", "tres", "cuatro", "cinco"):
        await rig.say(text)
    second = rig.llm.calls[1]
    assert [m["content"] for m in second[1:3]] == ["uno", "Hola. ¿Qué tal estás?"]
    for call in rig.llm.calls:
        assert len(call) <= 1 + 6
    assert [t.text for t in rig.session.ram_turns()][-2:] == ["cinco", "Hola. ¿Qué tal estás?"]
    again = Session(rig.cfg, Hub(), FakeLLM(), rig.memory)
    again.start()
    await again.chat("¿te acuerdas?")
    assert [m["role"] for m in again.llm.calls[0]] == ["system", "user"]
    await again.stop()


async def test_switches_that_ask_nothing_do_not_pile_up_in_ram(make_rig):
    rig = make_rig()
    for _ in range(6):
        await rig.say("quiero hablar con Marina")
        await rig.say("pásame con Jota")
    turns = rig.session.ram_turns()
    for persona in ("jota", "marina"):
        assert 0 < len([t for t in turns if t.persona == persona]) <= 6, persona
    await rig.say("¿qué hora es?")
    (request,) = rig.llm.calls
    assert request[1]["role"] == "user" and len(request) <= 1 + 6
    assert request[-2]["content"] == GREETING_LINE.format(name="Jota")
    assert request[-1]["content"].startswith("¿qué hora es?")


def test_the_memory_module_is_not_imported_by_the_app():
    code = ("import sys; sys.path.insert(0, 'server'); import jotahcron.app, jotahcron.session; "
            "print('jotahcron.memory' in sys.modules)")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "False"


def test_with_memory_off_the_app_never_loads_it_and_the_memory_routes_say_so(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<!doctype html><title>holo</title>", encoding="utf-8")
    imported = []
    real = importlib.import_module
    monkeypatch.setattr(importlib, "import_module", lambda name, *a: imported.append(name) or real(name, *a))
    llm = FakeLLM()
    with TestClient(create_app(default_config(), llm=llm, stt=FakeSTT(), tts=FakeTTS(), web_dir=tmp_path)) as client:
        deadline = time.monotonic() + 3
        while client.get("/api/status").json()["providers"]["llm"].get("warm") is not True:
            assert time.monotonic() < deadline, "the warm-up never ran"
            time.sleep(0.02)
        providers = client.get("/api/status").json()["providers"]
        assert providers["memory"]["loading"] is False and providers["memory"]["ok"] is False
        assert client.post("/api/chat", json={"text": "hola"}).json()["reply"] == "Hola. ¿Qué tal estás?"
        for method, path in [("GET", "/api/people/invitado/history"), ("GET", "/api/people/invitado/memories"),
                             ("POST", "/api/people/invitado/consolidate")]:
            response = client.request(method, path)
            assert response.status_code == 503 and response.json() == {"error": MEMORY_OFF}, path
        cleared = client.post("/api/people/invitado/clear", json={"range": "all", "persona": "all"})
        assert cleared.status_code == 503
        forget = client.post("/api/people/invitado/forget", json={"text": "olvida eso"})
        assert forget.status_code == 503
        turns = client.get("/api/people/invitado/turns").json()["turns"]
        assert [(t["role"], t["text"]) for t in turns] == [("user", "hola"), ("assistant", "Hola. ¿Qué tal estás?")]
    assert "jotahcron.memory" not in imported


async def test_every_character_gets_the_same_short_neutral_prompt(make_rig):
    rig = make_rig()
    await rig.say("hola")
    system = rig.llm.calls[0][0]["content"]
    assert system.startswith("Eres Jota. Hablas en voz alta por un holograma.") and "\n" not in system
    assert "en 2 frases cortas como mucho" in system and "lo concreto primero" in system
    for absent in ("Tu rol", "Contigo están", "Aún no sabes con quién hablas", "te dejó", "documentos"):
        assert absent not in system, absent
    texts = {p.id: prompts.neutral_prompt(p, max_sentences=2) for p in REGISTRY}
    assert len({t.replace(f"Eres {REGISTRY.get(i).name}.", "Eres X.") for i, t in texts.items()}) == 1
    assert all(prompts.estimate_tokens(t) < 120 for t in texts.values())
    assert "en una frase corta" in prompts.neutral_prompt(REGISTRY.get("jota"), max_sentences=1)
    assert rig.llm.options[0]["num_predict"] == session_module.REPLY_TOKENS_PER_SENTENCE * 2
    assert all(p["relation"] is None for p in rig.session.personas_view())


@pytest.mark.parametrize("question, clock", [
    ("hola", False), ("¿cuál es la capital de Francia?", False), ("¿Qué hora es?", True), ("¿qué día es hoy?", True),
    ("¿cuándo es el lunes festivo?", True), ("dime algo para mañana", True),
])
async def test_the_time_rides_along_only_when_the_question_needs_it(make_rig, question, clock):
    rig = make_rig()
    await rig.say(question)
    last = rig.llm.calls[0][-1]["content"]
    assert ("Ahora: " in last) is clock
    assert last == question if not clock else last.startswith(question + "\n\n<contexto>\nAhora: ")


async def test_a_reply_ends_at_max_sentences_and_the_model_stops_there(make_rig):
    reply = "Me parece una idea estupenda, y creo que deberías intentarlo cuanto antes. Ánimo. Y otra cosa más. Fin."
    rig = make_rig(llm=FakeLLM(reply, delay=0.01))
    done = await rig.say("¿qué te parece?")
    assert [c["text"] for c in rig.chunks()] == ["Me parece una idea estupenda,",
                                                 "y creo que deberías intentarlo cuanto antes.", "Ánimo."]
    assert done["text"].endswith("Ánimo.") and rig.llm.cancelled == 1
    metrics = rig.panel.messages("metrics")[-1]
    assert metrics["capped"] is True and metrics["prompt_tokens"] is None


async def test_the_cap_holds_when_one_piece_completes_several_sentences(make_rig):
    rig = make_rig(llm=FakeLLM("Uno es el primero. Dos es el segundo. Tres es el tercero. Cuatro.", piece_chars=200))
    done = await rig.say("cuenta")
    assert [c["text"] for c in rig.chunks()] == ["Uno es el primero.", "Dos es el segundo."]
    assert done["text"] == "Uno es el primero. Dos es el segundo."
    assert rig.panel.messages("metrics")[-1]["capped"] is True


async def test_a_switch_is_instant_with_a_fixed_greeting_and_no_model(make_rig):
    rig = make_rig()
    done = await rig.say("quiero hablar con Marina")
    assert rig.session.personas.active_id == "marina" and rig.llm.calls == []
    assert done["text"] == GREETING_LINE.format(name="Marina") and done["persona"] == "marina"
    assert {c["persona"] for c in rig.chunks()} == {"marina"}
    event = rig.panel.messages("persona")[-1]
    assert (event["previous"], event["persona"]["id"], event["reason"]) == ("jota", "marina", "voice")
    await rig.say("¿y tú quién eres?")
    request = rig.llm.calls[0]
    assert request[0]["content"].startswith("Eres Marina.")
    assert [m["role"] for m in request[1:]] == ["user", "assistant", "user"]
    assert request[1]["content"] == "quiero hablar con Marina"
    await rig.say("pásame con Jota")
    assert rig.session.personas.active_id == "jota" and rig.done()[-1]["text"] == GREETING_LINE.format(name="Jota")
    assert rig.cfg.get("personas.active") == "jota"


async def test_a_switch_that_asks_something_is_answered_by_the_new_character(make_rig):
    rig = make_rig(llm=FakeLLM("Son las diez."))
    done = await rig.say("Marina, ¿qué hora es?")
    assert rig.session.personas.active_id == "marina" and done["text"] == "Son las diez."
    (call,) = rig.llm.calls
    assert call[0]["content"].startswith("Eres Marina.") and call[-1]["content"].startswith("Marina, ¿qué hora es?")
    assert GREETING_LINE.format(name="Marina") not in done["text"]
    metrics = rig.panel.messages("metrics")[-1]
    assert metrics["switch_from"] == "jota" and metrics["persona"] == "marina"


async def test_the_panel_switch_greets_without_the_model_and_silent_says_nothing(make_rig):
    rig = make_rig()
    await rig.session.set_persona("mateo")
    await until(lambda: rig.done(), message="greeting")
    assert rig.done()[-1]["text"] == GREETING_LINE.format(name="Mateo") and rig.llm.calls == []
    rig.session.on_playback({"type": "playback", "turn": rig.done()[-1]["turn"], "event": "drained"})
    await until(lambda: rig.session._turn is None, message="idle")
    assert rig.session.ram_turns() == []
    spoken = len(rig.chunks())
    await rig.session.set_persona("bruno", silent=True)
    assert rig.session.personas.active_id == "bruno" and len(rig.chunks()) == spoken


async def test_editing_a_character_keeps_the_one_talking(make_rig):
    rig = make_rig()
    await rig.say("quiero hablar con Mateo")
    cast = [dict(p, pitch=-4) if p["id"] == "mateo" else p for p in rig.cfg.section("personas")["list"]]
    rig.cfg.patch({"personas": {"list": cast}})
    await rig.session.reload_personas()
    assert rig.session.personas.active_id == "mateo" and rig.session.personas.active.pitch == -4
    rig.cfg.patch({"personas": {"active": "marina"}})
    await rig.session.reload_personas()
    assert rig.session.personas.active_id == "marina"


async def test_there_is_no_trio_and_no_debate(make_rig):
    rig = make_rig(config={"personas": {"start_mode": "trio"}})
    assert rig.session.layout == "solo"
    await rig.say("quiero ver a los tres")
    assert len(rig.llm.calls) == 1 and rig.session.layout == "solo"
    assert not rig.panel.messages("layout") and not rig.panel.messages("stance")


async def test_document_snippets_go_into_the_context_with_one_rule(make_rig):
    rig = make_rig()
    rig.session.knowledge = FakeKnowledge(["El horario es de 9 a 18.", "  Cierra   los\ndomingos. "])
    await rig.say("¿a qué hora abre la tienda?")
    (call,) = rig.llm.calls
    assert prompts.DOCUMENTS_RULE.strip() in call[0]["content"]
    assert "Documentos:\n- El horario es de 9 a 18.\n- Cierra los domingos.\n</contexto>" in call[-1]["content"]
    assert rig.session.knowledge.queries == ["¿a qué hora abre la tienda?"]
    metrics = rig.panel.messages("metrics")[-1]
    assert metrics["docs"] == 2 and isinstance(metrics["docs_ms"], int)
    await rig.say("gracias")
    assert all("Documentos" not in m["content"] for m in rig.llm.calls[1][1:-1])


@pytest.mark.parametrize("knowledge", [None, FakeKnowledge(["algo"], documents=False)])
async def test_without_documents_there_is_no_extra_work(make_rig, knowledge):
    rig = make_rig()
    rig.session.knowledge = knowledge
    await rig.say("hola")
    (call,) = rig.llm.calls
    assert "Documentos" not in call[-1]["content"] and "documentos" not in call[0]["content"]
    assert "docs_ms" not in rig.panel.messages("metrics")[-1]
    if knowledge is not None:
        assert knowledge.queries == []


async def test_a_slow_or_failing_search_costs_the_turn_only_its_snippets(make_rig, monkeypatch):
    monkeypatch.setattr(session_module, "DOCS_TIMEOUT_S", 0.05)
    rig = make_rig()
    rig.session.knowledge = FakeKnowledge(["tarde"], delay=0.5)
    started = time.monotonic()
    await rig.say("hola")
    assert time.monotonic() - started < 0.45 and "Documentos" not in rig.llm.calls[0][-1]["content"]
    rig.session.knowledge = FakeKnowledge(error=RuntimeError("índice roto"))
    await rig.say("hola otra vez")
    assert "Documentos" not in rig.llm.calls[1][-1]["content"] and len(rig.done()) == 2


async def test_snippets_are_bounded(make_rig):
    rig = make_rig()
    long = "palabra " * 200
    rig.session.knowledge = FakeKnowledge([long, "corto", *["otro bastante largo " * 20] * 5])
    await rig.say("dime")
    content = rig.llm.calls[0][-1]["content"]
    block = content[content.index("Documentos:"):content.index("</contexto>")]
    lines = [line[2:] for line in block.split("\n")[1:] if line.startswith("- ")]
    assert all(len(line) <= session_module.DOCS_SNIPPET_CHARS for line in lines)
    assert sum(len(line) for line in lines) <= session_module.DOCS_MAX_CHARS and "corto" in lines
