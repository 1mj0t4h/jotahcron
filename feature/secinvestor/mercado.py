from __future__ import annotations

import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT / "server") not in sys.path:
    sys.path.insert(0, str(ROOT / "server"))

from jotahcron.verticals.agrotech import build, facts, summary

LOTS_DIR = ROOT / "vertical" / "agrotech"
BONDS_FILE = HERE / "datos" / "bonos.json"
NOMINAL = 100.0
WINDOW_DAYS = 150
MONTHS = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8, "sep": 9, "oct": 10,
          "nov": 11, "dic": 12}
GROWTH_END = ("floración", "espigazón", "llenado de granos")
RESULTS = {
    "cumplio": {"texto": "Cumplió", "castigo": 0},
    "garantia": {"texto": "Respondió con garantías", "castigo": 6},
    "atraso": {"texto": "Pagó con atraso", "castigo": 18},
    "incumplio": {"texto": "No respondió", "castigo": 40},
}


def r(value: float, digits: int = 2) -> float:
    return round(float(value), digits)


def dec(value: float, digits: int = 2) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _month_date(label: str, today: date) -> date | None:
    month = MONTHS.get(str(label).strip().lower()[:3])
    if month is None:
        return None
    year = today.year if month <= today.month else today.year - 1
    return min(date(year, month, 15), today)


def _interp(points: list[tuple[date, float]], day: date) -> float:
    if not points:
        return 0.0
    if day <= points[0][0]:
        return points[0][1]
    for (d0, v0), (d1, v1) in zip(points, points[1:]):
        if d0 <= day <= d1:
            span = (d1 - d0).days or 1
            return v0 + (v1 - v0) * (day - d0).days / span
    return points[-1][1]


def _stage(data: dict, names: tuple[str, ...] | str) -> dict | None:
    names = (names,) if isinstance(names, str) else names
    return next((s for s in data["campana"]["etapas"] if s["nombre"] in names), None)


def reputation(producer: dict) -> dict:
    history = producer.get("historial", [])
    penalty = sum(RESULTS.get(h.get("resultado"), RESULTS["incumplio"])["castigo"] for h in history)
    bonus = min(8, 2 * sum(1 for h in history if h.get("resultado") == "cumplio"))
    score = max(0, min(100, 92 - penalty + bonus))
    label = "Excelente" if score >= 90 else "Buena" if score >= 75 else "Con alertas" if score >= 55 else "Riesgosa"
    rows = [{**h, "texto": RESULTS.get(h.get("resultado"), RESULTS["incumplio"])["texto"],
             "mancha": RESULTS.get(h.get("resultado"), RESULTS["incumplio"])["castigo"] >= 15} for h in history]
    return {"nombre": producer.get("nombre"), "desde": producer.get("desde"), "puntaje": score, "nivel": label,
            "historial": rows, "manchas": sum(1 for row in rows if row["mancha"])}


class Lot:

    def __init__(self, bond: dict, today: date):
        source = json.loads((LOTS_DIR / bond["archivo"]).read_text(encoding="utf-8"))
        self.bond = bond
        self.today = today
        self.data = build(source, today)
        self.id = bond["id"]
        lote, fin, log = self.data["lote"], self.data["finanzas"], self.data["logistica"]
        self.ha = lote["hectareas"]
        self.yield_t = lote["rinde_esperado_t_ha"]
        self.price = fin["precio_us_t"]
        self.freight = log["puerto"]["flete_us_t"]
        self.selling = fin["comercializacion_pct"] / 100
        insurance = fin["seguro"]["suma_asegurada_us_ha"] * fin["seguro"]["prima_pct"] / 100
        self.capital_ha = sum(fin["costos_us_ha"].values()) + insurance
        self.sowing = date.fromisoformat(_stage(self.data, "siembra")["fecha"])
        self.harvest = date.fromisoformat(_stage(self.data, "cosecha")["fecha"])
        growth = _stage(self.data, GROWTH_END)
        self.growth_end = date.fromisoformat(growth["fecha"]) if growth else self.harvest
        self.start = today - timedelta(days=WINDOW_DAYS - 1)
        self._signals()

    def margin(self, price: float, yield_t: float) -> float:
        return price * yield_t - yield_t * (self.freight + price * self.selling) - self.capital_ha

    def roi(self, price: float, yield_t: float) -> float:
        return self.margin(price, yield_t) / self.capital_ha

    def _signals(self) -> None:
        fin, clima, mon = self.data["finanzas"], self.data["clima"], self.data["monitoreo"]
        prices = [(d, float(v)) for m, v in fin.get("serie_precio_us_t", []) if (d := _month_date(m, self.today))]
        prices.append((self.today, float(self.price)))
        self.price_points = sorted(dict(prices).items())
        rains = []
        for m, real, normal in clima.get("lluvia_mensual_mm", []):
            d = _month_date(m, self.today)
            if d:
                rains.append((d, max(-0.5, min(0.5, (real - normal) / max(normal, 50)))))
        self.rain_points = sorted(dict(rains).items())
        self.ndvi_points = [(date.fromisoformat(d), float(v)) for d, v in mon.get("serie_ndvi", [])]
        days = [self.start + timedelta(days=i) for i in range(WINDOW_DAYS)]
        anomaly = {d: _interp(self.rain_points, d) for d in
                   (self.start - timedelta(days=60) + timedelta(days=i) for i in range(WINDOW_DAYS + 60))}
        self.days = days
        self.p = [_interp(self.price_points, d) for d in days]
        self.rain = [sum(anomaly[d - timedelta(days=k)] for k in range(60)) / 60 for d in days]
        self.ndvi = [_interp(self.ndvi_points, min(d, self.growth_end)) for d in days]
        span = max(1, (self.harvest - self.sowing).days)
        self.progress = [min(1.0, max(0.0, (d - self.sowing).days / span)) for d in days]

    def _value(self, p: float, rain: float, ndvi: float, progress: float) -> float:
        rain_now, ndvi_now, progress_now = self.rain[-1], self.ndvi[-1], self.progress[-1]
        yield_t = self.yield_t * (1 + 0.18 * (rain - rain_now)) * (1 + 0.9 * (ndvi - ndvi_now))
        weight = (0.7 + 0.3 * progress) / (0.7 + 0.3 * progress_now)
        return NOMINAL * (1 + self.roi(p, yield_t) * weight)

    def candles(self) -> list[dict]:
        rng = random.Random(sum(ord(c) * (i + 1) for i, c in enumerate(self.id)))
        base = [self._value(self.p[i], self.rain[i], self.ndvi[i], self.progress[i]) for i in range(WINDOW_DAYS)]
        noise, e = [], 0.0
        for _ in base:
            e = 0.72 * e + rng.gauss(0, 0.0045)
            noise.append(e)
        last = noise[-1]
        noise = [n - last * i / (len(noise) - 1) for i, n in enumerate(noise)]
        closes = [b * (1 + n) for b, n in zip(base, noise)]
        tokens = self.tokens()
        out, prev = [], closes[0] * (1 - 0.003)
        for i, day in enumerate(self.days):
            close = closes[i]
            high = max(prev, close) * (1 + abs(rng.gauss(0, 0.0032)))
            low = min(prev, close) * (1 - abs(rng.gauss(0, 0.0032)))
            ret = (close - prev) / prev if prev else 0.0
            volume = tokens * 0.07 * (1 + 45 * abs(ret)) * rng.uniform(0.6, 1.4)
            reasons = self._reasons(i, prev, close)
            out.append({"t": day.isoformat(), "o": r(prev, 3), "h": r(high, 3), "l": r(low, 3), "c": r(close, 3),
                        "v": round(volume), "m": reasons})
            prev = close
        return out

    def _reasons(self, i: int, prev: float, close: float) -> dict:
        if i == 0 or not prev:
            return {}
        state = [self.p[i - 1], self.rain[i - 1], self.ndvi[i - 1], self.progress[i - 1]]
        now = [self.p[i], self.rain[i], self.ndvi[i], self.progress[i]]
        before = self._value(*state)
        parts = {}
        for k, name in enumerate(("precio", "lluvia", "vigor", "campana")):
            mixed = list(state)
            mixed[k] = now[k]
            parts[name] = r(100 * (self._value(*mixed) - before) / prev, 3)
        parts["mercado"] = r(100 * (close - prev) / prev - sum(parts.values()), 3)
        return parts

    def drivers(self) -> list[dict]:
        first, last = 0, WINDOW_DAYS - 1
        start_value = self._value(self.p[first], self.rain[first], self.ndvi[first], self.progress[first])
        state = [self.p[first], self.rain[first], self.ndvi[first], self.progress[first]]
        now = [self.p[last], self.rain[last], self.ndvi[last], self.progress[last]]
        out = []
        crop = self.data["lote"]["cultivo"]
        texts = {
            "precio": (f"Precio del {crop}", f"Pasó de {r(state[0], 0):g} a {r(now[0], 0):g} US$ por tonelada.",
                       "Un grano más caro sube el ingreso esperado del lote."),
            "lluvia": ("Lluvia de los últimos 60 días",
                       f"De {r(100 * state[1], 0):+g} % a {r(100 * now[1], 0):+g} % respecto de lo normal.",
                       "Con más agua que lo normal el rinde esperado mejora; con menos, baja."),
            "vigor": ("Índice verde (NDVI) del satélite",
                      f"Pasó de {dec(state[2])} a {dec(now[2])}." if state[2] != now[2]
                      else f"Se mantiene en {dec(now[2])} en esta etapa del cultivo.",
                      "Mide cuán vigoroso está el cultivo: más verde, más rinde esperado."),
            "campana": ("Avance de la campaña",
                        f"Del {r(100 * state[3], 0):g} % al {r(100 * now[3], 0):g} % del camino a la cosecha.",
                        "Cuanto más cerca de la cosecha, menos incertidumbre queda en el lote."),
        }
        for k, name in enumerate(("precio", "lluvia", "vigor", "campana")):
            mixed = list(now)
            mixed[k] = state[k]
            effect = 100 * (self._value(*now) - self._value(*mixed)) / start_value
            title, detail, why = texts[name]
            out.append({"id": name, "titulo": title, "detalle": detail, "porque": why, "efecto_pct": r(effect, 1)})
        return sorted(out, key=lambda d: -abs(d["efecto_pct"]))

    def markers(self) -> list[dict]:
        out = []
        for stage in self.data["campana"]["etapas"]:
            day = date.fromisoformat(stage["fecha"])
            if self.start <= day <= self.today:
                out.append({"t": day.isoformat(), "tipo": "etapa", "texto": stage["nombre"].capitalize()})
        for day, value in self.ndvi_points:
            if self.start <= day <= self.today:
                out.append({"t": day.isoformat(), "tipo": "satelite", "texto": f"NDVI {value:g}".replace(".", ",")})
        return sorted(out, key=lambda m: m["t"])

    def tokens(self) -> int:
        return round(self.ha * self.capital_ha / NOMINAL)

    def bond_terms(self) -> dict:
        bond = self.bond
        issue = self.sowing
        maturity = self.harvest + timedelta(days=30)
        days = (maturity - issue).days
        coupon = bond["cupon_anual_pct"] / 100 * days / 365
        share = bond["participacion_pct"] / 100
        roi_now = self.roi(self.price, self.yield_t)

        def pays(roi: float) -> dict:
            cp = NOMINAL * (1 + roi)
            floor = NOMINAL * (1 + coupon)
            bono = floor + NOMINAL * share * max(0.0, roi - coupon)
            return {"rentabilidad_lote_pct": r(100 * roi, 1), "cp": r(cp), "bono": r(bono),
                    "cubre_productor": r(max(0.0, floor - cp))}

        scenarios = [("Lo esperado hoy", self.price, self.yield_t),
                     ("Precio del grano −10 %", self.price * 0.9, self.yield_t),
                     ("Precio del grano +10 %", self.price * 1.1, self.yield_t),
                     ("Rinde −20 %", self.price, self.yield_t * 0.8),
                     ("Rinde +20 %", self.price, self.yield_t * 1.2),
                     ("Sequía: rinde −40 %", self.price, self.yield_t * 0.6),
                     ("Granizo o helada: rinde −60 %", self.price, self.yield_t * 0.4)]
        sold = self.tokens() * bond["suscripto_pct"] / 100
        return {
            "valor_nominal": NOMINAL,
            "tokens": self.tokens(),
            "suscripto_pct": bond["suscripto_pct"],
            "tokens_disponibles": round(self.tokens() - sold),
            "capital_us": round(self.ha * self.capital_ha),
            "capital_us_ha": round(self.capital_ha),
            "emision": issue.isoformat(),
            "vencimiento": maturity.isoformat(),
            "dias": days,
            "cupon_anual_pct": bond["cupon_anual_pct"],
            "cupon_periodo_pct": r(100 * coupon, 1),
            "participacion_pct": bond["participacion_pct"],
            "piso": r(NOMINAL * (1 + coupon)),
            "esperado": pays(roi_now)["bono"],
            "rentabilidad_lote_pct": r(100 * roi_now, 1),
            "rinde_indiferencia_t_ha": r(self.capital_ha / (self.price - self.freight - self.price * self.selling), 1),
            "garantias": bond["garantias"],
            "escenarios": [{"nombre": name, **pays(self.roi(p, y))} for name, p, y in scenarios],
        }

    def origin(self) -> dict:
        source = self.data.get("fuente") or {}
        example = self.data.get("ejemplo") is True
        return {"todo_ejemplo": example, "partes_ejemplo": [] if example else self.data.get("de_ejemplo", []),
                "fuente": source.get("nombre"), "resumen": source.get("resumen")}

    def payload(self, *, full: bool = True) -> dict:
        lote, camp = self.data["lote"], self.data["campana"]
        mon, clima, fin = self.data["monitoreo"], self.data["clima"], self.data["finanzas"]
        candles = self.candles()
        last, prev = candles[-1], candles[-2]
        week = candles[-8]
        out = {
            "id": self.id,
            "ticker": self.bond["ticker"],
            "nombre": lote["nombre"],
            "lugar": lote["lugar"],
            "corto": lote["lugar"].split(",")[1].strip() if lote["lugar"].count(",") >= 2
            else lote["lugar"].split(",")[0].strip(),
            "cultivo": lote["cultivo"],
            "hectareas": lote["hectareas"],
            "campana": camp["nombre"],
            "etapa": camp["calculos"]["etapa_actual"],
            "proxima_etapa": camp["calculos"]["proxima_etapa"],
            "avance_pct": camp["calculos"]["avance_pct"],
            "dias_a_cosecha": camp["calculos"]["dias_a_cosecha"],
            "cosecha": self.harvest.isoformat(),
            "precio": {
                "ultimo": last["c"],
                "cambio_24h_pct": r(100 * (last["c"] - prev["c"]) / prev["c"]),
                "cambio_7d_pct": r(100 * (last["c"] - week["c"]) / week["c"]),
                "max_24h": last["h"], "min_24h": last["l"],
                "volumen_24h": last["v"],
                "chispa": [c["c"] for c in candles[-45:]],
            },
            "bono": self.bond_terms(),
            "productor": reputation(self.bond["productor"]),
            "origen": self.origin(),
        }
        if not full:
            return out
        out.update({
            "velas": candles,
            "marcadores": self.markers(),
            "motivos": self.drivers(),
            "lote": {"contorno": lote["contorno"], "proporcion": lote.get("proporcion", 1),
                     "latitud": lote["latitud"], "longitud": lote["longitud"]},
            "monitoreo": {"fuente": mon.get("fuente"), "fecha": mon.get("fecha"), "zonas": mon["zonas"],
                          "zona_baja": mon.get("zona_baja"), "grilla": mon["grilla"],
                          "serie_ndvi": mon.get("serie_ndvi", []), **mon["calculos"]},
            "clima": {k: clima[k] for k in ("lluvia_30_dias_mm", "lluvia_normal_30_dias_mm", "pronostico_7_dias_mm",
                                            "humedad_suelo_pct", "riesgo_helada", "lluvia_mensual_mm")
                      if k in clima} | {"calculos": clima["calculos"]},
            "suelo": self.data.get("suelo", {}),
            "finanzas": {"precio_us_t": fin["precio_us_t"], "serie_precio_us_t": fin.get("serie_precio_us_t", []),
                         "rinde_t_ha": lote["rinde_esperado_t_ha"], "toneladas": lote["calculos"]["toneladas"],
                         **{k: fin["calculos"][k] for k in ("ingreso_us_ha", "costos_us_ha", "costo_total_us_ha",
                                                            "margen_us_ha", "margen_total_us",
                                                            "rinde_de_indiferencia_t_ha", "escenarios")}},
            "trazabilidad": self.data["trazabilidad"],
            "etapas": camp["etapas"],
        })
        return out

    def context(self) -> str:
        b = self.bond_terms()
        rep = reputation(self.bond["productor"])
        c = self.candles()
        lines = [summary(self.data)]
        lines += facts(self.data, "B")
        lines.append(
            f"Token {self.bond['ticker']}: vale {c[-1]['c']:.2f} (base 100), {100 * (c[-1]['c'] - c[-2]['c']) / c[-2]['c']:+.2f} % "
            f"en 24 horas y {100 * (c[-1]['c'] - c[-8]['c']) / c[-8]['c']:+.2f} % en 7 días.")
        lines.append(
            f"Bono del lote: cupón garantizado {b['cupon_anual_pct']} % anual ({b['cupon_periodo_pct']} % hasta el "
            f"vencimiento del {b['vencimiento']}), piso de {b['piso']:.2f} por cada 100 invertidos, pago esperado "
            f"{b['esperado']:.2f}; además el inversor cobra el {b['participacion_pct']} % de lo que el lote gane "
            f"por encima del cupón. Rentabilidad esperada del lote: {b['rentabilidad_lote_pct']} %. "
            f"Suscripto: {b['suscripto_pct']} %.")
        lines.append("Escenarios por cada 100 invertidos (certificado de participación frente a bono): " + "; ".join(
            f"{s['nombre']}: CP {s['cp']:.0f}, bono {s['bono']:.0f}" for s in b["escenarios"]) + ".")
        lines.append("Garantías: " + "; ".join(b["garantias"]) + ".")
        lines.append(f"Productor: {rep['nombre']}, reputación {rep['puntaje']} de 100 ({rep['nivel']}). Historial: "
                     + "; ".join(f"{h['campana']} {h['texto'].lower()}" + (f" ({h['nota']})" if h.get("nota") else "")
                                 for h in rep["historial"]) + ".")
        lines.append("Qué mueve el valor del token desde hace 150 días: " + "; ".join(
            f"{d['titulo']} {d['efecto_pct']:+.1f} %: {d['detalle']}" for d in self.drivers()) + ".")
        if self.data.get("ejemplo") is True:
            lines.append("Todos los datos de este lote son de ejemplo.")
        elif self.data.get("fuente"):
            lines.append(self.data["fuente"]["resumen"])
        lines.append("El bono, el productor y su historial son de ejemplo.")
        return "\n".join(lines)


class Market:

    def __init__(self, today: date | None = None):
        self.today = today or date.today()
        bonds = json.loads(BONDS_FILE.read_text(encoding="utf-8"))["lotes"]
        self.lots = [Lot(b, self.today) for b in bonds]

    def get(self, lot_id: str | None) -> Lot | None:
        return next((lot for lot in self.lots if lot.id == lot_id), None)

    def summary(self) -> list[dict]:
        return [lot.payload(full=False) for lot in self.lots]

    def compare_context(self) -> str:
        rows = []
        for lot in self.lots:
            p = lot.payload(full=False)
            b, rep = p["bono"], p["productor"]
            rows.append(f"{p['corto']} ({p['ticker']}, {p['nombre']}): {p['hectareas']:g} hectáreas de {p['cultivo']} "
                        f"en {p['etapa']}, cosecha en {p['dias_a_cosecha']} días; token {p['precio']['ultimo']:.2f}, "
                        f"{p['precio']['cambio_7d_pct']:+.2f} % en 7 días; rentabilidad esperada del lote "
                        f"{b['rentabilidad_lote_pct']} %; bono con cupón {b['cupon_anual_pct']} % anual, piso "
                        f"{b['piso']:.2f} y pago esperado {b['esperado']:.2f} por cada 100; suscripto "
                        f"{b['suscripto_pct']} %; productor con reputación {rep['puntaje']} ({rep['nivel']}"
                        f"{', ' + str(rep['manchas']) + ' mancha' + ('s' if rep['manchas'] != 1 else '') if rep['manchas'] else ''}).")
        payloads = [lot.payload(full=False) for lot in self.lots]
        best = max(payloads, key=lambda p: p["bono"]["rentabilidad_lote_pct"])
        trusted = max(payloads, key=lambda p: p["productor"]["puntaje"])
        floor = max(payloads, key=lambda p: p["bono"]["piso"])
        week = max(payloads, key=lambda p: p["precio"]["cambio_7d_pct"])
        rows.append(f"Mayor rentabilidad esperada: {best['corto']}. Productor con mejor reputación: {trusted['corto']}. "
                    f"Bono con piso más alto: {floor['corto']}. Token que más subió en 7 días: {week['corto']}.")
        return "\n".join(rows)

