from __future__ import annotations

import unicodedata
from datetime import date
from typing import Any

_MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
           "noviembre", "diciembre")

FOCUS = {"A": "fletes, acopio y puerto", "B": "margen, precios, seguro y crédito",
         "C": "el cultivo, el clima y la trazabilidad"}
HOST_FOCUS = "tu lote, el clima, la logística y las finanzas"
COVERS = {"A": "fletes, acopio, silobolsas y puerto", "B": "margen, precios, vender o guardar, seguro y crédito",
          "C": "el cultivo, la floración, el clima y la trazabilidad"}
YIELD, TASKS, ZONES, FORECAST = "lote.rinde_esperado_t_ha", "campana.tareas", "monitoreo.zonas", "clima.pronostico"
FERTILIZATION = "fertilizacion"


def num(value: Any) -> str:
    if isinstance(value, bool) or value is None:
        return str(value)
    value = float(value)
    if value == int(value):
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def day(text: str, today: date | None = None) -> str:
    when = date.fromisoformat(text)
    out = f"{when.day} de {_MONTHS[when.month - 1]}"
    if today is not None and when.year not in (today.year, today.year + 1):
        out += f" de {when.year}"
    return out


def _n(value: Any, one: str, many: str) -> str:
    return f"{num(value)} {one if value == 1 else many}"


def _days(n: Any) -> str:
    return _n(n, "día", "días")


def _ha(n: Any) -> str:
    return _n(n, "hectárea", "hectáreas")


def _tons(n: Any) -> str:
    return _n(n, "tonelada", "toneladas")


def _trucks(n: Any) -> str:
    return _n(n, "camión", "camiones")


def _mm(n: Any) -> str:
    return _n(n, "milímetro", "milímetros")


def _km(n: Any) -> str:
    return _n(n, "kilómetro", "kilómetros")


def _sensor(name: Any) -> str:
    name = str(name)
    if name.upper() in ("NISAR", "SENTINEL1"):
        return f"el radar {'Sentinel-1' if name.upper() == 'SENTINEL1' else name}"
    if name.upper() == "MANUAL":
        return "una carga a mano"
    return f"el satélite {name}"


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " y " + items[-1]


def _month(text: str) -> str:
    return str(text).split(" de ")[0].strip()


class Ficha:

    def __init__(self, data: dict):
        self.d = data
        self.money = str(data.get("moneda") or "dólares")
        self.today = date.fromisoformat(data["campana"]["calculos"]["hoy"])

    def m(self, value: Any) -> str:
        return f"{num(value)} {self.money}"

    def _stage(self, name: str) -> dict | None:
        return next((s for s in self.d["campana"]["etapas"] if s["nombre"] == name), None)


    def example(self, part: str) -> bool:
        if self.d.get("ejemplo") is True:
            return True
        parts = self.d.get("de_ejemplo")
        return isinstance(parts, list) and (part in parts or part.split(".")[0] in parts)

    @property
    def mixed(self) -> bool:
        parts = self.d.get("de_ejemplo")
        return self.d.get("ejemplo") is not True and isinstance(parts, list) and bool(parts)


    def where(self) -> str | None:
        lote = self.d["lote"]
        lat, lon = lote.get("latitud"), lote.get("longitud")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (lat, lon)):
            return None
        out = (f"Ubicación: {num(round(abs(lat), 2))} grados {'sur' if lat < 0 else 'norte'} y "
               f"{num(round(abs(lon), 2))} grados {'oeste' if lon < 0 else 'este'}")
        height = lote.get("altura_m")
        if isinstance(height, (int, float)) and not isinstance(height, bool):
            out += f", a {_n(height, 'metro', 'metros')} de altura"
        return out + "."

    def sowing(self) -> str | None:
        stage = self._stage("siembra")
        if not stage or not stage.get("sensor"):
            return None
        out = f"Siembra: el {day(stage['fecha'], self.today)}"
        margin = stage.get("margen_dias")
        if isinstance(margin, (int, float)) and margin:
            out += f", con {_days(margin)} de margen"
        out += f"; la detectó {_sensor(stage['sensor'])}"
        if stage.get("origen") == "verificado":
            out += ", verificada"
        return out + "."

    def lot(self, *, place: bool = True, stage: bool = True) -> str:
        lote, calc = self.d["lote"], self.d["campana"]["calculos"]
        out = f"Tu lote: {_ha(lote['hectareas'])} de {lote['cultivo']}"
        if place:
            out += f" en {lote['lugar']}"
        if stage and calc["etapa_actual"] and calc["dias_a_cosecha"] > 0:
            out += f", en {calc['etapa_actual']}"
        return out + "."

    def harvest(self, *, tons: bool = False) -> str:
        calc = self.d["campana"]["calculos"]
        harvest = self._stage("cosecha")
        when = day(harvest["fecha"], self.today)
        out = (f"Cosecha: el {when}, en {_days(calc['dias_a_cosecha'])}" if calc["dias_a_cosecha"] > 0
               else f"Cosecha: era el {when}")
        if tons:
            out += (f"; {_tons(self.d['lote']['calculos']['toneladas'])}, "
                    f"{_trucks(self.d['logistica']['calculos']['camiones'])}")
        return out + "."


    def flowering(self) -> str | None:
        calc = self.d["campana"]["calculos"]
        upcoming = calc["proxima_etapa"]
        if not upcoming or upcoming == "cosecha":
            return None
        stage = self._stage(upcoming)
        return (f"{upcoming[0].upper()}{upcoming[1:]}: el {day(stage['fecha'], self.today)}, en "
                f"{_days(calc['dias_a_proxima_etapa'])}.")

    def vigour(self, *, short: bool = False) -> str:
        mon = self.d["monitoreo"]
        calc = mon["calculos"]
        zones = {z["nombre"]: z for z in mon["zonas"]}
        good = zones.get("alto")
        out = f"Vigor: bueno en el {num(good['pct'])} por ciento" if good else "Vigor: sin zona de vigor alto"
        if short:
            return out + (f"; revisar {mon['zona_baja']}." if calc["hectareas_a_revisar"] else ".")
        if calc["ndvi_actual"] is not None:
            out += f"; índice verde {num(calc['ndvi_actual'])}"
            if calc["cambio_ndvi"] is not None:
                out += ", en subida" if calc["cambio_ndvi"] > 0 else ", en baja" if calc["cambio_ndvi"] < 0 else ""
        return out + "."

    def check_zone(self) -> str | None:
        mon = self.d["monitoreo"]
        if not mon["calculos"]["hectareas_a_revisar"]:
            return "Zona a revisar: ninguna, no hay vigor bajo."
        return f"Zona a revisar: {mon['zona_baja']}, {_ha(mon['calculos']['hectareas_a_revisar'])} de vigor bajo."

    def _versus(self) -> str:
        anomaly = self.d["clima"]["calculos"]["anomalia_lluvia_pct"]
        if not anomaly:
            return "lo normal"
        return f"{num(abs(anomaly))} por ciento {'menos' if anomaly < 0 else 'más'} de lo normal"

    def rain(self) -> str:
        c = self.d["clima"]
        if c.get("lluvia_al") and c.get("fuente_lluvia"):
            return (f"Lluvia: {_mm(c['lluvia_30_dias_mm'])} en los 30 días al {day(c['lluvia_al'], self.today)}, "
                    f"{self._versus()}; {c['fuente_lluvia']}.")
        return f"Lluvia del mes: {_mm(c['lluvia_30_dias_mm'])}, {self._versus()}."

    def greenness(self) -> str | None:
        mon = self.d["monitoreo"]
        calc, series = mon["calculos"], mon.get("serie_ndvi") or []
        if calc["ndvi_actual"] is None or not series:
            return None
        out = f"Cultivo: índice verde {num(calc['ndvi_actual'])} el {day(series[-1][0], self.today)}"
        if calc["cambio_ndvi"]:
            out += f", en {'subida' if calc['cambio_ndvi'] > 0 else 'baja'} desde {num(series[-2][1])}"
        return out + f"; {str(mon['fuente']).split(',')[0]}."

    def soil(self) -> str | None:
        ground, c = self.d.get("suelo"), self.d["clima"]
        parts = []
        if isinstance(ground, dict) and ground.get("textura"):
            parts.append(str(ground["textura"]))
        if c.get("fuente_humedad") and c.get("humedad_suelo_fecha"):
            parts.append(f"humedad {num(c['humedad_suelo_pct'])} por ciento el "
                         f"{day(c['humedad_suelo_fecha'], self.today)}, {str(c['fuente_humedad']).split(',')[0]}")
        return "Suelo: " + "; ".join(parts) + "." if parts else None

    def land_use(self) -> str | None:
        use = self.d.get("uso_del_suelo")
        if not isinstance(use, dict) or not use.get("clase") or not use.get("hasta"):
            return None
        years = (f"cada año de {use['desde']} a {use['hasta']}" if use.get("desde") and use["desde"] != use["hasta"]
                 else f"en {use['hasta']}")
        out = f"Uso del suelo: {use['clase']} {years}, según {str(use.get('fuente') or 'el satélite').split()[0]}"
        if len(use.get("campanas") or []) < 2:
            out += "; la rotación no está registrada"
        return out + "."

    def rotation(self) -> str | None:
        use = self.d.get("uso_del_suelo")
        rot = use.get("rotacion") if isinstance(use, dict) else None
        if not rot:
            return None
        seasons = "; ".join(f"{c['campana']} {c['cultivo']}" for c in use["campanas"] if c.get("cultivo"))
        out = f"Rotación: {seasons}; gramíneas en {num(rot['gramineas'])} de {num(rot['campanas'])} campañas"
        out += ", repite cultivo, conviene rotar" if rot["repite"] else ", sin repetir cultivo"
        return out + "."

    def soil_test(self) -> str | None:
        fert = self.d.get("fertilizacion")
        soil = fert.get("analisis") if isinstance(fert, dict) else None
        if not isinstance(soil, dict):
            return None
        calc = fert.get("calculos") or {}
        parts = []
        if soil.get("fosforo_ppm") is not None:
            level = f", {calc['nivel_fosforo']}" if calc.get("nivel_fosforo") else ""
            parts.append(f"fósforo {num(soil['fosforo_ppm'])} partes por millón{level}")
        if soil.get("materia_organica_pct") is not None:
            parts.append(f"materia orgánica {num(soil['materia_organica_pct'])} por ciento")
        if soil.get("nitratos_kg_ha") is not None:
            parts.append(f"nitrógeno de nitratos {num(soil['nitratos_kg_ha'])} kilos por hectárea")
        if soil.get("azufre_ppm") is not None:
            parts.append(f"azufre {num(soil['azufre_ppm'])} partes por millón")
        if not parts:
            return None
        lead = "Análisis de suelo de ejemplo" if self.mixed and self.example(FERTILIZATION) else "Análisis de suelo"
        return f"{lead} del {day(soil['fecha'], self.today)}: " + "; ".join(parts) + "."

    def fertilizer_plan(self) -> str | None:
        fert = self.d.get("fertilizacion")
        plan = [i for i in (fert.get("plan") or []) if i.get("kg_ha")] if isinstance(fert, dict) else []
        if not plan:
            return None
        items = []
        for item in plan:
            when = date.fromisoformat(item["fecha"])
            state = ("hecho" if item.get("hecho") else f"pendiente para el {day(item['fecha'], self.today)}"
                     if when >= self.today else "sin registro")
            items.append(f"{item['producto']}, {num(item['kg_ha'])} kilos por hectárea {item['momento']}, {state}")
        lead = "Fertilización de ejemplo" if self.mixed and self.example(FERTILIZATION) else "Fertilización"
        return f"{lead}: " + "; ".join(items) + "."

    def nutrients(self) -> str | None:
        fert = self.d.get("fertilizacion")
        calc = fert.get("calculos") if isinstance(fert, dict) else None
        if not calc:
            return None
        crop = self.d["lote"]["cultivo"]
        if calc["cultivo_fija_nitrogeno"]:
            out = f"Nitrógeno: la {crop} lo fija con el inoculante, no hace falta urea"
        elif calc["nitrogeno_necesario_kg_ha"] is not None:
            out = (f"Nitrógeno: el {crop} necesita unos {num(calc['nitrogeno_necesario_kg_ha'])} kilos por hectárea "
                   f"para {_tons(self.d['lote']['rinde_esperado_t_ha'])}; el suelo aporta "
                   f"{num(calc['nitrogeno_del_suelo_kg_ha'] or 0)} y el plan {num(calc['nitrogeno_del_plan_kg_ha'])}")
            gap = calc["nitrogeno_faltante_kg_ha"]
            out += (f"; faltan unos {num(gap)}, unos {num(calc['urea_extra_kg_ha'])} kilos más de urea" if gap
                    else "; alcanza")
        else:
            out = "Nitrógeno: sin dato de lo que necesita este cultivo"
        if calc.get("reposicion_fosforo_pct") is not None:
            out += (f". Fósforo: el plan repone el {num(calc['reposicion_fosforo_pct'])} por ciento de lo que se lleva "
                    "la cosecha")
        if calc.get("azufre_del_plan_kg_ha"):
            out += f"; azufre, {num(calc['azufre_del_plan_kg_ha'])} kilos por hectárea"
        return out + "."

    def town(self) -> str | None:
        checks = self.d.get("territorio")
        town = checks.get("zona_urbana") if isinstance(checks, dict) else None
        if not isinstance(town, dict) or not town.get("localidad"):
            return None
        out = f"Zona urbana: {town['localidad']} a {_n(town['distancia_m'], 'metro', 'metros')}"
        strips = []
        for share, metres, how in ((town.get("dentro_franja_aerea_pct"), town.get("franja_aerea_m"), "aérea"),
                                   (town.get("dentro_franja_terrestre_pct"), town.get("franja_terrestre_m"),
                                    "terrestre")):
            if share:
                whole = "todo el lote" if share >= 100 else f"el {num(share)} por ciento del lote"
                strips.append(f"{whole} a menos de {num(metres)} metros, donde la ley restringe la aplicación {how} "
                              "de productos de clase A y B")
        if strips:
            out += "; posible conflicto: " + _join(strips) + "; conviene consultarlo"
        return out + "."

    def forest(self) -> str | None:
        checks = self.d.get("territorio")
        forest = checks.get("bosque_nativo") if isinstance(checks, dict) else None
        if not isinstance(forest, dict) or forest.get("mas_cercano_m") is None:
            return None
        if forest.get("superpone"):
            return "Bosque nativo: posible conflicto, el lote se superpone con bosque protegido."
        return (f"Bosque nativo: el lote no lo toca; el protegido más cercano está a "
                f"{_n(forest['mas_cercano_m'], 'metro', 'metros')}.")

    def estimated(self, *, flowering: bool = True) -> str | None:
        parts = []
        calc = self.d["campana"]["calculos"]
        upcoming = calc["proxima_etapa"]
        stage = self._stage(upcoming) if upcoming else None
        if flowering and stage and upcoming != "cosecha" and stage.get("estimada"):
            parts.append(f"{upcoming} el {day(stage['fecha'], self.today)}, faltan "
                         f"{_days(calc['dias_a_proxima_etapa'])}")
        harvest = self._stage("cosecha")
        if harvest and harvest.get("estimada") and calc["dias_a_cosecha"] > 0:
            parts.append(f"cosecha el {day(harvest['fecha'], self.today)}, faltan {_days(calc['dias_a_cosecha'])}")
        return "Estimado: " + "; ".join(parts) + "." if parts else None


    def said_zones(self) -> str | None:
        if not self.example(ZONES):
            return f"{self.vigour(short=True)} {self.check_zone()}"
        mon = self.d["monitoreo"]
        good = next((z for z in mon["zonas"] if z["nombre"] == "alto"), None)
        out = "Vigor de ejemplo: " + (f"bueno en el {num(good['pct'])} por ciento" if good else "sin zona alta")
        if mon["calculos"]["hectareas_a_revisar"]:
            out += (f". Zona a revisar de ejemplo: {mon['zona_baja']}, "
                    f"{_ha(mon['calculos']['hectareas_a_revisar'])}")
        return out + "."

    def said_forecast(self, *, frost: bool = False) -> str:
        if not self.example(FORECAST):
            return self.forecast()
        c = self.d["clima"]
        out = f"Pronóstico de ejemplo: {_mm(c['pronostico_7_dias_mm'])} esta semana"
        return out + (f"; helada, riesgo {c['riesgo_helada']}." if frost else ".")

    def said_task(self) -> str | None:
        task = self.d["campana"]["calculos"]["proxima_tarea"]
        if not task or not self.example(TASKS):
            return self.task()
        said = task["tarea"].rstrip(".")
        return f"Tarea de ejemplo: {said[0].lower()}{said[1:]}, el {day(task['fecha'], self.today)}."

    def said_margin(self) -> str:
        if not self.example("finanzas"):
            return self.margin()
        calc = self.d["finanzas"]["calculos"]
        return f"Margen de ejemplo: {self.m(calc['margen_us_ha'])} por hectárea, {num(calc['margen_total_us'])} en total."

    def said_tons(self) -> str:
        name = "Cosecha de ejemplo" if self.example(YIELD) else "Cosecha"
        return (f"{name}: {_tons(self.d['lote']['calculos']['toneladas'])}, "
                f"{_trucks(self.d['logistica']['calculos']['camiones'])}.")

    def forecast(self) -> str:
        c = self.d["clima"]
        return (f"Pronóstico: {_mm(c['pronostico_7_dias_mm'])} esta semana; riesgo de helada "
                f"{c['riesgo_helada']}.")

    def weather(self) -> str:
        c = self.d["clima"]
        return (f"Pronóstico: {_mm(c['pronostico_7_dias_mm'])} esta semana; el último mes llovió "
                f"{self._versus()}.")

    def task(self) -> str | None:
        task = self.d["campana"]["calculos"]["proxima_tarea"]
        if not task:
            return None
        ahead = (date.fromisoformat(task["fecha"]) - self.today).days
        lead = "Esta semana" if ahead <= 7 else "Próxima tarea"
        text = task["tarea"].rstrip(".")
        return f"{lead}: {text[0].lower()}{text[1:]}, el {day(task['fecha'], self.today)}."

    def trace(self) -> str:
        t = self.d["trazabilidad"]
        if any(s.get("origen") for s in t["pasos"]):
            seen = [f"{s['nombre']}, por {s['detalle']}" if s.get("detalle") else s["nombre"]
                    for s in t["pasos"] if s.get("hecho")]
            total = len(t["pasos"])
            if not seen:
                return "Trazabilidad: nada registrado aún."
            return (f"Trazabilidad: registrado {num(len(seen))} de {_n(total, 'paso', 'pasos')}: {_join(seen)}"
                    + ("; lo demás, sin registro." if len(seen) < total else "."))
        done = [s["nombre"] for s in t["pasos"] if s.get("hecho")]
        following = t["calculos"]["proximo"]
        out = "Trazabilidad: " + (f"registrados {_join(done)}" if done else "nada registrado aún")
        if following:
            out += f"; falta desde {following}" if done else f"; lo primero es {following}"
        return out + "."


    def to_move(self) -> str:
        return (f"Tu lote: {_ha(self.d['lote']['hectareas'])} de {self.d['lote']['cultivo']}, "
                f"{_tons(self.d['logistica']['calculos']['toneladas'])} para sacar.")

    def trucks(self) -> str:
        log = self.d["logistica"]
        return f"Camiones para sacar la cosecha: {num(log['calculos']['camiones'])}, de {_tons(log['camion_t'])} cada uno."

    def harvest_days(self) -> str:
        calc = self.d["logistica"]["calculos"]
        return f"Días de cosecha: {num(calc['dias_de_cosecha'])}, cargando {_trucks(calc['camiones_por_dia'])} por día."

    def freight(self, to: str) -> str:
        log = self.d["logistica"]
        place, calc = log[to], log["calculos"]
        total = calc["flete_acopio_total_us" if to == "acopio" else "flete_puerto_total_us"]
        out = (f"Flete {'al acopio' if to == 'acopio' else 'al puerto'}: {self.m(place['flete_us_t'])} por tonelada, "
               f"{num(total)} en total")
        if to == "puerto":
            out += f"; pesa el {num(calc['flete_puerto_pct_del_precio'])} por ciento del precio"
        return out + "."

    def places(self) -> str:
        log = self.d["logistica"]
        return (f"Distancias: {log['puerto']['nombre']}, {_km(log['puerto']['km'])}; "
                f"{log['acopio']['nombre']}, {num(log['acopio']['km'])}.")

    def bags(self) -> str:
        log = self.d["logistica"]
        return (f"Silobolsas: {num(log['calculos']['silobolsas'])}, de {_tons(log['silobolsa_t'])}; "
                f"guardar todo cuesta {self.m(log['calculos']['guardar_en_bolsa_total_us'])}.")

    def road(self) -> str:
        log, c = self.d["logistica"], self.d["clima"]
        dirt = log["acopio"]["km_de_tierra"]
        if not dirt:
            return "Camino: todo asfaltado, la lluvia no lo corta."
        out = (f"Camino: {_km(dirt)} de tierra; con {_mm(log['camino_cortado_desde_mm'])} "
               f"de lluvia se corta {_days(log['camino_cortado_dias'])}")
        if log["calculos"]["camino_en_riesgo"]:
            out += f", y esta semana se esperan {num(c['pronostico_7_dias_mm'])}"
        return out + "."


    def margin(self) -> str:
        calc = self.d["finanzas"]["calculos"]
        return f"Margen: {self.m(calc['margen_us_ha'])} por hectárea, {num(calc['margen_total_us'])} en total."

    def price(self) -> str:
        lote, fin = self.d["lote"], self.d["finanzas"]
        return (f"Tu lote: {_ha(lote['hectareas'])} de {lote['cultivo']}, {_tons(lote['calculos']['toneladas'])} "
                f"a {self.m(fin['precio_us_t'])} la tonelada.")

    def break_even(self) -> str:
        calc = self.d["finanzas"]["calculos"]
        return f"Rinde de indiferencia: {_tons(calc['rinde_de_indiferencia_t_ha'])} por hectárea."

    def scenarios(self) -> str:
        by = {s["nombre"]: s["margen_us_ha"] for s in self.d["finanzas"]["calculos"]["escenarios"]}
        parts = []
        for what, step in (("precio", 10), ("rinde", 20)):
            down, up = by.get(f"si el {what} baja {step} por ciento"), by.get(f"si el {what} sube {step} por ciento")
            if down is not None:
                parts.append((f"si el {what} baja {step} por ciento", down))
            if up is not None and what == "precio":
                parts.append(("si sube", up))
        if not parts:
            return ""
        (lead, first), rest = parts[0], parts[1:]
        text = f"Margen {lead}: {self.m(first)} por hectárea"
        return text + "".join(f"; {what}, {num(value)}" for what, value in rest) + "."

    def keep_or_sell(self) -> str | None:
        keep = self.d["finanzas"]["calculos"]["vender_o_guardar"]
        if not keep:
            return None
        later, now = _month(keep["guardar_hasta"]), _month(keep["vender_en"])
        if keep["conviene_guardar"]:
            return (f"Guardar en silobolsa hasta {later} conviene: deja {self.m(keep['diferencia_us_t'])} más "
                    f"por tonelada que vender en {now}.")
        return (f"Vender en {now} conviene: guardar hasta {later} deja {self.m(abs(keep['diferencia_us_t']))} "
                "menos por tonelada.")

    def insurance(self) -> str:
        fin = self.d["finanzas"]
        calc = fin["calculos"]["seguro"]
        return (f"Seguro de {fin['seguro']['cubre']}: {self.m(calc['prima_us_ha'])} por hectárea, "
                f"{num(calc['prima_total_us'])} en total.")

    def credit(self) -> str:
        fin = self.d["finanzas"]
        c, calc = fin["credito"], fin["calculos"]["credito"]
        return f"Crédito de {self.m(c['monto_us'])} a {_days(c['dias'])}: {num(calc['intereses_us'])} de intereses."

    def joint(self) -> str:
        calc = self.d["finanzas"]["calculos"]["compra_conjunta"]
        return f"Compra conjunta: ahorras {self.m(calc['ahorro_total_us'])}."

    def sold(self) -> str:
        fin = self.d["finanzas"]
        return f"Vendido: {_tons(fin['calculos']['vendido_t'])}, el {num(fin['vendido_pct'])} por ciento."


def _general(f: Ficha) -> list[str | None]:
    if not f.mixed:
        return [f.lot(), f.flowering(), f.harvest(), f.vigour(), f.check_zone(), f.rain(), f.forecast(), f.task(),
                f.trace()]
    return [f.lot(), f.sowing(), f.greenness(), f.estimated(), f.rain(), f.trace(), f.where(), f.soil(),
            f.land_use(), f.town(), f.forest(), f.said_zones(), f.said_forecast(frost=True), f.said_task()]


def _agronomy(f: Ficha) -> list[str | None]:
    return [f.rotation(), f.soil_test(), f.fertilizer_plan(), f.nutrients()]


def _host(f: Ficha) -> list[str | None]:
    if not f.mixed:
        return [f.lot(), f.harvest(tons=True), f.vigour(short=True), f.weather(), f.margin()]
    return [f.lot(), f.where(), f.sowing(), f.estimated(flowering=False), f.rain(), f.land_use(), f.trace(),
            f.said_tons(), f.said_margin(), f.said_forecast()]


def lines_for(data: dict, track: str | None) -> list[str]:
    f = Ficha(data)
    if track == "A":
        out = [f.to_move(), f.trucks(), f.harvest_days(), f.freight("puerto"), f.freight("acopio"), f.places(),
               f.bags(), f.road()]
    elif track == "B":
        out = [f.price(), f.margin(), f.break_even(), f.scenarios(), f.keep_or_sell(), f.insurance(), f.credit(),
               f.joint(), f.sold()]
    else:
        out = (_general(f) + _agronomy(f)) if track == "C" else _host(f)
    return [line for line in out if line]


def kind(data: dict, track: str | None) -> str:
    f = Ficha(data)
    if data.get("ejemplo") is True:
        return "ejemplo"
    if not f.mixed:
        return "propio"
    block = {"A": "logistica", "B": "finanzas"}.get(track or "")
    if block:
        return "cifras" if f.example(block) else "propio"
    return "mixto"


def example_marks(data: dict, track: str | None) -> list[str]:
    f = Ficha(data)
    if not f.mixed or track in ("A", "B"):
        return []
    marks: list[str] = []
    mon, c = data["monitoreo"], data["clima"]
    if track is None and f.example("finanzas"):
        calc = data["finanzas"]["calculos"]
        marks += [num(calc["margen_us_ha"]), num(calc["margen_total_us"])]
    if track is None and f.example(YIELD):
        marks += [num(data["lote"]["calculos"]["toneladas"]), f"{num(data['logistica']['calculos']['camiones'])} camiones"]
    if track == "C" and f.example(ZONES):
        marks += ["vigor", "zona a revisar", str(mon.get("zona_baja") or "")]
    if f.example(FORECAST):
        marks += ["pronóstico", f"{num(c['pronostico_7_dias_mm'])} milímetros"] + (["helada"] if track == "C" else [])
    task = data["campana"]["calculos"]["proxima_tarea"]
    if track == "C" and task and f.example(TASKS):
        marks.append(" ".join(str(task["tarea"]).split()[:3]))
    real = " ".join(line for line in lines_for(data, track) if "de ejemplo" not in line).lower()
    return [m.lower() for m in marks if m and len(m) > 2 and m.lower() not in real]


def estimate_marks(data: dict, track: str | None) -> list[str]:
    f = Ficha(data)
    if not f.mixed or track in ("A", "B"):
        return []
    calc = data["campana"]["calculos"]
    marks: list[str] = []
    upcoming = calc["proxima_etapa"] if track == "C" else None
    for name, days in ((upcoming, calc["dias_a_proxima_etapa"]), ("cosecha", calc["dias_a_cosecha"])):
        stage = f._stage(name) if name else None
        if stage and stage.get("estimada") and days:
            marks += [day(stage["fecha"], f.today), _days(days)]
    real = " ".join(line for line in lines_for(data, track) if not line.startswith("Estimado:")).lower()
    return [m.lower() for m in dict.fromkeys(marks) if m.lower() not in real]


def _fold(text: Any) -> str:
    folded = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(ch for ch in folded if not unicodedata.combining(ch)).strip()


def lot_name(data: dict) -> str:
    lote = data.get("lote") or {}
    names = lote.get("apodos") or []
    if names:
        name = str(names[0]).strip()
        return name[0].upper() + name[1:]
    return str(lote.get("lugar") or lote.get("nombre") or "el lote").split(",")[0].strip()


def lot_keys(data: dict) -> list[str]:
    lote = data.get("lote") or {}
    keys = [_fold(n) for n in lote.get("apodos") or [] if str(n).strip()]
    place = str(lote.get("lugar") or "").split(",")[0]
    for extra in (place, lote.get("nombre")):
        if extra and _fold(extra) not in keys:
            keys.append(_fold(extra))
    return [k for k in keys if k]


def _said_list(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " y " + items[-1]


def _brief(data: dict) -> str:
    lote = data["lote"]
    return f"{lot_name(data)}, {_ha(lote['hectareas'])} de {lote['cultivo']}"


def overview(lots: list[dict]) -> str:
    numbers = {2: "dos", 3: "tres", 4: "cuatro", 5: "cinco", 6: "seis"}
    count = numbers.get(len(lots), num(len(lots)))
    parts = [_brief(d) for d in lots]
    listed = "; ".join(parts[:-1]) + "; y " + parts[-1] if len(parts) > 1 else parts[0]
    return f"Tienes {count} lotes: {listed}. ¿Cuál?"


def which(lots: list[dict]) -> str:
    names = [lot_name(d) for d in lots]
    said = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " o " + names[-1]
    return f"¿De cuál lote? {said}."


def intro(data: dict) -> str:
    lote, calc = data["lote"], data["campana"]["calculos"]
    out = f"{lot_name(data)}: {lote['nombre']}, {_ha(lote['hectareas'])} de {lote['cultivo']} en {lote['lugar']}"
    if calc["etapa_actual"] and calc["dias_a_cosecha"] > 0:
        out += f", en {calc['etapa_actual']}"
    return out + ". ¿Qué quieres saber?"


def compare(lots: list[dict]) -> str:
    parts = []
    for d in lots:
        f = Ficha(d)
        harvest = f._stage("cosecha")
        fin = d["finanzas"]["calculos"]
        parts.append(f"{lot_name(d)}, {d['lote']['cultivo']}, {_ha(d['lote']['hectareas'])}, margen "
                     f"{f.m(fin['margen_us_ha'])} por hectárea ({num(fin['margen_total_us'])} en total), cosecha el "
                     f"{day(harvest['fecha'], f.today)}, trazabilidad {num(d['trazabilidad']['calculos']['hechos'])} de "
                     f"{num(d['trazabilidad']['calculos']['total'])} pasos")
    best = max(lots, key=lambda d: d["finanzas"]["calculos"]["margen_us_ha"])
    return ("Tus lotes: " + "; ".join(parts) + f". El de mayor margen por hectárea es {lot_name(best)}; "
            "los márgenes son de ejemplo.")


def summary(data: dict) -> str:
    f = Ficha(data)
    lote, camp = data["lote"], data["campana"]["calculos"]
    fin, log, mon, c = data["finanzas"]["calculos"], data["logistica"], data["monitoreo"], data["clima"]
    out = [f"El lote de {lot_name(data)}, {lote['nombre']}, en {lote['lugar']}: {_ha(lote['hectareas'])} de "
           f"{lote['cultivo']}" + (f", en {camp['etapa_actual']}" if camp["etapa_actual"] and camp["dias_a_cosecha"] > 0
                                   else "") + "."]
    harvest = f._stage("cosecha")
    if camp["dias_a_cosecha"] > 0:
        out.append(f"La cosecha {'se estima para' if harvest.get('estimada') else 'es'} el "
                   f"{day(harvest['fecha'], f.today)}, en {_days(camp['dias_a_cosecha'])}, con "
                   f"{_tons(lote['calculos']['toneladas'])} esperadas.")
    zones = {z["nombre"]: z for z in mon["zonas"]}
    if mon["calculos"]["ndvi_actual"] is not None:
        trend = mon["calculos"]["cambio_ndvi"] or 0
        good = zones.get("alto")
        out.append(f"El cultivo tiene índice verde {num(mon['calculos']['ndvi_actual'])}, "
                   f"{'en subida' if trend > 0 else 'en baja' if trend < 0 else 'estable'}"
                   + (f"; vigor bueno en el {num(good['pct'])} por ciento" if good else "")
                   + (f", y hay que revisar {mon['zona_baja']}" if mon["calculos"]["hectareas_a_revisar"] else "")
                   + ".")
    out.append(f"Llovieron {_mm(c['lluvia_30_dias_mm'])} en el último mes, {f._versus()}; se esperan "
               f"{num(c['pronostico_7_dias_mm'])} esta semana y el riesgo de helada es {c['riesgo_helada']}.")
    ground = data.get("suelo") or {}
    fert = (data.get("fertilizacion") or {}).get("calculos")
    soil_bits = []
    if ground.get("textura"):
        soil_bits.append(f"El suelo es {str(ground['textura']).split(',')[0]}")
    if fert and fert.get("nivel_fosforo"):
        soil_bits.append(f"el fósforo está {fert['nivel_fosforo']}")
    if fert:
        if fert["cultivo_fija_nitrogeno"]:
            soil_bits.append(f"la {lote['cultivo']} fija su nitrógeno")
        elif fert["nitrogeno_faltante_kg_ha"]:
            soil_bits.append(f"faltan unos {num(fert['nitrogeno_faltante_kg_ha'])} kilos de nitrógeno por hectárea")
        elif fert["nitrogeno_necesario_kg_ha"]:
            soil_bits.append("el nitrógeno alcanza")
    if soil_bits:
        out.append(_said_list(soil_bits) + ".")
    out.append(f.rotation() or "La rotación no está registrada.")
    t = data["trazabilidad"]
    done = [s["nombre"] for s in t["pasos"] if s.get("hecho")]
    out.append(f"Trazabilidad: {num(len(done))} de {_n(len(t['pasos']), 'paso', 'pasos')} registrados"
               + (f": {_said_list(done)}" if done else "") + ".")
    out.append(f"Rentabilidad: margen de {f.m(fin['margen_us_ha'])} por hectárea, {num(fin['margen_total_us'])} en "
               f"total; el rinde de indiferencia es {_tons(fin['rinde_de_indiferencia_t_ha'])} por hectárea.")
    port = str(log["puerto"]["nombre"])
    port = "al " + port[3:] if port.startswith("el ") else "a " + port
    out.append(f"Logística: {_trucks(log['calculos']['camiones'])} para sacar la cosecha; flete {port}, "
               f"{f.m(log['puerto']['flete_us_t'])} por tonelada.")
    if data.get("ejemplo") is True:
        out.append("Todos estos datos son de ejemplo.")
    elif f.mixed:
        out.append("La siembra, el verdor, la lluvia, el suelo y la trazabilidad son reales; el resto es de ejemplo.")
    return " ".join(out)
