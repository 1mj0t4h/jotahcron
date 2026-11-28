from __future__ import annotations

import argparse
import json
import math
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "vertical" / "agrotech" / "lote.ejemplo.json"
WGS84_A, WGS84_E2 = 6378137.0, 0.00669437999014
MONTHS = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
CROPS = {"CORN": "maíz", "SOY": "soja", "WHEAT": "trigo"}
ORIGINS = {"VERIFIED": "verificado", "DECLARED": "declarado", "ESTIMATED": "estimado"}
EVENTS = {"SOWING": "siembra", "HARVEST": "cosecha", "TILLAGE": "remoción de suelo", "COVER_CROP": "cobertura",
          "FLOODING": "anegamiento", "BURN": "quema", "LAND_USE_CHANGE": "cambio de uso"}
TEXTURES = {"clay": "arcilloso", "silty clay": "arcillo limoso", "sandy clay": "arcillo arenoso",
            "clay loam": "franco arcilloso", "silty clay loam": "franco arcillo limoso",
            "sandy clay loam": "franco arcillo arenoso", "loam": "franco", "silt loam": "franco limoso",
            "silt": "limoso", "sandy loam": "franco arenoso", "loamy sand": "arenoso franco", "sand": "arenoso"}
IGBP_CROP = {12: "cultivo", 14: "cultivo con vegetación natural"}
EXAMPLE_PARTS = ["lote.rinde_esperado_t_ha", "campana.tareas", "monitoreo.zonas", "clima.pronostico", "logistica",
                 "finanzas", "fertilizacion"]


class Plane:

    def __init__(self, lon0: float, lat0: float):
        self.lon0, self.lat0 = lon0, lat0
        sin2 = math.sin(math.radians(lat0)) ** 2
        self.east = WGS84_A / math.sqrt(1 - WGS84_E2 * sin2) * math.cos(math.radians(lat0))
        self.north = WGS84_A * (1 - WGS84_E2) / (1 - WGS84_E2 * sin2) ** 1.5

    def xy(self, lon: float, lat: float) -> tuple[float, float]:
        return (math.radians(lon - self.lon0) * self.east, math.radians(lat - self.lat0) * self.north)

    def lonlat(self, x: float, y: float) -> tuple[float, float]:
        return (self.lon0 + math.degrees(x / self.east), self.lat0 + math.degrees(y / self.north))

    def ring(self, points) -> list[tuple[float, float]]:
        return [self.xy(p[0], p[1]) for p in points]


def open_ring(points) -> list:
    return list(points[:-1]) if len(points) > 1 and list(points[0]) == list(points[-1]) else list(points)


def area_m2(ring) -> float:
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))) / 2


def centroid(ring) -> tuple[float, float]:
    twice = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))
    cx = sum((a[0] + b[0]) * (a[0] * b[1] - b[0] * a[1]) for a, b in zip(ring, ring[1:] + ring[:1])) / (3 * twice)
    cy = sum((a[1] + b[1]) * (a[0] * b[1] - b[0] * a[1]) for a, b in zip(ring, ring[1:] + ring[:1])) / (3 * twice)
    return cx, cy


def inside(p, ring) -> bool:
    hit = False
    for a, b in zip(ring, ring[1:] + ring[:1]):
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]:
            hit = not hit
    return hit


def to_segment(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def to_ring(p, ring) -> float:
    if inside(p, ring):
        return 0.0
    return min(to_segment(p, a, b) for a, b in zip(ring, ring[1:] + ring[:1]))


def between(ring_a, ring_b) -> float:
    return min(min(to_ring(p, ring_b) for p in ring_a), min(to_ring(p, ring_a) for p in ring_b))


def outer_rings(geometry) -> list:
    if geometry["type"] == "Polygon":
        return [open_ring(geometry["coordinates"][0])]
    if geometry["type"] == "MultiPolygon":
        return [open_ring(poly[0]) for poly in geometry["coordinates"]]
    return []


def sample_points(ring, n: int = 60) -> list[tuple[float, float]]:
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    out = []
    for i in range(n):
        for j in range(n):
            p = (min(xs) + (i + 0.5) * (max(xs) - min(xs)) / n, min(ys) + (j + 0.5) * (max(ys) - min(ys)) / n)
            if inside(p, ring):
                out.append(p)
    return out


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def lot_shape(geometry) -> dict:
    points = open_ring(geometry["coordinates"][0])
    lons, lats = [p[0] for p in points], [p[1] for p in points]
    plane = Plane(sum(lons) / len(lons), sum(lats) / len(lats))
    ring = plane.ring(points)
    lon, lat = plane.lonlat(*centroid(ring))
    width = plane.xy(max(lons), plane.lat0)[0] - plane.xy(min(lons), plane.lat0)[0]
    height = plane.xy(plane.lon0, max(lats))[1] - plane.xy(plane.lon0, min(lats))[1]
    contour = [[round((p[0] - min(lons)) / (max(lons) - min(lons)), 3),
                round((max(lats) - p[1]) / (max(lats) - min(lats)), 3)] for p in points]
    return {"points": points, "plane": Plane(lon, lat), "lon": lon, "lat": lat, "hectares": area_m2(ring) / 1e4,
            "contour": contour, "proportion": round(width / height, 2)}


def rain(forcing: dict) -> dict | None:
    imerg = forcing.get("imerg") or {}
    daily, cell = imerg.get("daily") or [], (imerg.get("cells") or {}).get("lot_cell")
    if not daily or not cell:
        return None
    by_day = {date.fromisoformat(d["date"]): float(d["mm"][cell[0]][cell[1]]) for d in daily}
    last = max(by_day)
    first_year = min(by_day).year

    def window(end: date, days: int) -> float | None:
        span = [end - timedelta(days=k) for k in range(days)]
        return sum(by_day[d] for d in span) if all(d in by_day for d in span) else None

    def same_days(year: int) -> date:
        try:
            return last.replace(year=year)
        except ValueError:
            return last.replace(year=year, day=28)

    past = [v for v in (window(same_days(y), 30) for y in range(first_year, last.year)) if v is not None]
    return {"al": last.isoformat(), "30": round(window(last, 30)), "7": round(window(last, 7)),
            "normal_30": round(sum(past) / len(past)) if past else None, "years": len(past),
            "since": first_year, "months": whole_months(by_day), "product": imerg.get("daily_product")}


def whole_months(by_day: dict[date, float], count: int = 6) -> list[list]:
    first, last = min(by_day), max(by_day)
    totals: dict[tuple[int, int], float] = {}
    for day, mm in by_day.items():
        totals[(day.year, day.month)] = totals.get((day.year, day.month), 0.0) + mm
    whole = {key for key in totals if date(*key, 1) >= first and key < (last.year, last.month)}
    rows = []
    year, month = last.year, last.month
    for _ in range(count):
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
        others = [totals[key] for key in whole if key[1] == month and key[0] != year]
        if (year, month) in whole and others:
            rows.append([MONTHS[month - 1], round(totals[(year, month)]), round(sum(others) / len(others))])
    return rows[::-1]


def soil_moisture(forcing: dict) -> dict | None:
    readings = [e["smap"] for e in forcing.get("events") or [] if isinstance(e.get("smap"), dict)
                and e["smap"].get("m3_m3") is not None]
    if not readings:
        return None
    last = max(readings, key=lambda s: s["date"])
    return {"pct": round(100 * float(last["m3_m3"]), 1), "date": last["date"], "product": last.get("product")}


def soil(forcing: dict, lot: dict) -> dict | None:
    points = (forcing.get("soil") or {}).get("points") or []
    if not points:
        return None
    plane: Plane = lot["plane"]
    nearest = min(points, key=lambda p: math.hypot(*plane.xy(p["lon"], p["lat"])))
    km = math.hypot(*plane.xy(nearest["lon"], nearest["lat"])) / 1000
    return {"textura": TEXTURES.get(str(nearest.get("texture")).lower(), nearest.get("texture")),
            "arcilla_pct": nearest.get("clay"), "limo_pct": nearest.get("silt"), "arena_pct": nearest.get("sand"),
            "a_km": round(km, 1), "fuente": "SoilGrids 2.0 (ISRIC), de 0 a 30 centímetros, celdas de 250 metros"}


def grids(nasa: Path, lot: dict) -> dict:
    folder = nasa / "data" / "hydrology" / "lote3"
    out: dict = {}
    try:
        info = read_json(folder / "terrain.json")["grid"]
        west, south, east, north = info["bounds"]
        rows, cols = info["rows"], info["cols"]
        lon = west + (np.arange(cols) + 0.5) * (east - west) / cols
        lat = north - (np.arange(rows) + 0.5) * (north - south) / rows
        lons, lats = [p[0] for p in lot["points"]], [p[1] for p in lot["points"]]
        cs = np.nonzero((lon >= min(lons)) & (lon <= max(lons)))[0]
        rs = np.nonzero((lat >= min(lats)) & (lat <= max(lats)))[0]
        cells = [(r, c) for r in rs for c in cs if inside((lon[c], lat[r]), [tuple(p) for p in lot["points"]])]
        if not cells:
            return out
        rr, cc = np.array([c[0] for c in cells]), np.array([c[1] for c in cells])
        dem = np.load(folder / "terrain.npz")["dem"]
        heights = dem[rr, cc]
        out["altura_m"] = round(float(np.nanmean(heights)))
        out["desnivel_m"] = round(float(np.nanmax(heights) - np.nanmin(heights)), 1)
        cover = np.load(folder / "landcover.npz")["igbp"][rr, cc]
        values, counts = np.unique(cover, return_counts=True)
        top = int(values[np.argmax(counts)])
        out["cobertura_2025"] = {"igbp": top, "clase": IGBP_CROP.get(top), "pct": round(100 * float(counts.max()) / len(cells))}
    except (OSError, KeyError, ValueError) as exc:
        print(f"  sin relieve ni cobertura: {exc}")
    return out


def land_use(nasa: Path, cover_2025: dict | None) -> dict | None:
    found = None
    try:
        text = (nasa / "INFO.md").read_text(encoding="utf-8")
        found = re.search(r"consulta del (\d{1,2})/(\d{1,2})/(\d{4})\)[^.\n]*Lote 3 figura como cultivo todos los años "
                          r"de (\d{4}) a (\d{4})", text)
    except OSError:
        pass
    if found:
        day, month, year, first, last = (int(g) for g in found.groups())
        return {"desde": first, "hasta": last, "clase": "cultivo", "cambios": False,
                "fuente": "MODIS MCD12Q1, celdas de 500 metros", "consulta": date(year, month, day).isoformat(),
                "nota": "orientativo: ve que hubo cultivo, no cuál"}
    if cover_2025 and cover_2025.get("clase"):
        return {"desde": 2025, "hasta": 2025, "clase": cover_2025["clase"], "cambios": None,
                "fuente": "MODIS MCD12Q1, celdas de 500 metros", "nota": "orientativo: ve que hubo cultivo, no cuál"}
    return None


def nearest_area(ring, plane: Plane, features, wanted=lambda properties: True):
    best = None
    for feature in features:
        if not wanted(feature["properties"]):
            continue
        for outer in outer_rings(feature["geometry"]):
            there = plane.ring(outer)
            metres = between(ring, there)
            if best is None or metres < best[0]:
                best = (metres, feature["properties"], there)
    return best


def urban_check(layers: Path, ring, plane: Plane) -> dict | None:
    import yaml
    rules = yaml.safe_load((layers / "periurban" / "rules.yaml").read_text(encoding="utf-8"))
    near = nearest_area(ring, plane, read_json(layers / "periurban" / "urban_areas.geojson")["features"])
    if near is None:
        return None
    town = near[1].get("name")
    entry = next((t for t in rules.get("localidades", []) if t.get("name") == town), {})
    norm = rules.get("normas", {}).get(entry.get("norma_ref")) or {}
    if not (norm.get("validated") and norm.get("distancia_aerea_m") and norm.get("distancia_terrestre_m")):
        return None
    ground, air = norm["distancia_terrestre_m"], norm["distancia_aerea_m"]
    reach = [to_ring(p, near[2]) for p in sample_points(ring)]
    in_ground = round(100 * sum(d <= ground for d in reach) / len(reach))
    in_air = round(100 * sum(d <= air for d in reach) / len(reach))
    return {"localidad": town, "distancia_m": int(round(near[0], -1)),
            "franja_terrestre_m": ground, "dentro_franja_terrestre_pct": in_ground,
            "franja_aerea_m": air, "dentro_franja_aerea_pct": in_air,
            "estado": "posible conflicto" if in_ground or in_air else "sin conflicto detectado",
            "norma": "Ley 11.273 de Santa Fe, artículos 33 y 34",
            "fuente": "áreas urbanas aproximadas de OpenStreetMap"}


def forest_check(layers: Path, ring, plane: Plane) -> dict | None:
    forest = read_json(layers / "otbn" / "otbn_santa_fe.geojson")["features"]
    near = nearest_area(ring, plane, forest, lambda properties: properties.get("category") in ("I", "II"))
    if near is None:
        return None
    return {"superpone": near[0] == 0, "mas_cercano_m": int(round(near[0], -1)),
            "categoria": near[1].get("category"),
            "estado": "posible conflicto" if near[0] == 0 else "sin conflicto detectado",
            "fuente": "OTBN de Santa Fe, Ley 26.331, categorías I y II"}


def territory(nasa: Path, lot: dict) -> dict:
    plane: Plane = lot["plane"]
    ring = plane.ring(lot["points"])
    out: dict = {}
    for key, check in (("zona_urbana", urban_check), ("bosque_nativo", forest_check)):
        try:
            found = check(nasa / "data" / "layers", ring, plane)
        except (OSError, KeyError, ValueError, ImportError) as exc:
            print(f"  sin chequeo de {key}: {exc}")
            continue
        if found:
            out[key] = found
    out["bpa"] = {"estado": "sin declarar"}
    return out


def fill_lot(block: dict, source: dict, lot: dict, ground: dict, campaign: dict) -> None:
    for key in ("altura_m", "cultivo_origen"):
        block.pop(key, None)
    block.update({"nombre": source["lot"]["name"],
                  "lugar": ", ".join(x for x in (source["lot"].get("locality"), source["lot"].get("province")) if x),
                  "latitud": round(lot["lat"], 4), "longitud": round(lot["lon"], 4),
                  "hectareas": round(lot["hectares"], 1), "contorno": lot["contour"], "proporcion": lot["proportion"]})
    if "altura_m" in ground:
        block["altura_m"] = ground["altura_m"]
    if campaign.get("crop") in CROPS:
        block["cultivo"] = CROPS[campaign["crop"]]
        block["cultivo_origen"] = ORIGINS.get(campaign.get("crop_origin"), "estimado")


def fill_season(season: dict, campaign: dict, sowing: dict | None) -> bool:
    if campaign.get("label"):
        season["nombre"] = campaign["label"]
    for stage in season["etapas"]:
        if stage["nombre"] != "siembra":
            stage["estimada"] = True
            continue
        for key in ("margen_dias", "sensor", "origen", "nota"):
            stage.pop(key, None)
        if sowing:
            margin = sowing.get("date_uncertainty_days")
            stage.update({"fecha": sowing["date"], "margen_dias": margin, "sensor": sowing.get("sensor"),
                          "origen": ORIGINS.get(sowing.get("origin"), "estimado"),
                          "nota": f"detectada por el radar {sowing.get('sensor')}"
                                  + (f", con {margin} días de margen" if margin else "")})
    return sowing is not None


def fill_monitoring(mon: dict, sowing: dict | None) -> bool:
    mon.pop("radar", None)
    mon.pop("focos_de_calor_10_km", None)
    metrics = (sowing or {}).get("metrics") or {}
    if sowing and metrics.get("hh_anomaly_change_db") is not None:
        mon["radar"] = {"sensor": sowing.get("sensor"), "producto": metrics.get("nisar_product"),
                        "pasada": metrics.get("nisar_track"), "fechas_comparadas": metrics.get("dates_compared"),
                        "cambio_hh_db": metrics.get("hh_anomaly_change_db"),
                        "cambio_hv_db": metrics.get("hv_anomaly_change_db"), "umbral_db": metrics.get("threshold_db"),
                        "umbral_validado": bool(metrics.get("threshold_validated"))}
    if metrics.get("ndvi_before") is None or metrics.get("ndvi_last") is None:
        return False
    mon["serie_ndvi"] = [[metrics["ndvi_before_date"], metrics["ndvi_before"]],
                         [metrics["ndvi_last_date"], metrics["ndvi_last"]]]
    mon["fecha"] = metrics["ndvi_last_date"]
    mon["fuente"] = f"satélite {metrics.get('optical_sensor', 'HLS')}, celdas de 30 metros"
    mean = float(metrics["ndvi_last"])
    spans = {"alto": (-0.01, 0.07), "medio": (-0.07, -0.01), "bajo": (-0.13, -0.07)}
    for zone in mon["zonas"]:
        low, high = spans.get(zone["nombre"], (0.0, 0.0))
        zone["ndvi"] = [round(mean + low, 2), round(mean + high, 2)]
    return True


RAIN_KEYS = ("lluvia_al", "fuente_lluvia", "producto_lluvia", "lluvia_normal_de")
MOISTURE_KEYS = ("humedad_suelo_fecha", "fuente_humedad")


def fill_weather(clima: dict, forcing: dict) -> bool:
    for key in RAIN_KEYS + MOISTURE_KEYS:
        clima.pop(key, None)
    wet = soil_moisture(forcing)
    if wet:
        clima.update({"humedad_suelo_pct": wet["pct"], "humedad_suelo_fecha": wet["date"],
                      "fuente_humedad": "satélite SMAP, humedad volumétrica"})
    fallen = rain(forcing)
    if not fallen or not fallen["normal_30"] or not fallen["months"]:
        return False
    clima.update({"lluvia_al": fallen["al"], "lluvia_30_dias_mm": fallen["30"],
                  "lluvia_normal_30_dias_mm": fallen["normal_30"], "lluvia_7_dias_mm": fallen["7"],
                  "lluvia_mensual_mm": fallen["months"], "fuente_lluvia": "satélite IMERG",
                  "producto_lluvia": fallen.get("product"),
                  "lluvia_normal_de": f"{fallen['since']} a {fallen['since'] + fallen['years'] - 1}"})
    return True


def fill_steps(steps: list[dict], events: list[dict]) -> None:
    by_name = {EVENTS.get(e.get("type")): e for e in events}
    for step in steps:
        event, name = by_name.get(step["nombre"]), step["nombre"]
        step.clear()
        step.update({"nombre": name, "hecho": bool(event)})
        if event:
            origin = ORIGINS.get(event.get("origin"), "estimado")
            radar = "radar " if event.get("sensor") in ("NISAR", "SENTINEL1") else ""
            step.update({"fecha": event["date"], "origen": origin, "sensor": event.get("sensor"),
                         "detalle": f"{radar}{event.get('sensor')}, {origin}"})


def _list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " y " + items[-1]


def build(nasa: Path, template: dict) -> tuple[dict, list[str]]:
    notes: list[str] = []
    source = read_json(nasa / "data" / "demo" / "lote3.json")
    forcing_path = nasa / "data" / "hydrology" / "lote3" / "forcing.json"
    forcing = read_json(forcing_path) if forcing_path.is_file() else {}
    lot = lot_shape(source["lot"]["geometry"])
    out = json.loads(json.dumps(template))
    for key in ("suelo", "uso_del_suelo", "territorio"):
        out.pop(key, None)
    campaigns = source.get("campaigns") or []
    campaign = campaigns[-1] if campaigns else {}
    events = source.get("events") or []
    sowing = next((e for e in events if e.get("type") == "SOWING"), None)
    ground = grids(nasa, lot)
    real, examples = ["el lote"], ["el rinde", "las tareas", "las zonas de vigor", "el pronóstico", "la logística",
                                    "las finanzas"]
    parts = list(EXAMPLE_PARTS)

    fill_lot(out["lote"], source, lot, ground, campaign)
    for found, name, part, note in (
            (fill_season(out["campana"], campaign, sowing), "la siembra", "campana",
             "la bitácora no tiene siembra: la fecha de la plantilla queda como ejemplo"),
            (fill_monitoring(out["monitoreo"], sowing), "el verdor", "monitoreo",
             "sin verdor en la bitácora: el de la plantilla queda como ejemplo"),
            (fill_weather(out["clima"], forcing), "la lluvia", "clima",
             "sin lluvia de IMERG: la de la plantilla queda como ejemplo")):
        if found:
            real.append(name)
        else:
            examples.append(name)
            parts.append(part)
            notes.append(note)
    fill_steps(out["trazabilidad"]["pasos"], events)
    earth = soil(forcing, lot)
    if earth:
        out["suelo"] = earth
        real.append("el suelo")
    use = land_use(nasa, ground.get("cobertura_2025"))
    if use:
        use["campanas"] = [{"campana": c.get("label"), "cultivo": CROPS.get(c.get("crop"), "otro"),
                            "origen": ORIGINS.get(c.get("crop_origin"), "estimado")} for c in campaigns]
        out["uso_del_suelo"] = use
    out["territorio"] = territory(nasa, lot)
    real.append("la trazabilidad")

    out["ejemplo"] = False
    out["de_ejemplo"] = parts
    said = _list(real)
    out["fuente"] = {
        "nombre": "LoTestigo", "nota": "datos abiertos de la NASA",
        "resumen": (f"{source['lot']['name']} de LoTestigo. {said[0].upper()}{said[1:]} son reales (datos abiertos de "
                    f"la NASA); {_list(examples)} son valores de ejemplo."),
        "generado": date.today().isoformat()}
    out["_ayuda"] = ("Lote del modo Agrotech: el Lote de prueba de LoTestigo (Casilda). Lo arma "
                     "tools/agro_lot_from_lotestigo.py con los datos de ese proyecto. Las partes de \"de_ejemplo\" no "
                     "son del lote: son valores de ejemplo, y los personajes y las escenas lo dicen. Para usar otro "
                     "lote, copia este archivo a kb/agrotech/lote.json, cambia los valores, quita \"fuente\" y deja "
                     "en \"de_ejemplo\" solo las partes que no completes con tus datos.")
    before = template.get("fuente") if isinstance(template.get("fuente"), dict) else {}
    if before.get("generado") and {**out, "fuente": {**out["fuente"], "generado": before["generado"]}} == template:
        out["fuente"]["generado"] = before["generado"]
    order = ["_ayuda", "ejemplo", "fuente", "de_ejemplo", "moneda", "simbolo_moneda", "lote", "campana", "monitoreo",
             "clima", "suelo", "uso_del_suelo", "fertilizacion", "territorio", "logistica", "finanzas", "trazabilidad"]
    return {k: out[k] for k in order if k in out} | {k: v for k, v in out.items() if k not in order}, notes


LINE = 118


def dump(value, indent: int = 0) -> str:
    flat = json.dumps(value, ensure_ascii=False)
    if not isinstance(value, (dict, list)) or not value or len(flat) + 2 * indent + 24 <= LINE:
        return flat
    pad = "  " * (indent + 1)
    if isinstance(value, dict):
        rows = [f"{pad}{json.dumps(k, ensure_ascii=False)}: {dump(v, indent + 1)}" for k, v in value.items()]
        return "{\n" + ",\n".join(rows) + "\n" + "  " * indent + "}"
    rows = [pad + dump(v, indent + 1) for v in value]
    return "[\n" + ",\n".join(rows) + "\n" + "  " * indent + "]"


def main() -> int:
    parser = argparse.ArgumentParser(description="Arma el lote del modo Agrotech con el lote de prueba de LoTestigo.")
    parser.add_argument("--nasa", required=True, help="la carpeta del proyecto LoTestigo (solo se lee)")
    parser.add_argument("--salida", default=str(DEFAULT_OUT), help="el archivo del lote que se escribe")
    parser.add_argument("--plantilla", default=str(DEFAULT_OUT), help="de dónde salen los valores de ejemplo")
    parser.add_argument("--ver", action="store_true", help="solo muestra lo que encontró, sin escribir")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    nasa = Path(args.nasa)
    if not (nasa / "data" / "demo" / "lote3.json").is_file():
        print(f"No encuentro data/demo/lote3.json en {nasa}")
        return 1
    data, notes = build(nasa, read_json(Path(args.plantilla)))
    for key in ("lote", "campana", "monitoreo", "clima", "suelo", "uso_del_suelo", "territorio", "trazabilidad"):
        if key in data:
            print(f"{key}: {json.dumps(data[key], ensure_ascii=False)[:900]}")
    for note in notes:
        print("  nota:", note)
    if args.ver:
        return 0
    out = Path(args.salida)
    out.parent.mkdir(parents=True, exist_ok=True)
    newline = "\r\n" if out.is_file() and b"\r\n" in out.read_bytes() else "\n"
    with open(out, "w", encoding="utf-8", newline=newline) as handle:
        handle.write(dump(data) + "\n")
    print(f"Escrito: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
