import copy
import json
import os
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from jotahcron.verticals.agrotech import calc

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = json.loads((ROOT / "vertical" / "agrotech" / "lote.ejemplo.json").read_text(encoding="utf-8"))
MESSAGE = json.loads((ROOT / "server" / "tests" / "data" / "vertical_payload.example.json").read_text(encoding="utf-8"))
TODAY = date(2026, 11, 26)


def _soja_pesos(d):
    d["moneda"], d["simbolo_moneda"] = "pesos", "$"
    d["lote"].update({"nombre": "Lote La Esperanza Norte de los Hermanos Rodríguez", "hectareas": 520,
                      "lugar": "Colonia Belgrano, departamento San Martín, Santa Fe", "cultivo": "soja",
                      "rinde_esperado_t_ha": 3.4, "contorno": [[0, 0], [1, 0], [1, 1], [0, 1]], "proporcion": 1.6})
    d["finanzas"].update({"precio_us_t": 9800, "vendido_us_t": 9700,
                          "serie_precio_us_t": [["sep", 9600], ["oct", 9700], ["nov", 9800]],
                          "futuros": [{"mes": "mayo de 2027", "us_t": 9900}, {"mes": "julio de 2027", "us_t": 10000}],
                          "costos_us_ha": {"semilla": 3500, "fertilizante": 2800, "agroquímicos": 4200,
                                           "labores": 2600, "cosecha": 2900, "alquiler": 9000}})
    d["finanzas"]["seguro"].update({"cubre": "granizo, viento, helada temprana y planteo multirriesgo",
                                    "suma_asegurada_us_ha": 30000})
    d["finanzas"]["credito"]["monto_us"] = 45000000
    d["logistica"]["acopio"].update({"flete_us_t": 420})
    d["logistica"]["puerto"].update({"nombre": "el puerto de Bahía Blanca, terminal de cereales", "flete_us_t": 480})
    d["logistica"]["silobolsa_costo_us_t"] = 180


def _trigo_chico(d):
    d["lote"].update({"nombre": "El Potrerito", "hectareas": 12, "cultivo": "trigo", "rinde_esperado_t_ha": 2.5})
    d["monitoreo"]["zonas"] = [{"nombre": "alto", "hectareas": 3, "ndvi": [0.5, 0.6]},
                               {"nombre": "medio", "hectareas": 5, "ndvi": [0.4, 0.5]},
                               {"nombre": "bajo", "hectareas": 4, "ndvi": [0.25, 0.4]}]
    d["campana"]["etapas"] = [{"nombre": "siembra", "fecha": "2026-06-10"}, {"nombre": "espigazón", "fecha": "2026-10-15"},
                              {"nombre": "cosecha", "fecha": "2026-12-05", "estimada": True}]
    d["campana"]["tareas"] = [{"fecha": "2026-11-30", "tarea": "Reservar la cosechadora"}]
    d["clima"].update({"lluvia_30_dias_mm": 9, "pronostico_7_dias_mm": 2, "probabilidad_mas_de_20_mm_pct": 5,
                       "riesgo_helada": "alto"})
    d["logistica"]["acopio"]["km_de_tierra"] = 0
    d["finanzas"]["precio_us_t"] = 200
    d["finanzas"]["futuros"] = [{"mes": "enero de 2027", "us_t": 198}, {"mes": "marzo de 2027", "us_t": 199}]
    d["finanzas"]["credito"]["dias"] = 1


def _girasol_ele(d):
    d["lote"].update({"nombre": "La Herradura", "cultivo": "girasol", "proporcion": 0.4,
                      "contorno": [[0, 0], [0.45, 0], [0.45, 0.55], [1, 0.55], [1, 1], [0.25, 1], [0.25, 0.75], [0, 0.7]]})
    d["campana"]["etapas"] = [{"nombre": "barbecho", "fecha": "2026-08-15"}, {"nombre": "siembra", "fecha": "2026-10-02"},
                              {"nombre": "botón floral", "fecha": "2026-11-20"}, {"nombre": "floración", "fecha": "2026-12-20"},
                              {"nombre": "cosecha", "fecha": "2027-02-25"}, {"nombre": "venta", "fecha": "2027-04-15"}]
    d["campana"]["tareas"] = [{"fecha": "2026-11-28",
                               "tarea": "Recorrer los cuatro bajos inundables con el ingeniero agrónomo y la camioneta"}]
    for step in d["trazabilidad"]["pasos"]:
        step.update({"hecho": True, "detalle": "registrado con receta agronómica número 4521 y firma del ingeniero"})


def _decimales(d):
    d["lote"].update({"hectareas": 152.35, "rinde_esperado_t_ha": 9.25})
    d["clima"].update({"lluvia_30_dias_mm": 78.5, "pronostico_7_dias_mm": 38.5})
    d["logistica"]["acopio"].update({"km_de_tierra": 6.25, "flete_us_t": 7.25})
    d["finanzas"]["precio_us_t"] = 185.5


VARIANTS = {
    "ejemplo": (None, TODAY),
    "soja-pesos": (_soja_pesos, TODAY),
    "trigo-chico": (_trigo_chico, TODAY),
    "girasol-ele": (_girasol_ele, TODAY),
    "decimales": (_decimales, TODAY),
    "antes-de-sembrar": (None, date(2026, 8, 20)),
    "cosechado": (None, date(2027, 4, 2)),
}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_scenes_with_other_lots(tmp_path):
    for name, (change, today) in VARIANTS.items():
        source = copy.deepcopy(EXAMPLE)
        if change:
            source["ejemplo"] = False
            change(source)
        calc.validate(source)
        message = copy.deepcopy(MESSAGE)
        message["current"]["data"] = calc.build(source, today)
        message["current"]["example"] = bool(source.get("ejemplo"))
        (tmp_path / f"{name}.json").write_text(json.dumps(message, ensure_ascii=False), encoding="utf-8")
    test = ROOT / "server" / "tests" / "js" / "holo-scenes-data.test.mjs"
    run = subprocess.run(["node", "--test", str(test)], capture_output=True, text=True, encoding="utf-8", timeout=300,
                         cwd=ROOT, env={**os.environ, "JOTAHCRON_SCENE_PAYLOADS": str(tmp_path)})
    assert run.returncode == 0, run.stdout[-6000:] + run.stderr[-2000:]
