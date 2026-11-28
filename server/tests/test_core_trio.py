import asyncio
import json

import pytest

from fakes import FakeLLM, FakeMemory, FakeSocket, FakeTTS, make_config, until
from jotahcron import personas as P
from jotahcron import prompts
from jotahcron.config import DEFAULT_PATH
from jotahcron.hub import Hub
from jotahcron.session import Session

REGISTRY = P.Registry(make_config().section("personas"))


@pytest.mark.parametrize("text", ["quiero ver a los 3", "Quiero ver a los tres.", "quiero el juicio de los 3",
                                  "Los tres.", "el juicio", "quiero hablar con los tres", "quiero ver a todos"])
def test_trio_phrases(text):
    assert P.detect_trio(text)


@pytest.mark.parametrize("text", ["tengo los tres libros que me dejaste en casa", "quiero ver a mi madre",
                                  "hola Marina", "¿es buena idea abrir una cafetería?"])
def test_not_trio_phrases(text):
    assert not P.detect_trio(text)


def test_a_trio_phrase_with_a_question_starts_a_debate():
    assert P.trio_question("el juicio de los tres: ¿abro una cafetería?")
    assert not P.trio_question("quiero ver a los 3")


@pytest.mark.parametrize("text, target", [
    ("Marina, quiero saber si esto funciona", "marina"), ("Mateo, ¿qué opinas?", "mateo"),
    ("marina quiero saber algo", "marina"), ("Oye Jotah, dime una cosa", "jotah"), ("Mateo.", "mateo"),
    ("Marrina, ¿cómo lo ves?", "marina"),
])
def test_a_name_at_the_start_addresses_that_character(text, target):
    assert P.addressed(text, REGISTRY) == target


@pytest.mark.parametrize("text", ["Mateo me dijo que el café no da dinero", "¿Mateo y Jotah se conocen?",
                                  "¿qué piensas de Mateo?", "es buena idea, Marina"])
def test_narrative_names_are_no_address(text):
    assert P.addressed(text, REGISTRY) is None


@pytest.mark.parametrize("text, command", [
    ("cállense", "quiet"), ("Silencio.", "quiet"), ("basta ya", "quiet"), ("ya", "quiet"), ("Basta, chicos.", "quiet"),
    ("rápido", "quick"), ("dame la respuesta rápido", "quick"), ("resumen", "quick"), ("¿Ya es tarde?", None),
    ("¿es buena idea?", None), ("ya sé lo que quiero hacer mañana", None),
])
def test_stop_and_quick_commands(text, command):
    assert P.detect_command(text) == command


def test_the_trio_is_off_by_default_and_reachable_behind_its_switch():
    shipped = json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))["personas"]
    assert shipped["start_mode"] == "solo" and shipped["trio"] is False
    assert make_config().get("personas.trio") is True


def feed_all(pieces):
    tags = prompts.StanceFilter()
    text = "".join(tags.feed(p) for p in pieces) + tags.flush()
    return tags.stance, text


@pytest.mark.parametrize("pieces, stance, text", [
    (["[SI] Claro", " que sí."], "agree", "Claro que sí."),
    (["[", "S", "I", "]", " Me", " gusta."], "agree", "Me gusta."),
    ([" [N", "O] No lo veo."], "disagree", "No lo veo."),
    (["[DU", "DA] Depende."], "unsure", "Depende."),
    (["Mateo: [NO", "] Cuesta mucho."], "disagree", "Cuesta mucho."),
    (["**[SÍ]** Sí."], "agree", "Sí."),
    (["Claro", ", sin etiqueta."], None, "Claro, sin etiqueta."),
    (["Sí"], None, "Sí"),
])
def test_stance_tag_split_across_chunks(pieces, stance, text):
    assert feed_all(pieces) == (stance, text)


def test_strip_tags_mid_sentence():
    assert prompts.strip_tags("Jotah: Bien. [SI] Hagámoslo.") == "Bien. Hagámoslo."


def test_council_prompt_is_one_and_stable_and_the_request_only_grows():
    person = FakeMemory().guest()
    cast = list(REGISTRY)
    system = prompts.council_prompt(cast, person, [])
    assert all(f"- {p.name} ({p.role}):" in system for p in cast) and "[SI]" in system
    first = prompts.council_messages(system, person, "¿Abro?", [], _NOW, [], prompts.turn_instruction(cast[0]))
    second = prompts.council_messages(system, person, "¿Abro?", [], _NOW, [("Marina", "agree", "Sí.")],
                                      prompts.turn_instruction(cast[1]))
    head = first[1]["content"].split("\n[Te toca")[0]
    assert second[0] == first[0] and second[1]["content"].startswith(head)
    assert "Marina: [SI] Sí." in second[1]["content"]


from datetime import datetime

_NOW = datetime(2026, 11, 23, 10, 0)


@pytest.fixture
async def trio():
    hub, device, panel = Hub(), FakeSocket(), FakeSocket()
    hub.add(device, "device")
    hub.add(panel, "panel")
    llm = FakeLLM()
    memory = FakeMemory()
    session = Session(make_config({"personas": {"start_mode": "trio", "debate_rounds": 2}}), hub, llm, memory,
                      tts=FakeTTS())
    session.start()
    yield session, llm, memory, device, panel
    await session.stop()


def personas_of(socket):
    out = []
    for m in socket.messages():
        if m["type"] in ("audio", "speak_text") and m.get("text"):
            if not out or out[-1] != m["persona"]:
                out.append(m["persona"])
    return out


def stances(socket):
    return [(m["persona"], m["value"]) for m in socket.messages("stance") if m["value"] is not None]


async def test_starts_in_trio_and_hello_says_so(trio):
    session, *_ = trio
    assert session.layout_view() == {"type": "layout", "mode": "trio", "focus": "marina"}
    solo = Session(make_config(), Hub(), FakeLLM(), FakeMemory())
    assert solo.layout == "solo"


async def test_agreement_stops_the_debate(trio):
    session, llm, memory, device, panel = trio
    llm.replies = ["[SI] Sí, y además pruébalo esta semana.", "[SI] Sí, si lo apuntas todo.",
                   "[SI] Sí, sale a cuenta.", "[SI] Los tres decimos que sí."]
    reply, _, error = await session.chat("¿Es buena idea abrir una cafetería?")
    assert error is None
    assert len(llm.calls) == 4
    assert personas_of(device) == ["marina", "jotah", "mateo", "marina"]
    assert stances(panel) == [("marina", "agree"), ("jotah", "agree"), ("mateo", "agree")]
    assert "[SI]" not in reply and "Los tres decimos que sí." in reply
    systems = {c[0]["content"] for c in llm.calls}
    assert len(systems) == 1
    assert "Marina: [SI] Sí, y además pruébalo esta semana." in llm.calls[1][1]["content"]
    assert "Te toca, Jotah" in llm.calls[1][1]["content"]
    await until(lambda: session._turn is None, message="turn end")
    assert memory.logged[0][1:] == ("user", "¿Es buena idea abrir una cafetería?")
    assert [(r, t) for (_, r, _), t in zip(memory.logged, memory.threads)] == [
        ("user", "marina"), ("assistant", "marina"), ("assistant", "jotah"), ("assistant", "mateo"),
        ("assistant", "marina")]
    assert all("[" not in text for _, _, text in memory.logged)


async def test_max_rounds_then_a_closing_line(trio):
    session, llm, memory, device, panel = trio
    llm.replies = ["[SI] Sí.", "[NO] No.", "[DUDA] Depende."] * 2
    reply, _, _ = await session.chat("¿Cambio de trabajo?")
    assert len(llm.calls) == 6
    assert reply.endswith("Hasta aquí el juicio: Marina dice que sí, Jotah dice que no y Mateo duda.")
    assert personas_of(device) == ["marina", "jotah", "mateo"] * 2 + ["marina"]
    assert stances(panel)[:3] == [("marina", "agree"), ("jotah", "disagree"), ("mateo", "unsure")]


async def test_a_new_question_clears_the_stances(trio):
    session, llm, _, _, panel = trio
    llm.replies = ["[SI] Sí."] * 4 + ["[NO] No."] * 4
    await session.chat("¿Primera?")
    before = len(panel.messages("stance"))
    await session.chat("¿Segunda?")
    cleared = panel.messages("stance")[before:before + 3]
    assert [m["value"] for m in cleared] == [None, None, None]


async def test_barge_in_stops_the_debate(trio):
    session, llm, memory, device, panel = trio
    session.tts = FakeTTS(delay=0.05)
    llm.delay = 0.02
    llm.replies = ["[SI] Sí, y además una cosa más larga."] * 3 + ["[NO] No, nada de eso, ni hablar."] * 6
    await session.on_text("¿Es buena idea?")
    await until(lambda: personas_of(device)[-1:] == ["jotah"], message="Jotah speaking", timeout=5)
    await session.on_vad(True)
    await until(lambda: session._turn is None, message="debate stopped")
    assert panel.messages("interrupt")
    assert "mateo" not in personas_of(device)


async def test_quiet_command_stops_quietly(trio):
    session, llm, memory, device, panel = trio
    session.tts = FakeTTS(delay=0.05)
    llm.delay = 0.02
    llm.replies = ["[SI] Sí, y además una cosa más larga."] * 9
    await session.on_text("¿Es buena idea?")
    await until(lambda: len(llm.calls) >= 2, message="second debater", timeout=5)
    calls = len(llm.calls)
    reply, _, _ = await session.chat("cállense")
    assert reply == "Vale." and len(llm.calls) == calls
    assert ("anon", "user", "cállense") not in [(m[0], m[1], m[2]) for m in memory.logged]
    assert all(text != "cállense" for _, _, text in memory.logged)


async def test_quick_answer_after_a_debate(trio):
    session, llm, memory, device, panel = trio
    session.tts = FakeTTS(delay=0.05)
    llm.delay = 0.02
    llm.replies = ["[SI] Sí, y además una cosa más larga."] * 2 + ["[SI] En resumen: sí, empieza pequeño."]
    await session.on_text("¿Es buena idea?")
    await until(lambda: len(llm.calls) >= 2, message="second debater", timeout=5)
    reply, _, _ = await session.chat("dame la respuesta rápido")
    assert reply == "En resumen: sí, empieza pequeño."
    quick = llm.calls[-1][1]["content"]
    assert "¿Es buena idea?" in quick and "La persona quiere la respuesta ya" in quick


async def test_a_name_goes_solo_without_farewell_and_back_to_trio(trio):
    session, llm, memory, device, panel = trio
    llm.replies = ["Creo que sí, y además puedes probarlo."]
    reply, _, _ = await session.chat("Mateo, ¿qué opinas de abrir una cafetería?")
    assert reply == "Creo que sí, y además puedes probarlo."
    assert session.layout == "solo" and session.personas.active_id == "mateo"
    assert panel.messages("layout")[-1] == {"type": "layout", "mode": "solo", "focus": "mateo"}
    assert personas_of(device) == ["mateo"]
    assert memory.get_relation(session.person.id, "marina").switched_away == 0
    assert llm.calls[0][0]["content"].startswith("Eres Mateo.")
    reply, _, _ = await session.chat("quiero ver a los 3")
    assert reply == "" and session.layout == "trio"
    assert panel.messages("layout")[-1] == {"type": "layout", "mode": "trio", "focus": "mateo"}
    assert len(llm.calls) == 1


async def test_panel_switch_from_trio_is_silent(trio):
    session, llm, memory, device, panel = trio
    await session.set_persona("jotah")
    assert session.layout == "solo" and session.personas.active_id == "jotah"
    assert not llm.calls and not device.messages("audio")
    assert panel.messages("layout")[-1]["focus"] == "jotah"


async def test_trio_warms_up_the_council_prompt(trio):
    session, llm, *_ = trio
    await session.schedule_prime()
    assert llm.warmups[-1][0]["content"].startswith("Sois los personajes")
