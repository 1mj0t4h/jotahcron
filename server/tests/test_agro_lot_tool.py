from __future__ import annotations

import importlib.util
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from jotahcron.config import ROOT
from jotahcron.verticals.agrotech import calc

_SPEC = importlib.util.spec_from_file_location("agro_lot_tool", ROOT / "tools" / "agro_lot_from_lotestigo.py")
tool = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(tool)

TEMPLATE = json.loads((ROOT / "vertical" / "agrotech" / "lote.ejemplo.json").read_text(encoding="utf-8"))


def _square(lon: float, lat: float, side_m: float) -> list[list[float]]:
    plane = tool.Plane(lon, lat)
    corners = [(0, 0), (side_m, 0), (side_m, side_m), (0, side_m)]
    return [list(plane.lonlat(x, y)) for x, y in corners]


def test_areas_and_distances_on_the_ground():
    lot = tool.lot_shape({"type": "Polygon", "coordinates": [_square(-61.19, -33.08, 1000) + [_square(-61.19, -33.08, 1000)[0]]]})
    assert lot["hectares"] == pytest.approx(100, abs=0.05)
    assert lot["contour"] == [[0.0, 1.0], [1.0, 1.0], [1.0, 0.0], [0.0, 0.0]] and lot["proportion"] == 1.0
    plane = tool.Plane(-61.19, -33.08)
    here = plane.ring(_square(-61.19, -33.08, 1000))
    there = [(x + 1500, y) for x, y in here]
    assert tool.between(here, there) == pytest.approx(500, abs=0.5)
    assert tool.between(here, [(x + 400, y + 400) for x, y in here]) == 0
    inner = tool.sample_points(here, n=20)
    assert len(inner) == 400 and all(tool.inside(p, here) for p in inner)


def test_the_rain_of_the_whole_months_against_the_other_years():
    by_day = {}
    day = date(2024, 1, 1)
    while day <= date(2026, 11, 14):
        by_day[day] = 2.0 if day.year == 2026 else 1.0
        day += timedelta(days=1)
    rows = tool.whole_months(by_day)
    assert [r[0] for r in rows] == ["may", "jun", "jul", "ago", "sep", "oct"]
    assert rows[-1] == ["oct", 62, 31] and rows[1] == ["jun", 60, 30]
    forcing = {"imerg": {"cells": {"lot_cell": [0, 0]}, "daily_product": "GPM",
                         "daily": [{"date": d.isoformat(), "mm": [[v]]} for d, v in by_day.items()]}}
    fallen = tool.rain(forcing)
    assert (fallen["al"], fallen["30"], fallen["7"], fallen["normal_30"]) == ("2026-11-14", 60, 14, 30)
    assert tool.rain({}) is None


def _folder(tmp_path: Path) -> Path:
    nasa = tmp_path / "lotestigo"
    (nasa / "data" / "demo").mkdir(parents=True)
    (nasa / "data" / "hydrology" / "lote3").mkdir(parents=True)
    ring = _square(-61.19, -33.08, 800)
    lot = {"lot": {"name": "Lote chico", "renspa": None, "locality": "Casilda", "province": "Santa Fe",
                   "geometry": {"type": "Polygon", "coordinates": [ring + [ring[0]]]}},
           "campaigns": [{"label": "2026/27", "crop": "SOY", "crop_origin": "ESTIMATED"}],
           "events": [{"type": "SOWING", "date": "2026-10-20", "date_uncertainty_days": 12, "sensor": "NISAR",
                       "origin": "VERIFIED", "campaign": "2026/27", "is_simulated": False,
                       "metrics": {"ndvi_before": 0.2, "ndvi_before_date": "2026-10-10", "ndvi_last": 0.3,
                                   "ndvi_last_date": "2026-11-05", "optical_sensor": "HLS",
                                   "hh_anomaly_change_db": -1.5, "hv_anomaly_change_db": 0.5, "threshold_db": 1.0}}]}
    (nasa / "data" / "demo" / "lote3.json").write_text(json.dumps(lot), encoding="utf-8")
    days = [date(2024, 1, 1) + timedelta(days=k) for k in range(1050)]
    forcing = {"imerg": {"cells": {"lot_cell": [0, 0]}, "daily": [{"date": d.isoformat(), "mm": [[1.0]]} for d in days]},
               "events": [{"smap": {"date": "2026-11-01", "m3_m3": 0.25, "product": "SPL3SMP_E"}}],
               "soil": {"points": [{"lat": -33.08, "lon": -61.19, "clay": 28.0, "silt": 60.0, "sand": 12.0,
                                    "texture": "silty clay loam"}]}}
    (nasa / "data" / "hydrology" / "lote3" / "forcing.json").write_text(json.dumps(forcing), encoding="utf-8")
    return nasa


def test_the_lot_file_of_a_folder_like_lotestigos(tmp_path, capsys):
    nasa = _folder(tmp_path)
    data, notes = tool.build(nasa, TEMPLATE)
    calc.validate(data)
    assert data["ejemplo"] is False and data["de_ejemplo"] == tool.EXAMPLE_PARTS
    assert data["fuente"]["nombre"] == "LoTestigo" and notes == []
    assert (data["lote"]["nombre"], data["lote"]["lugar"], data["lote"]["cultivo"]) == ("Lote chico", "Casilda, Santa Fe", "soja")
    assert data["lote"]["hectareas"] == pytest.approx(64, abs=0.1) and data["lote"]["cultivo_origen"] == "estimado"
    sowing = data["campana"]["etapas"][0]
    assert (sowing["fecha"], sowing["margen_dias"], sowing["sensor"], sowing["origen"]) == ("2026-10-20", 12, "NISAR",
                                                                                           "verificado")
    assert all(stage["estimada"] is True for stage in data["campana"]["etapas"][1:])
    assert data["monitoreo"]["serie_ndvi"] == [["2026-10-10", 0.2], ["2026-11-05", 0.3]]
    assert "focos_de_calor_10_km" not in data["monitoreo"] and data["monitoreo"]["radar"]["cambio_hh_db"] == -1.5
    assert data["clima"]["lluvia_30_dias_mm"] == 30 and data["clima"]["fuente_lluvia"] == "satélite IMERG"
    assert data["clima"]["humedad_suelo_pct"] == 25.0 and data["suelo"]["textura"] == "franco arcillo limoso"
    done = [s for s in data["trazabilidad"]["pasos"] if s["hecho"]]
    assert [s["nombre"] for s in done] == ["siembra"] and done[0]["detalle"] == "radar NISAR, verificado"
    assert "uso_del_suelo" in TEMPLATE and "altura_m" in TEMPLATE["lote"]
    assert "uso_del_suelo" not in data and "altura_m" not in data["lote"]
    assert data["territorio"] == {"bpa": {"estado": "sin declarar"}}
    assert data["fuente"]["resumen"] == (
        "Lote chico de LoTestigo. El lote, la siembra, el verdor, la lluvia, el suelo y la trazabilidad son reales "
        "(datos abiertos de la NASA); el rinde, las tareas, las zonas de vigor, el pronóstico, la logística y las "
        "finanzas son valores de ejemplo.")
    assert data["finanzas"] == TEMPLATE["finanzas"] and data["logistica"] == TEMPLATE["logistica"]
    again, _ = tool.build(nasa, json.loads(tool.dump(data)))
    assert again == data
    assert "sin chequeo" in capsys.readouterr().out


def test_what_a_folder_does_not_have_is_never_passed_off_as_that_lots(tmp_path):
    nasa = _folder(tmp_path)
    lot = json.loads((nasa / "data" / "demo" / "lote3.json").read_text(encoding="utf-8"))
    lot["events"] = []
    (nasa / "data" / "demo" / "lote3.json").write_text(json.dumps(lot), encoding="utf-8")
    (nasa / "data" / "hydrology" / "lote3" / "forcing.json").unlink()
    data, notes = tool.build(nasa, TEMPLATE)
    calc.validate(data)
    assert len(notes) == 3 and all("queda como ejemplo" in note for note in notes)
    assert data["de_ejemplo"] == [*tool.EXAMPLE_PARTS, "campana", "monitoreo", "clima"]
    sowing = data["campana"]["etapas"][0]
    assert sowing["nombre"] == "siembra" and not {"sensor", "origen", "margen_dias", "nota"} & set(sowing)
    assert "radar" not in data["monitoreo"] and "suelo" not in data
    assert not {"lluvia_al", "fuente_lluvia", "fuente_humedad", "humedad_suelo_fecha"} & set(data["clima"])
    assert all(step["hecho"] is False for step in data["trazabilidad"]["pasos"])
    assert data["fuente"]["resumen"] == (
        "Lote chico de LoTestigo. El lote y la trazabilidad son reales (datos abiertos de la NASA); el rinde, las "
        "tareas, las zonas de vigor, el pronóstico, la logística, las finanzas, la siembra, el verdor y la lluvia "
        "son valores de ejemplo.")


def test_the_file_reads_back_as_it_was_written():
    text = tool.dump(TEMPLATE)
    assert json.loads(text) == TEMPLATE
    assert max(len(line) for line in text.splitlines() if not line.lstrip().startswith(('"_ayuda"', '"resumen"'))) <= 120
    assert '"contorno": [[' in text
