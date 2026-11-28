from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

FEATURE = Path(__file__).resolve().parents[2] / "feature" / "secinvestor"
sys.path.insert(0, str(FEATURE))

import jota
import servidor
from mercado import Market

TODAY = date(2026, 11, 28)


@pytest.fixture(scope="module")
def market() -> Market:
    return Market(TODAY)


def test_three_lots_with_candles(market: Market) -> None:
    assert [lot.id for lot in market.lots] == ["casilda", "rosario", "tandil"]
    for lot in market.lots:
        candles = lot.candles()
        assert len(candles) == 150
        assert candles[-1]["t"] == TODAY.isoformat()
        expected = 100 * (1 + lot.roi(lot.price, lot.yield_t))
        assert candles[-1]["c"] == pytest.approx(expected, abs=0.01)
        assert all(c["l"] <= min(c["o"], c["c"]) and c["h"] >= max(c["o"], c["c"]) for c in candles)


def test_bond_never_pays_below_floor(market: Market) -> None:
    for lot in market.lots:
        terms = lot.bond_terms()
        assert terms["piso"] > 100
        for s in terms["escenarios"]:
            assert s["bono"] >= terms["piso"] - 0.01
            assert s["cubre_productor"] == pytest.approx(max(0.0, terms["piso"] - s["cp"]), abs=0.02)
        worst = terms["escenarios"][-1]
        assert worst["cp"] < 100 < worst["bono"]


def test_reputation_marks_late_payers(market: Market) -> None:
    tandil = market.get("tandil").payload(full=False)["productor"]
    rosario = market.get("rosario").payload(full=False)["productor"]
    assert tandil["manchas"] == 1
    assert tandil["puntaje"] < rosario["puntaje"]


@pytest.mark.parametrize("text, page, topic, lot", [
    ("¿Qué pasa si hay sequía en Tandil?", None, "bono", "tandil"),
    ("¿Por qué bajó el token?", "tandil", "motivos", "tandil"),
    ("¿Cuál me conviene?", None, "comparar", None),
    ("Dibujame la lluvia", "casilda", "lluvia", "casilda"),
    ("¿Cómo viene el vigor del cultivo?", "rosario", "ndvi", "rosario"),
])
def test_jota_picks_chart(market: Market, text: str, page: str | None, topic: str, lot: str | None) -> None:
    plan = jota.plan(market, text, page)
    assert plan["tema"] == topic
    assert plan["lote"] == lot
    assert plan["grafica"]["series"]


def test_api_without_model() -> None:
    client = TestClient(servidor.create_app(llm=None, today=TODAY))
    lots = client.get("/api/lotes").json()
    assert lots["hoy"] == TODAY.isoformat() and len(lots["lotes"]) == 3
    detail = client.get("/api/lotes/casilda").json()
    assert detail["ticker"] == "CAS-MAIZ" and detail["motivos"] and detail["monitoreo"]["grilla"]
    assert client.get("/api/lotes/nada").status_code == 404
    reply = client.post("/api/jota", json={"texto": "¿Y si el lote pierde?", "lote": "rosario"}).json()
    assert reply["sin_modelo"] is True and reply["respuesta"] and reply["grafica"]["tipo"] == "grupos"
    assert "secinvestor" in client.get("/").text
