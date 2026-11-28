from __future__ import annotations

import asyncio

from fakes import FakeLLM, until
from test_vertical import make_app


class HeldLLM(FakeLLM):

    def __init__(self, *replies, **kw):
        super().__init__(*replies, **kw)
        self.release = asyncio.Event()

    async def warmup(self, role="chat", messages=None):
        result = await super().warmup(role, messages)
        await self.release.wait()
        return result


async def test_a_mode_change_during_a_warm_up_of_the_old_prompt_warms_the_new_one(tmp_path):
    llm = HeldLLM()
    rt = make_app(tmp_path, llm=llm).state.runtime
    rt.session.start()
    rt.warmup, rt.providers["llm"]["ok"] = True, True
    try:
        rt.session.schedule_prime()
        await until(lambda: llm.warmups, message="normal warm-up")
        assert "Modo Agrotech" not in llm.warmups[-1][0]["content"]
        rt.cfg.patch({"vertical": {"active": "agrotech"}})
        assert await rt.sync_vertical() is True
        llm.release.set()
        await until(lambda: len(llm.warmups) >= 2, message="agrotech warm-up")
        assert llm.warmups[-1][0]["content"].endswith("dilo siempre con esas palabras.")
    finally:
        llm.release.set()
        await rt.session.stop()


def test_mateo_hears_what_is_loaded_per_day_with_its_unit(tmp_path):
    from test_vertical import agro_state
    block = agro_state(tmp_path).prompt_block("mateo")
    assert "Días de cosecha: 4, cargando 7 camiones por día." in block


import copy
import json

import pytest

from test_vertical import EXAMPLE, PAYLOAD, agro_state, own_copy, own_file

EXAMPLE_TEXT = json.dumps(EXAMPLE, ensure_ascii=False, indent=2)


def _problem(tmp_path, text: str | bytes) -> str:
    path = own_file(tmp_path, "")
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    view = agro_state(tmp_path).view()
    assert view["current"]["own"] is False and view["current"]["data"] == PAYLOAD["current"]["data"]
    return view["problem"]


@pytest.mark.parametrize("edit, says", [
    (lambda t: t.replace('"camino_cortado_dias": 2\n', '"camino_cortado_dias": 2,\n'), "sobra una coma antes de «}»"),
    (lambda t: t.replace('"hecho": false\n      }\n    ]', '"hecho": false\n      },\n    ]'), "sobra una coma antes de «]»"),
    (lambda t: t.replace('"hectareas": 86.7', '"hectareas": 86,7'), "un número tiene coma decimal (va con punto: 86.7)"),
    (lambda t: t.replace('"cultivo": "maíz"', '"cultivo": maíz'), "un texto va entre comillas"),
    (lambda t: t.replace('"cultivo": "maíz"', '"cultivo": "maíz'), "faltan las comillas que cierran un texto"),
    (lambda t: t.replace('"cultivo": "maíz",', '"cultivo": "maíz"'), "falta una coma entre dos valores"),
    (lambda t: "", "el archivo está vacío"),
])
def test_a_file_that_is_not_json_says_on_which_line_and_what_is_wrong(tmp_path, edit, says):
    text = edit(EXAMPLE_TEXT)
    assert text != EXAMPLE_TEXT
    problem = _problem(tmp_path, text)
    assert problem.startswith("No uso tu archivo kb/agrotech/lote.json: ") and says in problem
    if text.strip():
        assert "no es JSON válido en la línea " in problem and "cerca de «" in problem


def test_a_trailing_comma_names_its_line(tmp_path):
    text = EXAMPLE_TEXT.replace('"camino_cortado_dias": 2\n', '"camino_cortado_dias": 2,\n')
    line = text[:text.index('"camino_cortado_dias": 2,')].count("\n") + 1
    assert (f'en la línea {line}, cerca de «"camino_cortado_dias": 2,»: sobra una coma antes de «}}»'
            in _problem(tmp_path, text))


def test_a_number_written_as_a_text_and_a_file_saved_as_ansi_say_how_to_fix_them(tmp_path):
    source = copy.deepcopy(EXAMPLE)
    source["lote"]["hectareas"] = "86,7"
    assert "«lote.hectareas» tiene que ser un número sin comillas y con punto decimal, como 86.7" in _problem(
        tmp_path, json.dumps(source, ensure_ascii=False))
    assert "no está guardado como UTF-8" in _problem(tmp_path, EXAMPLE_TEXT.encode("cp1252"))


def test_an_own_file_that_still_says_ejemplo_is_used_and_the_panel_says_why_it_is_called_an_example(tmp_path):
    source = own_copy()
    source["ejemplo"] = True
    source["lote"]["hectareas"] = 120
    own_file(tmp_path, source)
    state = agro_state(tmp_path)
    view = state.view()
    assert view["current"]["data"]["lote"]["hectareas"] == 120 and view["current"]["example"] is True
    assert view["problem"] == ('Uso tu archivo kb/agrotech/lote.json, pero dice "ejemplo": true, así que los personajes '
                               'lo presentan como datos de ejemplo: si son tus datos, cámbialo a "ejemplo": false.')
    source["ejemplo"] = False
    own_file(tmp_path, source)
    assert agro_state(tmp_path).view()["problem"] is None


def _in_pesos(rate: int = 1200) -> dict:
    source = copy.deepcopy(EXAMPLE)
    source.update(ejemplo=False, moneda="pesos", simbolo_moneda="$")
    source["de_ejemplo"] = [part for part in source["de_ejemplo"] if part not in ("finanzas", "logistica")]
    fin, log = source["finanzas"], source["logistica"]
    fin["precio_us_t"] *= rate
    fin["serie_precio_us_t"] = [[month, value * rate] for month, value in fin["serie_precio_us_t"]]
    for item in fin["futuros"]:
        item["us_t"] *= rate
    fin["vendido_us_t"] *= rate
    fin["costos_us_ha"] = {key: value * rate for key, value in fin["costos_us_ha"].items()}
    fin["costo_financiero_us_t_mes"] *= rate
    fin["seguro"]["suma_asegurada_us_ha"] *= rate
    fin["credito"]["monto_us"] *= rate
    for place in (log["acopio"], log["puerto"]):
        place["flete_us_t"] *= rate
    log["silobolsa_costo_us_t"] *= rate
    return source


def test_a_file_in_pesos_is_used_and_the_characters_say_pesos(tmp_path):
    own_file(tmp_path, _in_pesos())
    state = agro_state(tmp_path)
    view = state.view()
    assert view["problem"] is None and view["current"]["example"] is False
    block = state.prompt_block("marina")
    assert "222000 pesos la tonelada" in block and "603420 pesos por hectárea, 52316514 en total" in block
    assert "dólares" not in block and "Datos de la persona:" in block


def test_a_file_in_pesos_with_the_dollar_symbol_says_so(tmp_path):
    source = _in_pesos()
    source["simbolo_moneda"] = "US$"
    problem = _problem(tmp_path, json.dumps(source, ensure_ascii=False))
    assert "«simbolo_moneda» dice «US$» pero «moneda» dice «pesos»" in problem


def test_a_file_in_dollars_keeps_its_sane_ranges(tmp_path):
    source = copy.deepcopy(EXAMPLE)
    source["finanzas"]["precio_us_t"] = 222000
    assert "«finanzas.precio_us_t» tiene que estar entre 1 y 10000" in _problem(
        tmp_path, json.dumps(source, ensure_ascii=False))


def test_one_truck_one_millimetre_and_one_kilometre_are_said_in_the_singular(tmp_path):
    source = own_copy()
    share = 3 / source["lote"]["hectareas"]
    source["lote"]["hectareas"] = 3
    for zone in source["monitoreo"]["zonas"]:
        zone["hectareas"] = round(zone["hectareas"] * share, 2)
    source["clima"]["pronostico_7_dias_mm"] = 1
    source["logistica"]["acopio"]["km_de_tierra"] = 1
    own_file(tmp_path, source)
    state = agro_state(tmp_path)
    assert state.view()["problem"] is None
    blocks = "\n".join(state.prompt_block(who) for who in ("jota", "mateo", "marina", "bruno"))
    for right in ("toneladas, 1 camión.", "cargando 1 camión por día.", "Pronóstico: 1 milímetro esta semana",
                  "Camino: 1 kilómetro de tierra"):
        assert right in blocks
    for wrong in ("camiones", "milímetros", "kilómetros", "días", "toneladas", "hectáreas"):
        assert f" 1 {wrong}" not in blocks
    source["de_ejemplo"] = list(EXAMPLE["de_ejemplo"])
    own_file(tmp_path, source)
    mixed = "\n".join(agro_state(tmp_path).prompt_block(who) for who in ("jota", "bruno"))
    for right in ("Cosecha de ejemplo: 29 toneladas, 1 camión.", "Pronóstico de ejemplo: 1 milímetro esta semana"):
        assert right in mixed
    assert " 1 camiones" not in mixed and " 1 milímetros" not in mixed


def _low_cells_middle(where: str) -> tuple[float, float]:
    from datetime import date

    from jotahcron.verticals.agrotech import calc

    source = copy.deepcopy(EXAMPLE)
    source["lote"]["contorno"] = [[0, 0], [1, 0], [1, 1], [0, 1]]
    source["monitoreo"]["zona_baja"] = where
    calc.validate(source)
    grid = calc.build(source, date(2026, 11, 26))["monitoreo"]["grilla"]
    low_from, low_to = next(z["ndvi"] for z in source["monitoreo"]["zonas"] if z["nombre"] == "bajo")
    cells = [(col, row) for row, values in enumerate(grid["ndvi"]) for col, value in enumerate(values)
             if value is not None and low_from <= value <= low_to]
    assert cells
    return (sum(c for c, _ in cells) / len(cells) / (grid["columnas"] - 1),
            sum(r for _, r in cells) / len(cells) / (grid["filas"] - 1))


@pytest.mark.parametrize("where, east, south", [
    ("el bajo del sur", None, True),
    ("la esquina norte", None, False),
    ("la esquina noreste", True, False),
    ("el sector sudoeste", False, True),
    ("la franja del este", True, None),
    ("el borde oeste, contra el alambrado", False, None),
    ("al sur y al este de la tranquera", True, True),
    ("el bajo de este lote", None, False),
    ("el bajo", None, False),
])
def test_the_low_zone_is_drawn_on_the_side_the_file_names(where, east, south):
    x, y = _low_cells_middle(where)
    if east is not None:
        assert (x > 0.6) if east else (x < 0.4)
    if south is not None:
        assert (y > 0.6) if south else (y < 0.4)
