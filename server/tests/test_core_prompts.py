from datetime import datetime

import pytest

from fakes import FakeLLM, FakeMemory, FakeSocket, FakeTTS, make_config
from jotahcron import prompts
from jotahcron.hub import Hub
from jotahcron.interfaces import Person, Turn
from jotahcron.personas import Registry
from jotahcron.session import Session

PERSONA = Registry(make_config().section("personas")).active
GUEST = Person("invitado", "Invitado", "", "", is_guest=True)
ANA = Person("ana", "Ana", "", "")


def turn(role, text, n=[0]):
    n[0] += 1
    return Turn(id=f"x{n[0]}", ts="", role=role, text=text)


async def run_turns(memory, texts):
    llm = FakeLLM()
    hub = Hub()
    hub.add(FakeSocket(), "panel")
    session = Session(make_config(), hub, llm, memory, tts=FakeTTS())
    session.start()
    for text in texts:
        await session.chat(text)
    await session.stop()
    return llm.calls


async def test_system_prompt_is_byte_identical_across_turns_and_memories_stay_out_of_history():
    memory = FakeMemory(recall=["Le gusta el café sin azúcar."])
    calls = await run_turns(memory, ["hola", "¿qué tal?", "cuéntame algo"])

    systems = {call[0]["content"] for call in calls}
    assert len(systems) == 1
    system = systems.pop()
    assert "<contexto>" in system and "Ahora:" not in system and "café" not in system
    for call in calls:
        *earlier, last = call
        assert last["role"] == "user" and "Recuerdos:\n- Le gusta el café sin azúcar." in last["content"]
        assert "Ahora: " in last["content"]
        assert not any("café" in m["content"] or "<contexto>" in m["content"] for m in earlier[1:])


async def test_generation_stops_if_the_model_starts_writing_the_context_block():
    llm = FakeLLM()
    session = Session(make_config(), Hub(), llm, FakeMemory())
    await session.chat("hola")
    await session.stop()
    assert set(prompts.STOP_SEQUENCES) <= set(llm.options[0]["stop"])
    assert all(prompts.context_block([], datetime(2026, 1, 1)).startswith(s) or s.startswith("</")
               for s in prompts.STOP_SEQUENCES)


async def test_each_request_extends_the_previous_one_so_the_cache_prefix_holds():
    calls = await run_turns(FakeMemory(recall=["Vive en Lima."]), ["hola", "¿qué tal?", "adiós"])
    for previous, current in zip(calls, calls[1:]):
        assert current[: len(previous) - 1] == previous[:-1]
        user_text = previous[-1]["content"].split("\n\n<contexto>")[0]
        assert current[len(previous) - 1] == {"role": "user", "content": user_text}


async def test_profile_change_changes_the_system_prompt():
    memory = FakeMemory(profile={"ana": ["Le gusta correr."]})
    ana = memory.get_or_create_person("Ana")
    llm = FakeLLM()
    session = Session(make_config(), Hub(), llm, memory)
    await session.activate(ana)
    await session.chat("hola")
    memory.profile["ana"] = ["Le gusta correr.", "Tiene un gato."]
    await session.chat("hola otra vez")
    await session.stop()
    assert llm.calls[0][0] != llm.calls[1][0]
    assert "- Tiene un gato." in llm.calls[1][0]["content"]


def test_guest_prompt_asks_for_the_name_and_named_prompt_lists_the_profile():
    guest = prompts.system_prompt(PERSONA, GUEST, [])
    named = prompts.system_prompt(PERSONA, ANA, ["Vive en Lima.", "Tiene un gato."])
    assert "Aún no sabes con quién hablas" in guest and "pregúntale su nombre" in guest
    assert "Hablas con Ana.\nLo que sabes de Ana:\n- Vive en Lima.\n- Tiene un gato." in named
    assert "pregúntale su nombre" not in named
    assert guest.startswith("Eres Marina. Tu rol: mejora continua.\nCompañera holográfica")
    assert "dile que eres Marina" in guest


def test_character_block_then_profile_then_relationship():
    jotah = Registry(make_config().section("personas")).get("jotah")
    text = prompts.system_prompt(jotah, ANA, ["Vive en Lima."], max_sentences=2,
                                 relation="Hace un momento Ana te dejó para hablar con Marina.")
    order = [text.index(part) for part in ("Eres Jotah. Tu rol: trazabilidad.", "Compañero holográfico sereno",
                                           "Nada te ofende.", "De 1 a 2 frases cortas", "Hablas con Ana.",
                                           "- Vive en Lima.", "Hace un momento Ana te dejó")]
    assert order == sorted(order)
    assert prompts.system_prompt(jotah, ANA, []) == prompts.system_prompt(jotah, ANA, [])
    assert "te dejó" not in prompts.system_prompt(jotah, ANA, [])


def test_greeting_instruction_quotes_the_request():
    assert prompts.greeting_instruction(ANA, "Marina", "quiero hablar con Jotah de la luna") == (
        "[Ana estaba hablando con Marina y acaba de pedir hablar contigo. Dijo: «quiero hablar con Jotah de la "
        "luna». Saluda a Ana en una o dos frases, en tu estilo y según cómo te sientes.]")
    from_panel = prompts.greeting_instruction(GUEST, "Jotah")
    assert "Dijo" not in from_panel and from_panel.startswith("[La persona estaba hablando con Jotah")


def test_system_prompt_stays_compact():
    cast = Registry(make_config().section("personas"))
    for persona in cast:
        assert prompts.estimate_tokens(prompts.system_prompt(persona, GUEST, [], team=cast.others(persona.id))) < 470


def test_context_block_format():
    block = prompts.context_block(["Le gusta el té."], datetime(2026, 11, 21, 9, 5))
    assert block == "<contexto>\nAhora: sábado 21 de noviembre de 2026, 09:05.\nRecuerdos:\n- Le gusta el té.\n</contexto>"
    assert "Recuerdos" not in prompts.context_block([], datetime(2026, 1, 1))


def test_consecutive_user_messages_are_joined():
    history = [turn("user", "hola"), turn("assistant", "Hola."), turn("user", "oye"), turn("user", "¿me oyes?")]
    messages = prompts.build_messages("S", history, [], datetime(2026, 1, 1))
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    assert messages[-1]["content"].startswith("oye\n¿me oyes?\n\n<contexto>")


def test_build_messages_requires_the_user_turn_last():
    with pytest.raises(ValueError):
        prompts.build_messages("S", [turn("user", "hola"), turn("assistant", "Hola.")], [], datetime(2026, 1, 1))


def test_history_is_trimmed_in_blocks():
    history, starts = [], []
    for i in range(40):
        history.append(turn("user" if i % 2 == 0 else "assistant", f"mensaje {i}"))
        history = prompts.trim_history(history, max_turns=12, budget_tokens=10_000)
        starts.append(history[0].id)
        assert len(history) <= 12 and history[0].role == "user"
    assert len(set(starts)) <= 7


def test_history_is_trimmed_by_token_budget_too():
    history = [turn("user" if i % 2 == 0 else "assistant", "palabra " * 30) for i in range(9)]
    trimmed = prompts.trim_history(history, max_turns=100, budget_tokens=500)
    assert sum(prompts.estimate_tokens(t.text) for t in trimmed) <= 250
    assert trimmed[-1] is history[-1] and trimmed[0].role == "user" and len(trimmed) == 3


def test_history_budget_follows_num_ctx():
    assert prompts.history_budget(4096) == 4096 - prompts.CONTEXT_RESERVE_TOKENS
    assert prompts.history_budget(8192) > prompts.history_budget(4096)
    assert prompts.history_budget(512) == 256
