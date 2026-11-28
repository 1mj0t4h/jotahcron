from datetime import date

import pytest

from fakes import default_config
from jotahcron.config import ROOT
from jotahcron.verticals.state import VerticalState

DAY = date(2026, 11, 27)


@pytest.fixture
def state(tmp_path):
    kb = tmp_path / "kb"
    kb.mkdir()
    cfg = default_config({"vertical": {"active": "agrotech", "dir": str(ROOT / "vertical")},
                          "knowledge": {"dir": str(kb)}})
    return VerticalState(cfg, names={"jota": "Jota"}.get, today=lambda: DAY)


def test_the_mode_ships_three_lots_and_the_page_gets_them_all(state):
    data = state.view()["current"]["data"]
    assert [lot["nombre"] for lot in data["lotes"]] == ["Casilda", "Rosario", "Tandil"]
    assert data["foco"] is None and data["lote"]["lugar"] == "Casilda, Santa Fe"
    crops = [lot["data"]["lote"]["cultivo"] for lot in data["lotes"]]
    assert crops == ["maíz", "soja", "trigo"]
    assert all("calculos" in lot["data"]["finanzas"] for lot in data["lotes"])


@pytest.mark.parametrize("text", ["muéstrame mis lotes", "¿Qué lotes tengo?", "mis campos", "¿Cuáles son mis lotes?"])
def test_asking_for_the_lots_lists_them_and_asks_which(state, text):
    assert state.lots_reply(text) == ("Tienes tres lotes: Casilda, 86,7 hectáreas de maíz; Rosario, 120 hectáreas de "
                                      "soja; y Tandil, 150 hectáreas de trigo. ¿Cuál?")


@pytest.mark.parametrize("text", ["compara mis lotes", "¿cuál de mis lotes es más rentable?", "¿cómo está mi lote?",
                                  "¿cuánto cuesta el flete a Rosario?", "¿cuál es el margen?"])
def test_a_real_question_goes_to_the_model(state, text):
    assert state.lots_reply(text) is None


def test_naming_a_lot_puts_it_in_focus_and_the_page_draws_that_one(state):
    assert state.notice("¿cómo viene el lote de Rosario?") is True
    assert state.focus() == "rosario" and state.notice("y en Rosario, ¿llovió?") is False
    data = state.view()["current"]["data"]
    assert data["foco"] == "Rosario" and data["lote"]["nombre"] == "La Rinconada"
    assert state.notice("¿cuánto cuesta el flete al puerto de Gran Rosario?") is False
    assert state.notice("compara Tandil con Casilda") is False and state.focus() == "rosario"
    assert state.notice("¿y en Gardey, cómo viene?") is True and state.focus() == "tandil"


@pytest.mark.parametrize("text", ["Rosario", "el de Rosario", "el lote de Rosario", "La Rinconada", "Zavalla, por favor"])
def test_choosing_a_lot_answers_at_once(state, text):
    assert state.lots_reply(text) == ("Rosario: La Rinconada, 120 hectáreas de soja en Zavalla, Rosario, Santa Fe, en "
                                      "emergencia. ¿Qué quieres saber?")


def test_everything_about_a_lot_covers_numbers_traceability_and_profit(state):
    said = state.lots_reply("dime todo sobre el lote de Tandil")
    for part in ("150 hectáreas de trigo", "cosecha se estima para el 20 de diciembre", "índice verde 0,61",
                 "el nitrógeno alcanza", "Rotación: 2023/24 soja", "Trazabilidad: 3 de 7 pasos",
                 "margen de 210 dólares por hectárea", "flete al puerto de Quequén", "son de ejemplo"):
        assert part in said, part
    assert state.lots_reply("dime todo sobre mi lote") == "¿De cuál lote? Casilda, Rosario o Tandil."
    state.notice("Casilda")
    assert state.lots_reply("cuéntame todo del lote").startswith("El lote de Casilda, Lote de prueba")


def test_jota_knows_the_chosen_lot_in_full_and_the_others_in_short(state):
    block = state.prompt_block("jota")
    assert "presentas los lotes de la persona: Casilda, Rosario y Tandil." in block
    assert "pregúntale cuál (Casilda, Rosario o Tandil)" in block
    state.notice("Tandil")
    block = state.prompt_block("jota")
    assert "Lote elegido: Tandil." in block and "Tu lote: 150 hectáreas de trigo" in block
    for part in ("Fertilización: fosfato monoamónico, 90 kilos por hectárea a la siembra, hecho",
                 "Nitrógeno: el trigo necesita unos 156 kilos por hectárea", "Rotación: 2023/24 soja",
                 "El de mayor margen por hectárea es Casilda"):
        assert part in block, part
    assert "Casilda, maíz, 86,7 hectáreas, margen 503 dólares" in block


def test_fertilization_balances_what_the_crop_needs(state):
    state.notice("Casilda")
    block = state.prompt_block("jota")
    assert "faltan unos 52, unos 113 kilos más de urea" in block
    assert "Fertilización de ejemplo: fosfato monoamónico, 100 kilos por hectárea a la siembra, sin registro" in block
    state.notice("Rosario")
    assert "la soja lo fija con el inoculante" in state.prompt_block("jota")
