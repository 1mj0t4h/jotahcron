from __future__ import annotations

import pytest

from fakes import FakeLLM
from jotahcron.text import decimal_comma
from test_vertical import device


@pytest.mark.parametrize("raw, said", [
    ("Tu lote tiene 86.7 hectáreas.", "Tu lote tiene 86,7 hectáreas."),
    ("El índice verde es 0.58, en subida.", "El índice verde es 0,58, en subida."),
    ("Son 86.7.", "Son 86,7."),
    ("Guardar deja 5.5 dólares más por tonelada, con 6.5 de costo.",
     "Guardar deja 5,5 dólares más por tonelada, con 6,5 de costo."),
    ("1250.5 toneladas", "1250,5 toneladas"),
    ("Ocho punto siete hectáreas.", "Ocho coma siete hectáreas."),
    ("ochenta y seis punto siete hectáreas", "ochenta y seis coma siete hectáreas"),
    ("cero punto cincuenta y ocho", "cero coma cincuenta y ocho"),
    ("Son 12.355 dólares en total.", "Son 12355 dólares en total."),
    ("Margen: 603.600 pesos por hectárea, 52.316.400 en total.", "Margen: 603600 pesos por hectárea, 52316400 en total."),
    ("Son 12.355,5 toneladas.", "Son 12355,5 toneladas."),
])
def test_a_decimal_point_becomes_a_comma(raw, said):
    assert decimal_comma(raw) == said


@pytest.mark.parametrize("text", [
    "Son 12355 dólares.",
    "El índice es 0.580.",
    "La versión 1.2.3 y la v2.5 siguen igual.",
    "El 26.11.2026 no cambia.",
    "86,7 hectáreas",
    "El punto dos del contrato.",
    "Llegamos a un punto medio.",
    "Llegamos a un punto",
])
def test_what_is_not_a_decimal_is_left_alone(text):
    assert decimal_comma(text) == text


@pytest.mark.parametrize("before, piece, said", [
    ("", "Tienes unas ocho punto", "Tienes unas ocho coma"),
    ("El índice es cero", "punto cinco ocho y viene subiendo.", "coma cinco ocho y viene subiendo."),
    ("Son ochenta y seis", "punto siete hectáreas.", "coma siete hectáreas."),
    ("Son 86", "punto siete hectáreas.", "coma siete hectáreas."),
    ("Ese es", "punto dos del contrato.", "punto dos del contrato."),
    ("", "punto cinco del contrato.", "punto cinco del contrato."),
])
def test_a_decimal_cut_between_two_pieces_is_said_with_a_comma(before, piece, said):
    assert decimal_comma(piece, before) == said


async def test_a_spoken_decimal_at_the_start_of_a_reply_is_said_with_a_comma(device):
    for reply, said in (("El índice es cero punto cinco ocho y viene subiendo.", "El índice es cero coma cinco ocho y viene subiendo."),
                        ("Tienes unas ocho punto siete hectáreas para revisar en la esquina norte.",
                         "Tienes unas ocho coma siete hectáreas para revisar en la esquina norte.")):
        d = device({"vertical": {"active": "agrotech"}}, llm=FakeLLM(reply, piece_chars=2))
        done = await d.say("¿cómo viene el cultivo?")
        spoken = [m["text"] for m in d.device.messages() if m["type"] in ("audio", "speak_text") and m["text"]]
        assert len(spoken) > 1
        assert " ".join(spoken) == said and done["text"] == said


async def test_in_a_vertical_the_reply_is_said_and_shown_with_a_decimal_comma(device):
    d = device({"vertical": {"active": "agrotech"}}, llm=FakeLLM("Tu lote tiene 86.7 hectáreas."))
    done = await d.say("¿cuántas hectáreas tengo?")
    spoken = [m["text"] for m in d.device.messages() if m["type"] in ("audio", "speak_text")]
    assert " ".join(spoken) == "Tu lote tiene 86,7 hectáreas."
    assert done["text"] == "Tu lote tiene 86,7 hectáreas."


async def test_normal_mode_says_the_reply_as_the_model_wrote_it(device):
    d = device(llm=FakeLLM("Pi vale 3.14 más o menos."))
    await d.say("¿cuánto vale pi?")
    spoken = [m["text"] for m in d.device.messages() if m["type"] in ("audio", "speak_text")]
    assert " ".join(spoken) == "Pi vale 3.14 más o menos."


def _spoken(d) -> str:
    return " ".join(m["text"] for m in d.device.messages() if m["type"] in ("audio", "speak_text") and m["text"])


async def test_an_example_value_said_without_the_word_gets_the_label_once(device):
    reply = "El margen es de 503 dólares por hectárea. En total son 43597 dólares."
    d = device({"vertical": {"active": "agrotech"}}, llm=FakeLLM(reply, piece_chars=2))
    done = await d.say("¿cuál es el margen?")
    said = "El margen es de 503 dólares por hectárea. Es un dato de ejemplo. En total son 43597 dólares."
    assert _spoken(d) == said and done["text"] == said


@pytest.mark.parametrize("reply", [
    "El margen de ejemplo es de 503 dólares por hectárea.",
    "Sembraste el 7 de septiembre. Lo detectó el radar NISAR.",
    "Tu lote tiene 86,7 hectáreas de maíz en Casilda.",
])
async def test_a_reply_that_says_it_or_uses_no_example_value_is_left_alone(device, reply):
    d = device({"vertical": {"active": "agrotech"}}, llm=FakeLLM(reply))
    await d.say("¿qué me cuentas del lote?")
    assert _spoken(d) == reply


async def test_normal_mode_never_adds_the_label(device):
    d = device(llm=FakeLLM("El margen es de 503 dólares por hectárea."))
    await d.say("¿cuál es el margen?")
    assert _spoken(d) == "El margen es de 503 dólares por hectárea."


async def test_an_estimated_date_said_without_the_word_gets_its_label(device):
    d = device({"vertical": {"active": "agrotech"}}, llm=FakeLLM("La cosecha es el 10 de marzo. Faltan 104 días."))
    done = await d.say("¿cuándo es la cosecha?")
    said = "La cosecha es el 10 de marzo. Es una fecha estimada. Faltan 104 días."
    assert _spoken(d) == said and done["text"] == said
    labelled = device({"vertical": {"active": "agrotech"}}, llm=FakeLLM("La cosecha está estimada para el 10 de marzo."))
    await labelled.say("¿cuándo es la cosecha?")
    assert _spoken(labelled) == "La cosecha está estimada para el 10 de marzo."
