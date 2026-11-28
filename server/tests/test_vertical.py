from __future__ import annotations

import copy
import hashlib
import json
import os
import time
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fakes import FakeLLM, FakeMemory, FakeSocket, FakeSTT, FakeTTS, TEST_VERTICALS, default_config, until
from jotahcron import prompts
from jotahcron.app import create_app
from jotahcron.config import DEFAULT_PATH, ROOT
from jotahcron.knowledge import KnowledgeBase
from jotahcron.verticals import NORMAL, VerticalState, load_definitions, mode_request
from jotahcron.verticals import agrotech
from jotahcron.verticals.agrotech import calc

HERE = Path(__file__).resolve().parent
PAYLOAD = json.loads((HERE / "data" / "vertical_payload.example.json").read_text(encoding="utf-8"))
EXAMPLE = json.loads((ROOT / "vertical" / "agrotech" / "lote.ejemplo.json").read_text(encoding="utf-8"))
DAY = date(2026, 11, 26)
PHONE = ("192.168.137.20", 50000)
NAMES = {"jota": "Jota", "marina": "Marina", "bruno": "Bruno", "mateo": "Mateo"}


def make_app(tmp_path, overrides=None, **kw):
    web = tmp_path / "web"
    web.mkdir(exist_ok=True)
    (web / "index.html").write_text("<!doctype html><title>holo</title>", encoding="utf-8")
    kb = tmp_path / "kb"
    kb.mkdir(exist_ok=True)
    cfg = default_config({"knowledge": {"dir": str(kb)}, "memory": {"kb_dir": str(kb)}, **(overrides or {})})
    app = create_app(cfg, warmup=kw.pop("warmup", False), web_dir=web, llm=kw.pop("llm", None) or FakeLLM(),
                     stt=FakeSTT(), tts=FakeTTS(), memory=FakeMemory(), phone_dir=tmp_path / "phone", **kw)
    app.state.runtime.verticals.today = lambda: DAY
    return app


def own_file(tmp_path, source) -> Path:
    path = tmp_path / "kb" / "agrotech" / "lote.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source if isinstance(source, str) else json.dumps(source, ensure_ascii=False), encoding="utf-8")
    return path


def own_copy() -> dict:
    source = copy.deepcopy(EXAMPLE)
    source["ejemplo"] = False
    source.pop("de_ejemplo", None)
    source.pop("fuente", None)
    return source


def agro_state(tmp_path, **overrides) -> VerticalState:
    kb = tmp_path / "kb"
    kb.mkdir(parents=True, exist_ok=True)
    cfg = default_config({"vertical": {"active": "agrotech", **overrides}, "knowledge": {"dir": str(kb)}})
    return VerticalState(cfg, names=NAMES.get, today=lambda: DAY)


class Device:

    def __init__(self, app):
        self.rt = app.state.runtime
        self.session = self.rt.session
        self.device, self.panel = FakeSocket(), FakeSocket()
        self.rt.hub.add(self.device, "device")
        self.rt.hub.add(self.panel, "panel")
        self.session.start()

    def done(self):
        return self.panel.messages("assistant_done")

    async def say(self, text, source="panel"):
        count = len(self.done())
        await self.session.on_text(text, source)
        await until(lambda: len(self.done()) > count, message="assistant_done")
        self.session.on_playback({"type": "playback", "turn": self.done()[-1]["turn"], "event": "drained"})
        await until(lambda: self.session.state == "idle" and self.session._turn is None, message="idle")
        return self.done()[-1]


@pytest.fixture
async def device(tmp_path):
    made = []

    def build(overrides=None, **kw):
        made.append(Device(make_app(tmp_path, overrides, **kw)))
        return made[-1]

    yield build
    for d in made:
        await d.session.stop()


def test_the_vertical_section_ships_with_its_defaults():
    shipped = json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))["vertical"]
    assert shipped == {"active": "normal", "dir": "vertical", "scenes": True, "scene_min_s": 3, "scene_linger_s": 4,
                       "scene_max_s": 45, "voice_switch": True, "handoff": False}


def test_agrotech_is_defined_with_a_track_for_each_specialist_and_the_sixteen_scenes():
    (definition,) = load_definitions(ROOT / "vertical").values()
    assert (definition.id, definition.name, definition.host) == ("agrotech", "Agrotech", "jota")
    assert {k: v.get("persona") for k, v in definition.tracks.items()} == {"A": None, "B": None, "C": None}
    by_track = {}
    for scene in definition.scenes:
        assert scene["id"] == scene["type"] and (scene["words"] or scene["phrases"])
        by_track.setdefault(scene["track"], []).append(scene["id"])
    assert by_track == {"C": ["lotes", "lote", "satelite", "sanidad", "clima", "campana", "trazabilidad"],
                        "A": ["cosecha", "flete", "acopio", "puerto", "caminos"],
                        "B": ["margen", "precio", "seguro", "credito", "compras"]}


def test_a_broken_definition_is_skipped_and_the_others_load(tmp_path, caplog):
    good = tmp_path / "agrotech"
    good.mkdir()
    for path in (ROOT / "vertical" / "agrotech").glob("*.json"):
        (good / path.name).write_bytes(path.read_bytes())
    for folder, text in (("roto", "{no es json"), ("otro", json.dumps({"id": "distinto", "name": "X", "summary": ""})),
                         ("fuera", json.dumps({"id": "fuera", "name": "F", "summary": "",
                                               "data": {"example": "../agrotech/lote.ejemplo.json"}}))):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "vertical.json").write_text(text, encoding="utf-8")
    assert list(load_definitions(tmp_path)) == ["agrotech"]
    assert sum("skipped" in r.getMessage() for r in caplog.records) == 3
    assert load_definitions(tmp_path / "no-existe") == {}


def test_the_numbers_of_the_example_are_the_contracts_golden_ones():
    data = calc.build(EXAMPLE, DAY)
    assert data == PAYLOAD["current"]["data"]
    assert EXAMPLE["lote"] .get("calculos") is None
    logistics, finance = data["logistica"]["calculos"], data["finanzas"]["calculos"]
    assert (logistics["camiones"], logistics["flete_puerto_total_us"]) == (28, 12355)
    assert (finance["margen_us_ha"], finance["rinde_de_indiferencia_t_ha"]) == (503, 6.5)


def test_the_whole_message_for_the_example_is_the_contracts_payload(tmp_path):
    assert agro_state(tmp_path).message() == PAYLOAD


def test_keeping_the_grain_costs_the_months_between_the_two_futures():
    source = copy.deepcopy(EXAMPLE)
    source["finanzas"]["futuros"] = [{"mes": "abril de 2027", "us_t": 178}, {"mes": "octubre de 2027", "us_t": 190}]
    keep = calc.build(source, DAY)["finanzas"]["calculos"]["vender_o_guardar"]
    assert keep["costo_de_guardar_us_t"] == 8.0 and keep["diferencia_us_t"] == 4.0
    assert calc.month_index("setiembre de 2027") == calc.month_index("septiembre 2027") == 2027 * 12 + 8
    assert calc.month_index("pronto") is None


def test_the_date_dependent_values_follow_the_day():
    later = calc.build(EXAMPLE, date(2026, 12, 20))["campana"]["calculos"]
    assert (later["etapa_actual"], later["proxima_etapa"], later["dias_a_cosecha"]) == ("floración", "madurez", 80)
    after = calc.build(EXAMPLE, date(2027, 4, 1))["campana"]["calculos"]
    assert after["dias_a_cosecha"] == 0 and after["avance_pct"] == 100 and after["proxima_tarea"] is None


def test_an_own_file_that_validates_wins_over_the_example(tmp_path):
    source = own_copy()
    source["lote"]["hectareas"] = 120
    own_file(tmp_path, source)
    state = agro_state(tmp_path)
    view = state.view()
    assert view["problem"] is None and view["current"]["example"] is False and view["current"]["own"] is True
    assert view["current"]["data"]["lote"]["calculos"]["toneladas"] == 1140
    for who in ("mateo", "bruno", "jota"):
        block = state.prompt_block(who)
        assert "120 hectáreas" in block and "Datos de la persona:" in block and "Los cargó la persona." in block
        assert "de ejemplo" not in block
        assert state.example_tail(who, "El margen es de 503 dólares y el pronóstico da 38 milímetros.", []) == ""


def test_an_own_file_may_keep_some_parts_as_examples(tmp_path):
    source = copy.deepcopy(EXAMPLE)
    source["de_ejemplo"] = ["logistica", "monitoreo.zonas", "clima.pronostico"]
    source["finanzas"]["precio_us_t"] = 200
    own_file(tmp_path, source)
    state = agro_state(tmp_path)
    assert state.view()["problem"] is None and state.view()["current"]["own"] is True
    marina, mateo, bruno = (state.prompt_block(who) for who in ("marina", "mateo", "bruno"))
    assert "Datos de la persona:" in marina and "200 dólares la tonelada" in marina and "de ejemplo" not in marina
    assert "Datos de ejemplo:" in mateo and mateo.endswith("El lote es real; estas cifras son de ejemplo: dilo si preguntan.")
    assert "Datos del lote:" in bruno and "Pronóstico de ejemplo: 38 milímetros" in bruno
    assert "Tarea de ejemplo" not in bruno and "Esta semana: recorrer a pie la zona de vigor bajo" in bruno
    jota = state.prompt_block("jota")
    margin = calc.build(source, DAY)["finanzas"]["calculos"]["margen_us_ha"]
    assert margin != 503
    assert "Cosecha: 824 toneladas, 28 camiones." in jota and f"Margen: {margin} dólares por hectárea" in jota
    assert "Cosecha de ejemplo" not in jota and "Margen de ejemplo" not in jota
    assert state.example_tail("jota", f"El margen es de {margin} dólares por hectárea.", []) == ""
    assert state.example_tail("jota", "Se esperan 38 milímetros esta semana.", []) == " Es un dato de ejemplo."


def test_de_ejemplo_has_to_be_a_list_of_texts(tmp_path):
    source = copy.deepcopy(EXAMPLE)
    source["de_ejemplo"] = "finanzas"
    own_file(tmp_path, source)
    assert "«de_ejemplo» tiene que ser una lista de textos" in agro_state(tmp_path).view()["problem"]


def _broken(path: str, value):
    def mutate(source):
        *parents, last = path.split(".")
        node = source
        for key in parents:
            node = node[int(key)] if key.isdigit() else node[key]
        if value is KeyError:
            del node[last]
        else:
            node[last] = value
    return mutate


@pytest.mark.parametrize("mutate, where", [
    (_broken("finanzas", KeyError), "«finanzas»"),
    (_broken("lote.hectareas", KeyError), "«lote.hectareas»"),
    (_broken("lote.hectareas", "mucho"), "«lote.hectareas» tiene que ser un número"),
    (_broken("lote.hectareas", True), "«lote.hectareas» tiene que ser un número"),
    (_broken("lote.rinde_esperado_t_ha", 95), "«lote.rinde_esperado_t_ha» tiene que estar entre"),
    (_broken("clima.probabilidad_mas_de_20_mm_pct", 140), "«clima.probabilidad_mas_de_20_mm_pct»"),
    (_broken("campana.etapas.0.fecha", "7 de septiembre"), "«campana.etapas[1].fecha» tiene que ser una fecha"),
    (_broken("campana.etapas.5.fecha", "2026-01-01"), "posterior a la de la «siembra»"),
    (_broken("monitoreo.zonas.2.nombre", "malo"), "«monitoreo.zonas[3].nombre» tiene que ser"),
    (_broken("lote.contorno", [[0, 0], [1, 1]]), "«lote.contorno» tiene que tener entre 3"),
    (_broken("finanzas.compra_conjunta.rubros", ["gasoil"]), "el rubro «gasoil»"),
    (_broken("finanzas.futuros.0.mes", "pronto"), "«finanzas.futuros[1].mes»"),
    (_broken("logistica.acopio.km_de_tierra", 50), "«logistica.acopio.km_de_tierra»"),
    (_broken("trazabilidad.pasos.0.hecho", "si"), "«trazabilidad.pasos[1].hecho» tiene que ser true o false"),
    (_broken("clima.riesgo_helada", "nulo"), "«clima.riesgo_helada» tiene que ser"),
    (_broken("finanzas.precio_us_t", 10), "el precio no alcanza"),
])
def test_an_own_file_with_any_problem_leaves_the_example_and_says_where(tmp_path, mutate, where):
    source = own_copy()
    mutate(source)
    own_file(tmp_path, source)
    view = agro_state(tmp_path).view()
    assert view["current"]["data"] == PAYLOAD["current"]["data"] and view["current"]["own"] is False
    assert view["problem"].startswith("No uso tu archivo kb/agrotech/lote.json: ") and where in view["problem"]
    assert view["problem"].endswith("Mientras tanto, uso el lote de LoTestigo.")


def test_a_mode_whose_own_file_is_an_example_says_so_when_the_persons_file_is_refused(tmp_path):
    folder = tmp_path / "vertical" / "agrotech"
    folder.mkdir(parents=True)
    (folder / "vertical.json").write_text((TEST_VERTICALS / "agrotech" / "vertical.json").read_text(encoding="utf-8"),
                                          encoding="utf-8")
    example = own_copy()
    example["ejemplo"] = True
    (folder / "lote.ejemplo.json").write_text(json.dumps(example, ensure_ascii=False), encoding="utf-8")
    own_file(tmp_path, "{ esto no es json")
    state = agro_state(tmp_path, dir=str(tmp_path / "vertical"))
    view = state.view()
    assert view["current"]["example"] is True and view["current"]["own"] is False
    assert view["problem"].endswith("Mientras tanto, uso los datos de ejemplo.")
    block = state.prompt_block("bruno")
    assert block.splitlines()[1] == "Datos de ejemplo:" and "Zona a revisar: la esquina norte, 8,7 hectáreas" in block
    assert block.endswith("Son de ejemplo, no reales: dilo si preguntan.") and "Datos del lote:" not in block
    assert state.greeting("mateo") == "Hola, soy Mateo. Logística: fletes, acopio y puerto."
    assert state.example_tail("bruno", "El vigor es bueno en el 64 por ciento.", []) == ""


def test_an_own_file_that_is_not_json_says_so(tmp_path):
    own_file(tmp_path, "{ esto no es json")
    assert "no es JSON válido" in agro_state(tmp_path).view()["problem"]
    own_file(tmp_path, "[]")
    assert "tiene que ser un bloque entre llaves" in agro_state(tmp_path).view()["problem"]


def test_the_own_file_is_read_again_when_it_changes_and_the_numbers_when_the_day_does(tmp_path):
    state = agro_state(tmp_path)
    assert state.check() is not None and state.check() is None
    source = copy.deepcopy(EXAMPLE)
    source["lote"]["hectareas"] = 100
    path = own_file(tmp_path, source)
    first = state.check()
    assert first["current"]["data"]["lote"]["calculos"]["toneladas"] == 950
    source["lote"]["hectareas"] = 80
    path.write_text(json.dumps(source), encoding="utf-8")
    os.utime(path, ns=(time.time_ns(), time.time_ns() + 10_000_000))
    assert state.check()["current"]["data"]["lote"]["calculos"]["toneladas"] == 760
    block = state.prompt_block("bruno")
    state.today = lambda: date(2026, 11, 27)
    moved = state.check()
    assert moved["current"]["data"]["campana"]["calculos"]["dias_a_cosecha"] == 103
    assert state.prompt_block("bruno") != block and "faltan 103 días" in state.prompt_block("bruno")
    path.unlink()
    assert state.check()["current"]["own"] is False
    assert path.parent.is_dir() and not path.exists()


def test_normal_mode_reads_no_file(tmp_path, monkeypatch):
    state = agro_state(tmp_path, active="normal")
    monkeypatch.setattr(calc, "build", lambda *a: pytest.fail("computed in normal mode"))
    view = state.view()
    assert view == {"active": "normal", "modes": PAYLOAD["modes"], "current": None, "problem": None}
    assert state.prompt_block("jota") is None and state.greeting("mateo") is None


def test_an_unknown_configured_mode_behaves_as_normal_and_says_so(tmp_path):
    view = agro_state(tmp_path, active="ganaderia").view()
    assert view["active"] == "normal" and view["current"] is None
    assert view["problem"] == "No conozco el modo «ganaderia»: sigo en modo normal."


def test_hello_carries_the_message_and_get_returns_the_same_body(tmp_path):
    app = make_app(tmp_path, {"vertical": {"active": "agrotech"}})
    with TestClient(app) as client:
        body = client.get("/api/vertical").json()
        assert body == {k: v for k, v in PAYLOAD.items() if k != "type"}
        with client.websocket_connect("/ws?role=device") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello" and hello["vertical"] == body


def test_a_mode_change_is_broadcast_and_an_unknown_one_refused(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        with client.websocket_connect("/ws?role=device") as ws:
            assert ws.receive_json()["vertical"]["current"] is None
            assert client.patch("/api/config", json={"vertical": {"active": "Agrotech"}}).status_code == 200
            message = _next(ws, "vertical")
            assert message == PAYLOAD
            refused = client.patch("/api/config", json={"vertical": {"active": "ganaderia"}})
            assert refused.status_code == 400 and "ganaderia" in refused.json()["error"]
            assert client.patch("/api/config", json={"vertical": {"scene_max_s": "mucho"}}).status_code == 400
            assert client.patch("/api/config", json={"vertical": {"handoff": "si"}}).status_code == 400
            assert client.get("/api/config").json()["vertical"]["active"] == "agrotech"
            assert client.patch("/api/config", json={"vertical": {"active": "normal"}}).status_code == 200
            back = _next(ws, "vertical")
            assert back["active"] == "normal" and back["current"] is None
            client.patch("/api/config", json={"vertical": {"active": "normal"}})
            ws.send_json({"type": "ping"})
            assert ws.receive_json()["type"] == "pong"


def _next(ws, kind):
    while True:
        message = ws.receive_json()
        if message["type"] == kind:
            return message


def test_a_phone_gets_the_message_but_can_never_change_the_mode(tmp_path):
    app = make_app(tmp_path, {"vertical": {"active": "agrotech"}})
    app.state.runtime.phone.key = lambda: "s3cret"
    with TestClient(app) as local:
        remote = TestClient(app, base_url="https://testserver", client=PHONE)
        remote.portal = local.portal
        remote.get("/?k=s3cret")
        for method, path, body in [("PATCH", "/api/config", {"vertical": {"active": "normal"}}),
                                   ("GET", "/api/vertical", None)]:
            assert remote.request(method, path, json=body).status_code == 403, (method, path)
        with remote.websocket_connect("/ws?role=device&k=s3cret") as handset:
            assert handset.receive_json()["vertical"]["active"] == "agrotech"
            handset.send_json({"type": "vertical", "active": "normal"})
            handset.send_json({"type": "ping"})
            assert _next(handset, "pong") == {"type": "pong"}
        assert local.get("/api/config").json()["vertical"]["active"] == "agrotech"


async def test_a_mode_change_applies_from_the_next_turn_and_keeps_the_threads(device):
    d = device(llm=FakeLLM("Primera respuesta.", "Segunda respuesta.", delay=0.02))
    count = len(d.done())
    await d.session.on_text("hola, ¿qué tal?", "panel")
    await until(lambda: d.session.state == "thinking" or d.rt.session.llm.calls, message="thinking")
    d.rt.cfg.patch({"vertical": {"active": "agrotech"}})
    await d.rt.sync_vertical()
    await until(lambda: len(d.done()) > count, message="assistant_done")
    assert d.done()[-1]["text"] == "Primera respuesta."
    d.session.on_playback({"type": "playback", "turn": d.done()[-1]["turn"], "event": "drained"})
    await until(lambda: d.session._turn is None, message="idle")
    await d.say("¿y el lote?")
    first, second = d.rt.session.llm.calls
    assert "Modo Agrotech" not in first[0]["content"] and "Modo Agrotech" in second[0]["content"]
    assert [m["content"] for m in second[1:3]] == ["hola, ¿qué tal?", "Primera respuesta."]


NORMAL_PROMPTS = {
    (False, True): {"jota": "a27ad65f5beadfa3", "marina": "c03500e26198baa9", "bruno": "737c74322525208b",
                    "mateo": "48228ca8271911d8"},
    (False, False): {"jota": "63ec74db37dab43b", "marina": "8285ace46b394cb1", "bruno": "9d86e924cc29f5dc",
                     "mateo": "2bb478e395f1b62b"},
    (True, True): {"jota": "238dca9cdc00bbab", "marina": "a5613df93b141cc9", "bruno": "f736f64ca63ca141",
                   "mateo": "3eb24a4434b7034a"},
    (True, False): {"jota": "a1dbc067d55c070d", "marina": "d4f653d83abd4510", "bruno": "bdb13532244908cb",
                    "mateo": "cfcf88a713909de7"},
}


DRAWINGS_RULE_A63D714 = (" Sabes dibujar: si te piden ver o dibujar algo, di que se lo muestras («Mira, una vaca.») y "
                         "descríbelo.")


@pytest.mark.parametrize("personality, drawings", list(NORMAL_PROMPTS))
@pytest.mark.parametrize("active", ["normal", "ganaderia"])
def test_normal_mode_leaves_every_system_prompt_byte_identical(tmp_path, personality, drawings, active):
    app = make_app(tmp_path, {"personas": {"personality": personality}, "visuals": {"enabled": drawings},
                              "vertical": {"active": active}})
    session = app.state.runtime.session
    assert (prompts.DRAWINGS_RULE in session._system_prompt()) is drawings
    then = {p.id: session._system_prompt(p).replace(prompts.DRAWINGS_RULE, DRAWINGS_RULE_A63D714)
            for p in session.personas}
    got = {who: hashlib.sha256(text.encode()).hexdigest()[:16] for who, text in then.items()}
    assert got == NORMAL_PROMPTS[(personality, drawings)]


REAL_RULE = ("si es de otro tema, di quién lo ve; si falta un dato, di que no lo tienes. Son datos reales de satélite, "
             "de LoTestigo; un dato «de ejemplo» o «estimado» dilo siempre con esas palabras.")
FIGURES_RULE = ("si es de otro tema, di quién lo ve; si falta un dato, di que no lo tienes. El lote es real; estas "
                "cifras son de ejemplo: dilo si preguntan.")


@pytest.mark.parametrize("persona, track, head, rule, budget, expect", [
    ("jota", None, "Datos del lote:", REAL_RULE, 360, [
        "Modo Agrotech: presentas el lote.", "Tu lote: 86,7 hectáreas de maíz en Casilda, Santa Fe, en crecimiento.",
        "Ubicación: 33,08 grados sur y 61,19 grados oeste, a 80 metros de altura.",
        "Siembra: el 7 de septiembre, con 6 días de margen; la detectó el radar NISAR, verificada.",
        "Estimado: cosecha el 10 de marzo, faltan 104 días.",
        "Lluvia: 76 milímetros en los 30 días al 14 de noviembre, 16 por ciento menos de lo normal; satélite IMERG.",
        "Uso del suelo: cultivo cada año de 2020 a 2025, según MODIS; la rotación no está registrada.",
        "Trazabilidad: registrado 1 de 7 pasos: siembra, por radar NISAR, verificado; lo demás, sin registro.",
        "Cosecha de ejemplo: 824 toneladas, 28 camiones.",
        "Margen de ejemplo: 503 dólares por hectárea, 43597 en total.",
        "Pronóstico de ejemplo: 38 milímetros esta semana.",
        "Otros temas: Mateo ve fletes, acopio, silobolsas y puerto; Marina ve margen, precios, vender o "
        "guardar, seguro y crédito; Bruno ve el cultivo, la floración, el clima y la trazabilidad."]),
    ("mateo", "A", "Datos de ejemplo:", FIGURES_RULE, 290, [
        "Modo Agrotech, track A: fletes, acopio y puerto.", "Camiones para sacar la cosecha: 28, de 30 toneladas cada uno.",
        "12355 en total; pesa el 8,1 por ciento del precio", "Silobolsas: 5",
        "Otros temas: Marina ve margen, precios, vender o guardar, seguro y crédito; Bruno ve el cultivo, "
        "la floración, el clima y la trazabilidad."]),
    ("marina", "B", "Datos de ejemplo:", FIGURES_RULE, 290, [
        "Modo Agrotech, track B: margen, precios, seguro y crédito.",
        "Rinde de indiferencia: 6,5 toneladas por hectárea.", "Margen si el precio baja 10 por ciento: 331 dólares por hectárea",
        "Seguro de granizo: 27 dólares por hectárea", "1332 de intereses", "ahorras 3191 dólares"]),
    ("bruno", "C", "Datos del lote:", REAL_RULE, 700, [
        "Modo Agrotech, track C: el cultivo, el clima y la trazabilidad.",
        "Siembra: el 7 de septiembre, con 6 días de margen; la detectó el radar NISAR, verificada.",
        "Cultivo: índice verde 0,34 el 31 de octubre, en subida desde 0,23; satélite HLS.",
        "Estimado: floración el 12 de diciembre, faltan 16 días; cosecha el 10 de marzo, faltan 104 días.",
        "Lluvia: 76 milímetros en los 30 días al 14 de noviembre, 16 por ciento menos de lo normal; satélite IMERG.",
        "Trazabilidad: registrado 1 de 7 pasos: siembra, por radar NISAR, verificado; lo demás, sin registro.",
        "Ubicación: 33,08 grados sur y 61,19 grados oeste, a 80 metros de altura.",
        "Suelo: franco arcillo limoso; humedad 20,7 por ciento el 2 de noviembre, satélite SMAP.",
        "Uso del suelo: cultivo cada año de 2020 a 2025, según MODIS; la rotación no está registrada.",
        "Zona urbana: Casilda a 830 metros; posible conflicto: todo el lote a menos de 3000 metros, donde la ley "
        "restringe la aplicación aérea de productos de clase A y B; conviene consultarlo.",
        "Bosque nativo: el lote no lo toca; el protegido más cercano está a 1370 metros.",
        "Vigor de ejemplo: bueno en el 64 por ciento. Zona a revisar de ejemplo: la esquina norte, 8,7 hectáreas.",
        "Pronóstico de ejemplo: 38 milímetros esta semana; helada, riesgo bajo.",
        "Tarea de ejemplo: recorrer a pie la zona de vigor bajo, el 1 de diciembre."]),
])
def test_each_character_gets_its_track_its_ficha_and_the_honesty_rule_within_budget(tmp_path, persona, track, head,
                                                                                    rule, budget, expect):
    state = agro_state(tmp_path)
    block = state.prompt_block(persona)
    assert state.track_of(persona) == track
    for text in expect:
        assert text in block, text
    assert block.endswith(rule)
    assert block.splitlines()[1] == head and block.splitlines()[2].startswith("Tu lote: 86,7 hectáreas")
    assert prompts.estimate_tokens(block) <= budget, prompts.estimate_tokens(block)
    for symbol in ("US$", "%", " ha ", " t ", " km", " "):
        assert symbol not in block, symbol
    assert not any(ch.isdigit() and block[i + 1:i + 2] == "." and block[i + 2:i + 3].isdigit()
                   for i, ch in enumerate(block)), "a thousands separator or a decimal point"


def test_what_is_real_what_is_estimated_and_what_is_an_example_in_the_modes_own_lot(tmp_path):
    state = agro_state(tmp_path)
    view = state.view()
    data = view["current"]["data"]
    assert view["current"]["example"] is False and view["current"]["own"] is False and view["problem"] is None
    assert data["fuente"]["nombre"] == "LoTestigo" and data["fuente"]["nota"] == "datos abiertos de la NASA"
    assert data["de_ejemplo"] == ["lote.rinde_esperado_t_ha", "campana.tareas", "monitoreo.zonas", "clima.pronostico",
                                  "logistica", "finanzas", "fertilizacion"]
    sowing = data["campana"]["etapas"][0]
    assert (sowing["fecha"], sowing["margen_dias"], sowing["sensor"], sowing["origen"]) == ("2026-09-07", 6, "NISAR",
                                                                                           "verificado")
    assert all(stage.get("estimada") is True for stage in data["campana"]["etapas"][1:])
    steps = data["trazabilidad"]["pasos"]
    assert [s["nombre"] for s in steps if s["hecho"]] == ["siembra"] and steps[0]["detalle"] == "radar NISAR, verificado"
    assert data["trazabilidad"]["calculos"]["hechos"] == 1 and data["trazabilidad"]["calculos"]["proximo"] == "fertilización"
    assert data["monitoreo"]["serie_ndvi"] == [["2026-08-28", 0.23], ["2026-10-31", 0.34]]
    assert "focos_de_calor_10_km" not in data["monitoreo"]
    assert data["uso_del_suelo"]["clase"] == "cultivo" and (data["uso_del_suelo"]["desde"], data["uso_del_suelo"]["hasta"]) == (2020, 2025)
    assert data["territorio"]["zona_urbana"]["estado"] == "posible conflicto"
    assert data["territorio"]["bosque_nativo"]["superpone"] is False
    assert state.greeting("mateo") == "Hola, soy Mateo. Logística: fletes, acopio y puerto. Mis cifras son de ejemplo."
    assert state.greeting("marina").endswith("Mis cifras son de ejemplo.")
    assert state.greeting("bruno") == "Hola, soy Bruno. General: el cultivo, el clima y la trazabilidad."
    assert state.greeting("jota") == "Hola, soy Jota. Agrotech: tu lote, el clima, la logística y las finanzas."


@pytest.mark.parametrize("who, said, tail", [
    ("jota", "El margen es de 503 dólares por hectárea.", True),
    ("jota", "En total son 43597 dólares.", True),
    ("jota", "Necesitas 28 camiones para la cosecha.", True),
    ("jota", "El pronóstico es de 38 milímetros esta semana.", True),
    ("bruno", "Debes revisar la esquina norte. Es de 8,7 hectáreas.", True),
    ("bruno", "El vigor es bueno en el 64 por ciento.", True),
    ("bruno", "Hay riesgo de helada bajo.", True),
    ("bruno", "Recorrer a pie la zona el 1 de diciembre.", True),
    ("jota", "El margen de ejemplo es de 503 dólares por hectárea.", False),
    ("bruno", "El pronóstico de ejemplo es de 38 milímetros esta semana.", False),
    ("jota", "Sembraste el 7 de septiembre. El radar NISAR lo detectó.", False),
    ("jota", "Tu lote tiene 86,7 hectáreas de maíz en Casilda.", False),
    ("jota", "Llovieron 76 milímetros en los 30 días al 14 de noviembre.", False),
    ("jota", "Son 1503 dólares, o 503,5 si redondeas.", False),
    ("jota", "Marina ve el margen.", False),
    ("bruno", "El índice verde es 0,34 y está subiendo desde 0,23.", False),
    ("bruno", "Casilda está a 830 metros del lote.", False),
    ("mateo", "Necesitas 28 camiones. Cada uno lleva 30 toneladas.", False),
    ("marina", "Tu margen es de 503 dólares por hectárea.", False),
])
def test_a_reply_that_uses_an_example_value_without_saying_so_is_told_to_be_one(tmp_path, who, said, tail):
    state = agro_state(tmp_path)
    assert state.example_tail(who, said, []) == (" Es un dato de ejemplo." if tail else "")


def test_the_example_label_is_said_once_in_a_turn_and_counts_what_was_said_before(tmp_path):
    state = agro_state(tmp_path)
    assert state.example_tail("jota", "por hectárea.", ["El margen es de 503 dólares"]) == " Es un dato de ejemplo."
    assert state.example_tail("jota", "En total son 43597 dólares.",
                              ["El margen es de 503 dólares por hectárea. Es un dato de ejemplo."]) == ""
    normal = agro_state(tmp_path, active="normal")
    assert normal.example_tail("jota", "El margen es de 503 dólares.", []) == ""


@pytest.mark.parametrize("who, said, tail", [
    ("bruno", "La cosecha es el 10 de marzo. Faltan 104 días.", True),
    ("bruno", "Florece el 12 de diciembre.", True),
    ("bruno", "Faltan 16 días para la floración.", True),
    ("jota", "Cosechas el 10 de marzo.", True),
    ("bruno", "La floración está estimada para el 12 de diciembre.", False),
    ("jota", "Estimado es el 10 de marzo. Faltan 104 días.", False),
    ("bruno", "Sembraste el 7 de septiembre, con 6 días de margen.", False),
    ("jota", "Llovieron 76 milímetros en los 30 días al 14 de noviembre.", False),
    ("jota", "Florece el 12 de diciembre.", False),
    ("mateo", "La cosecha dura 4 días.", False),
])
def test_an_estimated_date_said_without_the_word_is_told_to_be_one(tmp_path, who, said, tail):
    state = agro_state(tmp_path)
    assert state.estimate_tail(who, said, []) == (" Es una fecha estimada." if tail else "")
    assert agro_state(tmp_path, active="normal").estimate_tail(who, said, []) == ""


async def test_the_block_closes_the_prompt_and_stays_byte_identical_from_turn_to_turn(device):
    d = device({"vertical": {"active": "agrotech"}, "personas": {"personality": False}})
    await d.say("¿cómo está mi lote?")
    await d.say("¿y cuántos camiones necesito?")
    first, second = (call[0]["content"] for call in d.rt.session.llm.calls)
    assert first == second
    base, block = first.split(prompts.VERTICAL_SEPARATOR)
    assert base.endswith(prompts.DRAWINGS_RULE.strip()) and block.startswith("Modo Agrotech: presentas el lote.")
    personality = device({"vertical": {"active": "agrotech"}, "personas": {"personality": True}})
    assert "Modo Agrotech, track A" in personality.session._system_prompt(personality.session.personas.get("mateo"))


MODES = {"agrotech": "Agrotech"}


@pytest.mark.parametrize("text, mode", [
    ("modo agrotech", "agrotech"), ("Modo Agrotech.", "agrotech"), ("modo agro tech", "agrotech"),
    ("modo agrotec", "agrotech"), ("modo agrotek", "agrotech"), ("pon el modo agrotech", "agrotech"),
    ("activa el modo agrotech por favor", "agrotech"), ("Jota, modo agrotech", "agrotech"),
    ("modo normal", "normal"), ("vuelve al modo normal", "normal"), ("volvé al modo normal", "normal"),
    ("sal del modo agrotech", "normal"), ("quita el modo agro tech", "normal"),
    ("Modo agro.", "agrotech"), ("Pon el modo a Rotex.", "agrotech"), ("Pon el modo a Brotech.", "agrotech"),
    ("Activa el modo Arottech, por favor.", "agrotech"), ("Activar el modo agrotech, por favor.", "agrotech"),
    ("Vuel al modo normal.", "normal"), ("Vuelve al modo, normal.", "normal"), ("sal del modo agro", "normal"),
])
def test_a_short_request_for_a_mode_is_heard(text, mode):
    assert mode_request(text, MODES, {"jota", "yota"}) == mode


@pytest.mark.parametrize("text", [
    "¿qué es el modo agrotech?", "ayer probé el modo agrotech con Ana", "modo", "agrotech",
    "pon el modo agrotech y dime cuántos camiones necesito", "no quiero el modo agrotech",
    "modo avión", "modo ganadería", "sal del modo normal", "cuéntame del modo normal",
    "Modo Arte.", "Modo abro.", "Modo arro.", "Modo Adro.", "Moves.", "Modens.", "modo agrónomo", "modo agr",
])
def test_a_sentence_that_merely_contains_the_words_does_not_switch(text):
    assert mode_request(text, MODES, {"jota"}) is None


async def test_a_spoken_switch_is_answered_at_once_without_the_model_or_a_filler(device):
    d = device({"audio": {"reaction_chance": 1.0}})
    done = await d.say("pon el modo agrotech", source="browser_stt")
    assert done["text"] == "Modo Agrotech." and d.rt.session.llm.calls == []
    assert d.rt.cfg.get("vertical.active") == "agrotech"
    assert [m["active"] for m in d.panel.messages("vertical")] == ["agrotech"]
    assert not any(m.get("reaction") for m in d.panel.messages("audio"))
    assert d.session._thread("jota") == []
    done = await d.say("vuelve al modo normal")
    assert done["text"] == "Modo normal." and d.rt.cfg.get("vertical.active") == "normal"
    assert d.rt.session.llm.calls == []


async def test_the_spoken_switch_can_be_turned_off(device):
    d = device({"vertical": {"voice_switch": False}})
    await d.say("modo agrotech")
    assert d.rt.cfg.get("vertical.active") == "normal" and len(d.rt.session.llm.calls) == 1


async def test_in_a_vertical_a_called_character_names_its_track(device):
    d = device({"vertical": {"active": "agrotech"}})
    assert (await d.say("pásame con Mateo"))["text"] == ("Hola, soy Mateo. Logística: fletes, acopio y puerto. Mis "
                                                        "cifras son de ejemplo.")
    assert (await d.say("quiero hablar con Marina"))["text"] == ("Hola, soy Marina. Finanzas: margen, precios, "
                                                                 "seguro y crédito. Mis cifras son de ejemplo.")
    assert (await d.say("pásame con Jota"))["text"] == "Hola, soy Jota. Agrotech: tu lote, el clima, la logística " \
                                                       "y las finanzas."
    assert d.rt.session.llm.calls == []
    normal = device()
    assert (await normal.say("pásame con Mateo"))["text"] == "Hola, soy Mateo. ¿En qué te ayudo?"


def test_the_lot_file_is_never_a_document_and_the_others_still_are(tmp_path):
    source = copy.deepcopy(EXAMPLE)
    own_file(tmp_path, source)
    (tmp_path / "kb" / "agrotech" / "notas del lote.md").write_text("El lote se alquila hasta 2028.", encoding="utf-8")
    (tmp_path / "kb" / "contrato.txt").write_text("Un contrato.", encoding="utf-8")
    for mode in ("normal", "agrotech"):
        cfg = default_config({"knowledge": {"dir": str(tmp_path / "kb")}, "vertical": {"active": mode}})
        kb = KnowledgeBase(cfg)
        assert kb.has_documents()
        assert sorted(kb._current_scan().files) == ["agrotech/notas del lote.md", "contrato.txt"]


async def test_a_mode_change_warms_the_new_prompt_up_while_nobody_waits(device):
    d = device()
    d.rt.warmup, d.rt.providers["llm"]["ok"] = True, True
    d.rt.cfg.patch({"vertical": {"active": "agrotech"}})
    assert await d.rt.sync_vertical() is True
    await until(lambda: d.rt.session.llm.warmups, message="warm-up")
    assert d.rt.session.llm.warmups[-1][0]["content"].endswith("dilo siempre con esas palabras.")
    assert await d.rt.sync_vertical() is False
    await d.say("modo normal")
    await until(lambda: "Modo Agrotech" not in d.rt.session.llm.warmups[-1][0]["content"], message="normal warm-up")


async def test_with_handoff_a_question_of_another_track_is_answered_by_its_character(device):
    d = device({"vertical": {"active": "agrotech", "handoff": True}}, llm=FakeLLM("Son 28 camiones."))
    done = await d.say("¿cuántos camiones necesito para la cosecha?")
    assert d.session.personas.active_id == "mateo" and done["text"] == "Son 28 camiones."
    (call,) = d.rt.session.llm.calls
    assert call[0]["content"].startswith("Eres Mateo.") and "track A" in call[0]["content"]
    assert d.panel.messages("persona")[-1]["reason"] == "handoff"


@pytest.mark.parametrize("text", [
    "¿cuántos camiones?",
    "Marina, ¿cuántos camiones necesito para la cosecha?",
    "¿cuánto cuesta el flete y cuál es mi margen?",
    "¿cuál es la capital de Italia?",
])
async def test_the_handoff_needs_a_clear_question_of_one_other_track(device, text):
    d = device({"vertical": {"active": "agrotech", "handoff": True}})
    await d.say(text)
    assert d.session.personas.active_id in ("jota", "marina")
    assert d.session.personas.active_id != "mateo"


async def test_without_the_option_or_in_normal_mode_nobody_is_handed_over(device, tmp_path):
    for overrides in ({"vertical": {"active": "agrotech"}}, {"vertical": {"handoff": True}}):
        d = device(overrides)
        await d.say("¿cuántos camiones necesito para la cosecha?")
        assert d.session.personas.active_id == "jota"
    state = agro_state(tmp_path / "x", handoff=True)
    assert state.handoff_target("¿cuánto me sale el flete al puerto?", "mateo") is None
    assert state.handoff_target("¿cuánto me sale el flete al puerto?", "jota") == "mateo"
