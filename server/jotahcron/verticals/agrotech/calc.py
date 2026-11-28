from __future__ import annotations

import copy
import math
import re
import unicodedata
from datetime import date
from typing import Any

GRID = 12
STORE_MONTHS = 3
_MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
           "noviembre", "diciembre")
N_PER_TON = {"maiz": 22, "trigo": 30, "cebada": 26, "girasol": 40, "sorgo": 25, "avena": 28}
P_PER_TON = {"maiz": 2.7, "trigo": 3.5, "cebada": 3.3, "girasol": 5.0, "sorgo": 2.8, "soja": 5.4, "avena": 3.2}
FIXES_N = ("soja", "arveja", "garbanzo", "lenteja", "vicia", "alfalfa", "trebol", "poroto", "mani")
GRASSES = ("maiz", "trigo", "cebada", "sorgo", "avena", "centeno", "pastura")
_MONTH_YEAR = re.compile(r"^\s*([a-záéíóú]+)\s+(?:de\s+)?(\d{4})\s*$", re.I)


def plain(text: Any) -> str:
    folded = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(ch for ch in folded if not unicodedata.combining(ch)).strip()


def crop_key(name: Any) -> str:
    text = plain(name)
    return next((key for key in (*N_PER_TON, *FIXES_N, "soja") if text.startswith(key)), text.split(" ")[0])


def fertilization(fert: dict, lote: dict, today: date) -> dict:
    plan = [item for item in fert.get("plan") or [] if isinstance(item, dict)]
    soil = fert.get("analisis") if isinstance(fert.get("analisis"), dict) else {}

    def nutrient(key: str, items: list[dict]) -> float:
        return sum(float(i.get("kg_ha") or 0) * float(i.get(key) or 0) / 100 for i in items)

    done = [i for i in plan if i.get("hecho")]
    ahead = [i for i in plan if not i.get("hecho") and date.fromisoformat(i["fecha"]) >= today]
    missing = [i for i in plan if not i.get("hecho") and date.fromisoformat(i["fecha"]) < today]
    crop = crop_key(lote.get("cultivo"))
    rinde = float(lote.get("rinde_esperado_t_ha") or 0)
    fixes = crop in FIXES_N
    need_n = None if fixes or crop not in N_PER_TON else rinde * N_PER_TON[crop]
    soil_n = soil.get("nitratos_kg_ha")
    plan_n = nutrient("n_pct", plan)
    gap_n = None
    if need_n is not None:
        gap_n = need_n - plan_n - (float(soil_n) if isinstance(soil_n, (int, float)) else 0)
    removed_p = rinde * P_PER_TON.get(crop, 3.0)
    plan_p = nutrient("p_pct", plan)
    phosphorus = soil.get("fosforo_ppm")
    p_level = None
    if isinstance(phosphorus, (int, float)) and not isinstance(phosphorus, bool):
        p_level = "bajo" if phosphorus < 15 else "medio" if phosphorus < 20 else "bueno"
    return {
        "cultivo_fija_nitrogeno": fixes,
        "nitrogeno_necesario_kg_ha": r(need_n) if need_n is not None else None,
        "nitrogeno_del_suelo_kg_ha": soil_n,
        "nitrogeno_del_plan_kg_ha": r(plan_n),
        "nitrogeno_aplicado_kg_ha": r(nutrient("n_pct", done)),
        "nitrogeno_faltante_kg_ha": r(max(0.0, gap_n)) if gap_n is not None else None,
        "urea_extra_kg_ha": r(max(0.0, gap_n) / 0.46) if gap_n is not None and gap_n > 0 else 0,
        "fosforo_del_plan_kg_ha": r(plan_p, 1),
        "fosforo_que_se_lleva_kg_ha": r(removed_p, 1),
        "reposicion_fosforo_pct": r(100 * plan_p / removed_p) if removed_p else None,
        "nivel_fosforo": p_level,
        "azufre_del_plan_kg_ha": r(nutrient("s_pct", plan), 1),
        "hechas": len(done), "pendientes": len(ahead), "sin_registro": len(missing),
        "proxima": min(ahead, key=lambda i: i["fecha"]) if ahead else None,
    }


def rotation(campaigns: list) -> dict | None:
    crops = [c for c in campaigns if isinstance(c, dict) and c.get("cultivo")]
    if len(crops) < 2:
        return None
    keys = [crop_key(c["cultivo"]) for c in crops]
    grasses = sum(1 for c in crops if any(plain(c["cultivo"]).count(g) for g in GRASSES))
    repeated = len(keys) > 1 and keys[-1] == keys[-2]
    return {"campanas": len(crops), "gramineas": grasses, "repite": repeated,
            "pct_gramineas": r(100 * grasses / len(crops))}


def r(value: float, digits: int = 0) -> float | int:
    out = round(float(value) + 1e-9, digits)
    return int(out) if digits == 0 else out


def month_index(text: str) -> int | None:
    match = _MONTH_YEAR.match(str(text or ""))
    if not match:
        return None
    name = match.group(1).lower().replace("setiembre", "septiembre")
    return int(match.group(2)) * 12 + _MONTHS.index(name) if name in _MONTHS else None


def _inside(x: float, y: float, polygon: list[list[float]]) -> bool:
    hit = False
    for i, (x1, y1) in enumerate(polygon):
        x2, y2 = polygon[(i + 1) % len(polygon)]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


_SIDES = (("noroeste", (-1, -1)), ("noreste", (1, -1)), ("nordeste", (1, -1)), ("suroeste", (-1, 1)),
          ("sudoeste", (-1, 1)), ("sureste", (1, 1)), ("sudeste", (1, 1)), ("norte", (0, -1)), ("sur", (0, 1)),
          ("oeste", (-1, 0)))
_EAST = re.compile(r"\b(?:al|del|el|hacia|lado|esquina|borde|sector|costado|punta|parte|franja|zona|mitad|rincon|"
                   r"extremo) este\b")


def low_corner(polygon: list[list[float]], where: Any = None) -> list[float]:
    text = "".join(ch for ch in unicodedata.normalize("NFD", str(where or "").lower())
                   if not unicodedata.combining(ch))
    east = south = 0
    for word, (x, y) in _SIDES:
        if re.search(rf"\b{word}\b", text):
            east, south = east + x, south + y
    if _EAST.search(text):
        east += 1
    east, south = max(-1, min(1, east)), max(-1, min(1, south))
    if not east and not south:
        south = -1
    return max(polygon, key=lambda p: p[0] * east + p[1] * south)


def vigour_grid(lote: dict, zonas: list[dict], where: Any = None) -> dict:
    polygon = lote["contorno"]
    north = low_corner(polygon, where)
    cells = [(row, col) for row in range(GRID) for col in range(GRID)
             if _inside((col + 0.5) / GRID, (row + 0.5) / GRID, polygon)]
    cells.sort(key=lambda rc: math.hypot((rc[1] + 0.5) / GRID - north[0], (rc[0] + 0.5) / GRID - north[1]))
    total = sum(z["hectareas"] for z in zonas) or 1
    by_name = {z["nombre"]: z for z in zonas}
    order = [by_name[n] for n in ("bajo", "medio", "alto") if n in by_name]
    grid: list[list[float | None]] = [[None] * GRID for _ in range(GRID)]
    start = 0
    for k, zone in enumerate(order):
        left = len(cells) - start
        count = left if k == len(order) - 1 else min(left, round(len(cells) * zone["hectareas"] / total))
        low, high = zone["ndvi"]
        for i, (row, col) in enumerate(cells[start:start + count]):
            grid[row][col] = r(low + (high - low) * (i + 0.5) / max(1, count), 2)
        start += count
    return {"filas": GRID, "columnas": GRID, "ndvi": grid}


def build(source: dict, today: date) -> dict:
    data = copy.deepcopy(source)
    data.pop("_ayuda", None)
    lote, clima, log, fin = data["lote"], data["clima"], data["logistica"], data["finanzas"]
    ha, rinde = lote["hectareas"], lote["rinde_esperado_t_ha"]
    tons = ha * rinde
    lote["calculos"] = {"toneladas": r(tons)}

    stages = data["campana"]["etapas"]
    days = {s["nombre"]: date.fromisoformat(s["fecha"]) for s in stages}
    sowing, harvest = days["siembra"], days["cosecha"]
    reached = [s for s in stages if date.fromisoformat(s["fecha"]) <= today]
    ahead = [s for s in stages if date.fromisoformat(s["fecha"]) > today]
    data["campana"]["calculos"] = {
        "hoy": today.isoformat(),
        "dias_desde_siembra": (today - sowing).days,
        "etapa_actual": reached[-1]["nombre"] if reached else None,
        "proxima_etapa": ahead[0]["nombre"] if ahead else None,
        "dias_a_proxima_etapa": (date.fromisoformat(ahead[0]["fecha"]) - today).days if ahead else None,
        "dias_a_cosecha": max(0, (harvest - today).days),
        "avance_pct": r(100 * min(1.0, max(0.0, (today - sowing).days / max(1, (harvest - sowing).days)))),
        "proxima_tarea": next((t for t in data["campana"].get("tareas", [])
                               if date.fromisoformat(t["fecha"]) >= today), None),
    }

    mon = data["monitoreo"]
    zone_ha = sum(z["hectareas"] for z in mon["zonas"]) or 1
    for zone in mon["zonas"]:
        zone["pct"] = r(100 * zone["hectareas"] / zone_ha)
    series = mon.get("serie_ndvi", [])
    low = next((z for z in mon["zonas"] if z["nombre"] == "bajo"), None)
    mon.setdefault("grilla", vigour_grid(lote, mon["zonas"], mon.get("zona_baja")))
    mon["calculos"] = {
        "ndvi_actual": series[-1][1] if series else None,
        "cambio_ndvi": r(series[-1][1] - series[-2][1], 2) if len(series) > 1 else None,
        "dias_entre_imagenes": ((date.fromisoformat(series[-1][0]) - date.fromisoformat(series[-2][0])).days
                                if len(series) > 1 else None),
        "hectareas_a_revisar": low["hectareas"] if low else 0,
        "pct_a_revisar": low["pct"] if low else 0,
    }

    anomaly = 100 * (clima["lluvia_30_dias_mm"] - clima["lluvia_normal_30_dias_mm"]) / clima["lluvia_normal_30_dias_mm"]
    heavy = clima["probabilidad_mas_de_20_mm_pct"]
    road_cut = (clima["pronostico_7_dias_mm"] >= log["camino_cortado_desde_mm"]
                and heavy >= 50 and log["acopio"]["km_de_tierra"] > 0)
    clima["calculos"] = {
        "anomalia_lluvia_pct": r(anomaly),
        "riesgo_falta_de_agua": "alto" if anomaly <= -40 else "medio" if anomaly <= -20 else "bajo",
        "riesgo_lluvia_fuerte": "alto" if heavy >= 60 else "medio" if heavy >= 30 else "bajo",
        "camino_en_riesgo": road_cut,
    }

    trucks = math.ceil(tons / log["camion_t"])
    harvest_days = max(1, math.ceil(ha / log["cosechadora_ha_dia"]))
    price = fin["precio_us_t"]
    log["calculos"] = {
        "toneladas": r(tons),
        "camiones": trucks,
        "dias_de_cosecha": harvest_days,
        "toneladas_por_dia": r(tons / harvest_days),
        "camiones_por_dia": math.ceil(tons / harvest_days / log["camion_t"]),
        "flete_acopio_total_us": r(tons * log["acopio"]["flete_us_t"]),
        "flete_puerto_total_us": r(tons * log["puerto"]["flete_us_t"]),
        "flete_puerto_pct_del_precio": r(100 * log["puerto"]["flete_us_t"] / price, 1),
        "flete_acopio_pct_del_precio": r(100 * log["acopio"]["flete_us_t"] / price, 1),
        "silobolsas": math.ceil(tons / log["silobolsa_t"]),
        "guardar_en_bolsa_total_us": r(tons * log["silobolsa_costo_us_t"]),
        "camino_en_riesgo": road_cut,
    }

    costs = dict(fin["costos_us_ha"])
    insurance = fin["seguro"]["suma_asegurada_us_ha"] * fin["seguro"]["prima_pct"] / 100
    fixed = sum(costs.values()) + insurance
    per_ton = log["puerto"]["flete_us_t"] + price * fin["comercializacion_pct"] / 100

    def margin(p: float, y: float) -> float:
        return p * y - y * (log["puerto"]["flete_us_t"] + p * fin["comercializacion_pct"] / 100) - fixed

    base = margin(price, rinde)
    costs_out = {**{k: r(v) for k, v in costs.items()}, "seguro": r(insurance),
                 "flete": r(rinde * log["puerto"]["flete_us_t"]),
                 "comercialización": r(rinde * price * fin["comercializacion_pct"] / 100)}
    credit = fin["credito"]
    interest = credit["monto_us"] * credit["tasa_anual_pct"] / 100 * credit["dias"] / 365
    joint = fin["compra_conjunta"]
    saved = sum(costs.get(k, 0) for k in joint["rubros"]) * joint["descuento_pct"] / 100
    futures = fin.get("futuros", [])
    keep = None
    if len(futures) > 1:
        first, later = month_index(futures[0]["mes"]), month_index(futures[1]["mes"])
        months = later - first if first is not None and later is not None and later > first else STORE_MONTHS
        cost = log["silobolsa_costo_us_t"] + fin["costo_financiero_us_t_mes"] * months
        keep = {"vender_en": futures[0]["mes"], "precio_us_t": futures[0]["us_t"], "guardar_hasta": futures[1]["mes"],
                "precio_despues_us_t": futures[1]["us_t"], "costo_de_guardar_us_t": r(cost, 1),
                "diferencia_us_t": r(futures[1]["us_t"] - futures[0]["us_t"] - cost, 1)}
        keep["conviene_guardar"] = keep["diferencia_us_t"] > 0
    sold = tons * fin["vendido_pct"] / 100
    fin["calculos"] = {
        "ingreso_us_ha": r(price * rinde),
        "costos_us_ha": costs_out,
        "costo_total_us_ha": r(sum(costs_out.values())),
        "margen_us_ha": r(base),
        "margen_total_us": r(base * ha),
        "rinde_de_indiferencia_t_ha": r(fixed / (price - per_ton), 1),
        "escenarios": [
            {"nombre": "si el precio baja 10 por ciento", "margen_us_ha": r(margin(price * 0.9, rinde))},
            {"nombre": "si el precio sube 10 por ciento", "margen_us_ha": r(margin(price * 1.1, rinde))},
            {"nombre": "si el rinde baja 20 por ciento", "margen_us_ha": r(margin(price, rinde * 0.8))},
            {"nombre": "si el rinde sube 20 por ciento", "margen_us_ha": r(margin(price, rinde * 1.2))},
        ],
        "vender_o_guardar": keep,
        "vendido_t": r(sold),
        "por_vender_t": r(tons - sold),
        "seguro": {"prima_us_ha": r(insurance), "prima_total_us": r(insurance * ha),
                   "suma_total_us": r(fin["seguro"]["suma_asegurada_us_ha"] * ha)},
        "credito": {"intereses_us": r(interest), "devolucion_us": r(credit["monto_us"] + interest),
                    "pct_del_ingreso": r(100 * (credit["monto_us"] + interest) / (price * tons), 1)},
        "compra_conjunta": {"ahorro_us_ha": r(saved, 1), "ahorro_total_us": r(saved * ha)},
    }

    if isinstance(data.get("fertilizacion"), dict):
        data["fertilizacion"]["calculos"] = fertilization(data["fertilizacion"], lote, today)
    use = data.get("uso_del_suelo")
    if isinstance(use, dict):
        use["rotacion"] = rotation(use.get("campanas") or [])

    steps = data["trazabilidad"]["pasos"]
    done = [s for s in steps if s.get("hecho")]
    data["trazabilidad"]["calculos"] = {
        "hechos": len(done), "total": len(steps), "pct": r(100 * len(done) / len(steps)),
        "proximo": next((s["nombre"] for s in steps if not s.get("hecho")), None),
    }
    return data


class Invalid(Exception):
    pass


def _at(path: str) -> str:
    return f"«{path}»"


def _where(path: str, key: str) -> str:
    return _at(f"{path}.{key}" if path else key)


def _num(block: dict, key: str, path: str, low: float, high: float, *, integer: bool = False) -> float:
    value = block.get(key) if isinstance(block, dict) else None
    where = _where(path, key)
    if value is None:
        raise Invalid(f"falta {where}")
    if isinstance(value, str) and _NUMBER_TEXT.match(value):
        raise Invalid(f"{where} tiene que ser un número sin comillas y con punto decimal, como "
                      f"{value.strip().replace(',', '.')}")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise Invalid(f"{where} tiene que ser un número")
    if integer and value != int(value):
        raise Invalid(f"{where} tiene que ser un número entero")
    if not low <= value <= high:
        raise Invalid(f"{where} tiene que estar entre {_plain(low)} y {_plain(high)}")
    return value


_NUMBER_TEXT = re.compile(r"^\s*-?\d+(?:[.,]\d+)?\s*$")
MONEY_SCALE = 10000


def dollars(currency: Any) -> bool:
    folded = str(currency or "").lower().replace("ó", "o")
    return any(word in folded for word in ("dolar", "usd", "us$", "u$s"))


def _plain(value: float) -> str:
    return str(int(value)) if value == int(value) else str(value).replace(".", ",")


def _text(block: dict, key: str, path: str, *, choices: tuple[str, ...] = ()) -> str:
    value = block.get(key) if isinstance(block, dict) else None
    where = _where(path, key)
    if value is None:
        raise Invalid(f"falta {where}")
    if not isinstance(value, str) or not value.strip():
        raise Invalid(f"{where} tiene que ser un texto")
    if len(value) > 200:
        raise Invalid(f"{where} es demasiado largo")
    if choices and value not in choices:
        raise Invalid(f"{where} tiene que ser " + " o ".join(f"«{c}»" for c in choices))
    return value


def _block(source: dict, key: str, path: str = "") -> dict:
    value = source.get(key) if isinstance(source, dict) else None
    where = _where(path, key)
    if value is None:
        raise Invalid(f"falta el bloque {where}")
    if not isinstance(value, dict):
        raise Invalid(f"{where} tiene que ser un bloque entre llaves")
    return value


def _list(block: dict, key: str, path: str, *, least: int = 0, most: int = 500) -> list:
    value = block.get(key) if isinstance(block, dict) else None
    where = _where(path, key)
    if value is None:
        raise Invalid(f"falta {where}")
    if not isinstance(value, list):
        raise Invalid(f"{where} tiene que ser una lista entre corchetes")
    if not least <= len(value) <= most:
        raise Invalid(f"{where} tiene que tener entre {least} y {most} elementos")
    return value


def _date(value: Any, where: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        raise Invalid(f"{where} tiene que ser una fecha como 2026-09-07") from None


def _series(items: list, path: str, *, dated: bool, columns: int, low: float, high: float) -> None:
    for i, item in enumerate(items):
        where = _at(f"{path}[{i + 1}]")
        if not isinstance(item, list) or len(item) != columns:
            raise Invalid(f"{where} tiene que ser una lista de {columns} valores")
        if dated:
            _date(item[0], where)
        elif not isinstance(item[0], str) or not item[0].strip():
            raise Invalid(f"{where} tiene que empezar con un texto")
        for value in item[1:]:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                raise Invalid(f"{where} tiene un valor fuera de rango ({_plain(low)} a {_plain(high)})")


def validate(source: Any) -> None:
    if not isinstance(source, dict):
        raise Invalid("el archivo tiene que ser un bloque entre llaves")
    if not isinstance(source.get("ejemplo", False), bool):
        raise Invalid("«ejemplo» tiene que ser true o false")
    parts = source.get("de_ejemplo", [])
    if not isinstance(parts, list) or any(not isinstance(p, str) for p in parts):
        raise Invalid("«de_ejemplo» tiene que ser una lista de textos, como [\"finanzas\", \"logistica\"]")
    for key in ("fuente", "suelo", "uso_del_suelo", "territorio"):
        if key in source and not isinstance(source[key], dict):
            raise Invalid(f"«{key}» tiene que ser un bloque entre llaves")
    currency = _text(source, "moneda", "")
    money = 1 if dollars(currency) else MONEY_SCALE
    symbol = source.get("simbolo_moneda")
    if symbol is not None and not isinstance(symbol, str):
        raise Invalid("«simbolo_moneda» tiene que ser un texto, como \"$\"")
    if isinstance(symbol, str) and money != 1 and "us" in symbol.lower():
        raise Invalid(f"«simbolo_moneda» dice «{symbol}» pero «moneda» dice «{currency}»: pon el símbolo de tu "
                      "moneda, como \"$\"")
    lote = _block(source, "lote")
    for key in ("nombre", "lugar", "cultivo"):
        _text(lote, key, "lote")
    if "apodos" in lote:
        names = _list(lote, "apodos", "lote", least=1, most=12)
        if any(not isinstance(n, str) or not n.strip() for n in names):
            raise Invalid("«lote.apodos» tiene que ser una lista de nombres, como [\"rosario\", \"zavalla\"]")
    _num(lote, "latitud", "lote", -90, 90)
    _num(lote, "longitud", "lote", -180, 180)
    ha = _num(lote, "hectareas", "lote", 0.5, 100000)
    _num(lote, "rinde_esperado_t_ha", "lote", 0.1, 30)
    _num(lote, "proporcion", "lote", 0.1, 10)
    contour = _list(lote, "contorno", "lote", least=3, most=64)
    for i, point in enumerate(contour):
        if (not isinstance(point, list) or len(point) != 2
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1 for v in point)):
            raise Invalid(f"{_at(f'lote.contorno[{i + 1}]')} tiene que ser un punto [x, y] con valores de 0 a 1")

    campana = _block(source, "campana")
    stages = _list(campana, "etapas", "campana", least=2, most=20)
    names = set()
    for i, stage in enumerate(stages):
        where = f"campana.etapas[{i + 1}]"
        if not isinstance(stage, dict):
            raise Invalid(f"{_at(where)} tiene que ser un bloque")
        _text(stage, "nombre", where)
        _date(stage.get("fecha"), _at(f"{where}.fecha"))
        names.add(stage["nombre"])
    for needed in ("siembra", "cosecha"):
        if needed not in names:
            raise Invalid(f"falta la etapa «{needed}» en «campana.etapas»")
    dates = {s["nombre"]: date.fromisoformat(s["fecha"]) for s in stages}
    if dates["cosecha"] <= dates["siembra"]:
        raise Invalid("la fecha de la «cosecha» tiene que ser posterior a la de la «siembra»")
    for i, task in enumerate(_list(campana, "tareas", "campana", most=50)):
        where = f"campana.tareas[{i + 1}]"
        if not isinstance(task, dict):
            raise Invalid(f"{_at(where)} tiene que ser un bloque")
        _date(task.get("fecha"), _at(f"{where}.fecha"))
        _text(task, "tarea", where)

    mon = _block(source, "monitoreo")
    _text(mon, "fuente", "monitoreo")
    _text(mon, "zona_baja", "monitoreo")
    _date(mon.get("fecha"), _at("monitoreo.fecha"))
    zones = _list(mon, "zonas", "monitoreo", least=1, most=3)
    seen = set()
    for i, zone in enumerate(zones):
        where = f"monitoreo.zonas[{i + 1}]"
        name = _text(zone, "nombre", where, choices=("alto", "medio", "bajo"))
        if name in seen:
            raise Invalid(f"la zona «{name}» está dos veces en «monitoreo.zonas»")
        seen.add(name)
        _num(zone, "hectareas", where, 0, ha)
        ndvi = _list(zone, "ndvi", where, least=2, most=2)
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not -1 <= v <= 1 for v in ndvi) \
                or ndvi[0] > ndvi[1]:
            raise Invalid(f"{_at(where + '.ndvi')} tiene que ser [mínimo, máximo] entre -1 y 1")
    if sum(z["hectareas"] for z in zones) <= 0:
        raise Invalid("las zonas de «monitoreo.zonas» suman 0 hectáreas")
    _series(_list(mon, "serie_ndvi", "monitoreo", most=100), "monitoreo.serie_ndvi", dated=True, columns=2,
            low=-1, high=1)
    if "focos_de_calor_10_km" in mon:
        _num(mon, "focos_de_calor_10_km", "monitoreo", 0, 10000, integer=True)
    if "grilla" in mon:
        grid = _block(mon, "grilla", "monitoreo")
        rows = _num(grid, "filas", "monitoreo.grilla", 1, 64, integer=True)
        cols = _num(grid, "columnas", "monitoreo.grilla", 1, 64, integer=True)
        cells = _list(grid, "ndvi", "monitoreo.grilla", least=int(rows), most=int(rows))
        for row in cells:
            if (not isinstance(row, list) or len(row) != cols or any(
                    v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not -1 <= v <= 1)
                    for v in row)):
                raise Invalid("«monitoreo.grilla.ndvi» tiene que tener filas de valores entre -1 y 1 (o null)")

    clima = _block(source, "clima")
    _num(clima, "lluvia_30_dias_mm", "clima", 0, 2000)
    _num(clima, "lluvia_normal_30_dias_mm", "clima", 1, 2000)
    _num(clima, "lluvia_7_dias_mm", "clima", 0, 1500)
    _num(clima, "pronostico_7_dias_mm", "clima", 0, 1500)
    _num(clima, "probabilidad_mas_de_20_mm_pct", "clima", 0, 100)
    _num(clima, "humedad_suelo_pct", "clima", 0, 100)
    _num(clima, "temperatura_maxima_c", "clima", -30, 55)
    _text(clima, "riesgo_helada", "clima", choices=("bajo", "medio", "alto"))
    _series(_list(clima, "lluvia_mensual_mm", "clima", most=24), "clima.lluvia_mensual_mm", dated=False, columns=3,
            low=0, high=2000)

    log = _block(source, "logistica")
    acopio, puerto = _block(log, "acopio", "logistica"), _block(log, "puerto", "logistica")
    _text(acopio, "nombre", "logistica.acopio")
    km = _num(acopio, "km", "logistica.acopio", 0, 1500)
    _num(acopio, "km_de_tierra", "logistica.acopio", 0, km)
    _num(acopio, "flete_us_t", "logistica.acopio", 0, 500 * money)
    _text(puerto, "nombre", "logistica.puerto")
    _num(puerto, "km", "logistica.puerto", 0, 3000)
    port_freight = _num(puerto, "flete_us_t", "logistica.puerto", 0, 500 * money)
    _num(log, "camion_t", "logistica", 1, 80)
    _num(log, "silobolsa_t", "logistica", 10, 1000)
    _num(log, "silobolsa_costo_us_t", "logistica", 0, 200 * money)
    _num(log, "cosechadora_ha_dia", "logistica", 1, 1000)
    _num(log, "camino_cortado_desde_mm", "logistica", 0, 500)
    _num(log, "camino_cortado_dias", "logistica", 0, 60)

    fin = _block(source, "finanzas")
    price = _num(fin, "precio_us_t", "finanzas", 1, 10000 * money)
    _series(_list(fin, "serie_precio_us_t", "finanzas", most=60), "finanzas.serie_precio_us_t", dated=False,
            columns=2, low=0, high=10000 * money)
    for i, item in enumerate(_list(fin, "futuros", "finanzas", most=12)):
        where = f"finanzas.futuros[{i + 1}]"
        _text(item, "mes", where)
        if month_index(item["mes"]) is None:
            raise Invalid(f"{_at(where + '.mes')} tiene que ser un mes y un año, como «abril de 2027»")
        _num(item, "us_t", where, 0, 10000 * money)
    _num(fin, "vendido_pct", "finanzas", 0, 100)
    _num(fin, "vendido_us_t", "finanzas", 0, 10000 * money)
    costs = _block(fin, "costos_us_ha", "finanzas")
    if not costs:
        raise Invalid("«finanzas.costos_us_ha» no tiene ningún costo")
    for key in costs:
        _num(costs, key, "finanzas.costos_us_ha", 0, 20000 * money)
    commission = _num(fin, "comercializacion_pct", "finanzas", 0, 50)
    _num(fin, "costo_financiero_us_t_mes", "finanzas", 0, 500 * money)
    seguro = _block(fin, "seguro", "finanzas")
    _text(seguro, "cubre", "finanzas.seguro")
    _num(seguro, "suma_asegurada_us_ha", "finanzas.seguro", 0, 100000 * money)
    _num(seguro, "prima_pct", "finanzas.seguro", 0, 50)
    credito = _block(fin, "credito", "finanzas")
    _num(credito, "monto_us", "finanzas.credito", 0, 100_000_000 * money)
    _num(credito, "tasa_anual_pct", "finanzas.credito", 0, 300)
    _num(credito, "dias", "finanzas.credito", 1, 3650)
    joint = _block(fin, "compra_conjunta", "finanzas")
    _num(joint, "descuento_pct", "finanzas.compra_conjunta", 0, 100)
    for item in _list(joint, "rubros", "finanzas.compra_conjunta", most=20):
        if item not in costs:
            raise Invalid(f"el rubro «{item}» de «finanzas.compra_conjunta.rubros» no está en «finanzas.costos_us_ha»")
    if price - port_freight - price * commission / 100 <= 0:
        raise Invalid("el precio no alcanza a pagar el flete al puerto y la comercialización")

    if "fertilizacion" in source:
        fert = _block(source, "fertilizacion")
        if "analisis" in fert:
            soil = _block(fert, "analisis", "fertilizacion")
            _date(soil.get("fecha"), _at("fertilizacion.analisis.fecha"))
            for key, high in (("fosforo_ppm", 300), ("materia_organica_pct", 30), ("nitratos_kg_ha", 1000),
                              ("azufre_ppm", 300)):
                if key in soil:
                    _num(soil, key, "fertilizacion.analisis", 0, high)
        for i, item in enumerate(_list(fert, "plan", "fertilizacion", most=30)):
            where = f"fertilizacion.plan[{i + 1}]"
            if not isinstance(item, dict):
                raise Invalid(f"{_at(where)} tiene que ser un bloque")
            _text(item, "producto", where)
            _text(item, "momento", where)
            _date(item.get("fecha"), _at(f"{where}.fecha"))
            _num(item, "kg_ha", where, 0, 5000)
            for key in ("n_pct", "p_pct", "s_pct"):
                if key in item:
                    _num(item, key, where, 0, 100)
            if not isinstance(item.get("hecho"), bool):
                raise Invalid(f"{_at(where + '.hecho')} tiene que ser true o false")

    traza = _block(source, "trazabilidad")
    for i, step in enumerate(_list(traza, "pasos", "trazabilidad", least=1, most=30)):
        where = f"trazabilidad.pasos[{i + 1}]"
        if not isinstance(step, dict):
            raise Invalid(f"{_at(where)} tiene que ser un bloque")
        _text(step, "nombre", where)
        if not isinstance(step.get("hecho"), bool):
            raise Invalid(f"{_at(where + '.hecho')} tiene que ser true o false")
