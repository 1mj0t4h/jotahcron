from __future__ import annotations

import re
from typing import Any

from mercado import Lot, Market, dec

from jotahcron.text import fold
from jotahcron.verticals.agrotech import lot_keys

TOPICS: list[tuple[str, tuple[str, ...]]] = [
    ("motivos", ("por que", "porque", "motivo", "motivos", "explica", "explicame", "a que se debe", "que mueve",
                 "por que sube", "por que baja")),
    ("bono", ("bono", "bonos", "cp", "certificado", "certificados", "participacion", "garantia", "garantias",
              "garantizado", "piso", "perder", "pierdo", "pierde", "perdida", "perdidas", "riesgo", "riesgos",
              "seguro", "cubre", "protege", "proteccion", "escenario", "escenarios", "sequia", "granizo", "helada",
              "cobro", "cobrar", "pago", "devuelve")),
    ("productor", ("productor", "productores", "reputacion", "confiable", "confiar", "confio", "historial",
                   "cumplio", "cumple", "mancha", "manchas", "incumplio", "antecedentes")),
    ("ndvi", ("ndvi", "verde", "verdor", "vigor", "satelite", "satelital", "salud", "zona", "zonas", "sano",
              "indice")),
    ("lluvia", ("lluvia", "lluvias", "llovio", "llueve", "llover", "clima", "agua", "seco", "seca", "humedad",
                "pronostico", "tiempo")),
    ("costos", ("costo", "costos", "gasto", "gastos", "margen", "ganancia", "ganancias", "rentabilidad",
                "rentable", "ingreso", "ingresos", "numeros", "plata", "gano", "dinero")),
    ("precio", ("precio", "token", "valor", "vale", "cotiza", "cotizacion", "sube", "subio", "baja", "bajo",
                "velas", "tendencia", "rendimiento", "movio", "mercado", "grafica", "grafico", "curva")),
    ("traza", ("trazabilidad", "trazable", "registro", "registros", "pasos", "auditoria", "certificar")),
    ("campana", ("cosecha", "cosechar", "etapa", "etapas", "campana", "siembra", "sembro", "cuando", "falta",
                 "floracion", "madurez")),
    ("comparar", ("comparar", "compara", "comparacion", "cual", "mejor", "conviene", "tres", "lotes", "todos",
                  "diferencia", "invertir", "invierto", "elegir", "elijo", "recomendas", "recomiendas")),
]
DRAW = ("dibuja", "dibujame", "grafica", "graficame", "grafico", "mostrame", "muestrame", "muestra", "ensename",
        "visualiza")
PER_LOT = {"motivos", "bono", "productor", "ndvi", "lluvia", "costos", "precio", "traza", "campana"}

SYSTEM = (
    "Eres Jota, una esfera de luz que acompaña a los inversores de secinvestor, una plataforma donde cada lote "
    "agrícola es un token respaldado por un bono. En secinvestor el inversor no comparte la pérdida como en un "
    "certificado de participación (CP): el bono le garantiza un piso (el cupón) y, si el lote pierde, el productor "
    "está obligado a responder con sus garantías; si no cumple, su perfil queda marcado para los demás inversores. "
    "Si el lote gana más que el cupón, el inversor cobra además una parte del excedente.\n\n"
    "Contesta en español rioplatense, natural y directo, tratando de vos, como en una charla: lo concreto primero, en tres frases cortas "
    "como mucho, sin markdown, listas, asteriscos ni emojis. Usa solo los datos del bloque <contexto>; si algo no "
    "está, dilo y no inventes. Escribe los números con coma decimal. Cuando un dato sea de ejemplo, dilo una vez y "
    "breve. No das consejos de inversión personalizados: explicas el estado del lote y los números para que la "
    "persona decida. Si el mensaje dice que en pantalla aparece una gráfica, nómbrala con naturalidad («Te dejo la "
    "gráfica de…») y explica qué muestra en una frase, sin describir colores."
)


def topic_of(text: str) -> str | None:
    words = re.findall(r"[a-z0-9]+", fold(text))
    folded = f" {' '.join(words)} "
    best, best_score = None, 0
    for name, keys in TOPICS:
        score = sum(2 if " " in k and f" {k} " in folded else 0 for k in keys)
        score += sum(1 for w in words if w in keys)
        if score > best_score:
            best, best_score = name, score
    return best


def asks_drawing(text: str) -> bool:
    words = set(re.findall(r"[a-z0-9]+", fold(text)))
    return bool(words & set(DRAW))


def named_lots(market: Market, text: str) -> list[Lot]:
    folded = f" {' '.join(re.findall(r'[a-z0-9]+', fold(text)))} "
    out = []
    for lot in market.lots:
        keys = set(lot_keys(lot.data)) | {" ".join(re.findall(r"[a-z0-9]+", fold(lot.bond["ticker"])))}
        if any(re.search(rf"\b{re.escape(k)}\b", folded) for k in keys if k):
            out.append(lot)
    return out


def _color(value: float) -> str:
    return "sube" if value >= 0 else "baja"


def lot_chart(lot: Lot, topic: str) -> dict | None:
    p = lot.payload()
    name = p["corto"]
    if topic == "motivos":
        rows = p["motivos"]
        return {"tipo": "barras", "titulo": f"Qué movió el token de {name} en 150 días", "unidad": "%",
                "etiquetas": [d["titulo"] for d in rows],
                "series": [{"nombre": "Efecto en el valor", "valores": [d["efecto_pct"] for d in rows],
                            "colores": [_color(d["efecto_pct"]) for d in rows]}]}
    if topic == "bono":
        rows = p["bono"]["escenarios"]
        return {"tipo": "grupos", "titulo": f"Qué cobrás por cada 100 US$ en {name}", "unidad": "US$",
                "etiquetas": [s["nombre"] for s in rows], "referencia": 100,
                "series": [{"nombre": "Certificado de participación", "valores": [s["cp"] for s in rows],
                            "color": "cp"},
                           {"nombre": "Bono secinvestor", "valores": [s["bono"] for s in rows], "color": "bono"}],
                "nota": f"Piso garantizado: {dec(p['bono']['piso'])} US$"}
    if topic == "productor":
        rows = p["productor"]["historial"]
        return {"tipo": "barras", "titulo": f"Historial de {p['productor']['nombre']}", "unidad": "% del rinde",
                "etiquetas": [h["campana"] for h in rows], "referencia": 100,
                "series": [{"nombre": "Rinde logrado frente al prometido", "valores": [h["rinde_pct"] for h in rows],
                            "colores": ["baja" if h["mancha"] else "aviso" if h["resultado"] != "cumplio" else "sube"
                                        for h in rows]}],
                "nota": f"Reputación {p['productor']['puntaje']} de 100 · {p['productor']['nivel']}"}
    if topic == "ndvi":
        zones = p["monitoreo"]["zonas"]
        return {"tipo": "barras", "titulo": f"Vigor del cultivo en {name} (satélite)", "unidad": "ha",
                "etiquetas": [f"Vigor {z['nombre']} · NDVI {dec(z['ndvi'][0])}–{dec(z['ndvi'][1])}" for z in zones],
                "series": [{"nombre": "Hectáreas", "valores": [z["hectareas"] for z in zones],
                            "colores": [{"alto": "sube", "medio": "aviso"}.get(z["nombre"], "baja") for z in zones]}],
                "nota": f"NDVI actual {dec(p['monitoreo']['ndvi_actual'])}" if p["monitoreo"]["ndvi_actual"] else None}
    if topic == "lluvia":
        rows = p["clima"].get("lluvia_mensual_mm", [])
        return {"tipo": "grupos", "titulo": f"Lluvia por mes en {name}", "unidad": "mm",
                "etiquetas": [m.capitalize() for m, _, _ in rows],
                "series": [{"nombre": "Llovió", "valores": [v for _, v, _ in rows], "color": "acento"},
                           {"nombre": "Lo normal", "valores": [n for _, _, n in rows], "color": "neutro"}]}
    if topic == "costos":
        fin = p["finanzas"]
        costs = fin["costos_us_ha"]
        labels = ["Ingreso"] + [k.capitalize() for k in costs] + ["Margen"]
        values = [fin["ingreso_us_ha"]] + [-v for v in costs.values()] + [fin["margen_us_ha"]]
        return {"tipo": "barras", "titulo": f"Números por hectárea en {name}", "unidad": "US$/ha",
                "etiquetas": labels,
                "series": [{"nombre": "US$ por hectárea", "valores": values,
                            "colores": ["acento"] + ["baja"] * len(costs) + [_color(fin["margen_us_ha"])]}],
                "nota": f"Rentabilidad esperada del lote: {dec(p['bono']['rentabilidad_lote_pct'], 1)} %"}
    if topic == "precio":
        rows = p["velas"][-60:]
        return {"tipo": "linea", "titulo": f"{p['ticker']}: valor del token, últimos 60 días", "unidad": "",
                "etiquetas": [c["t"][8:10] + "/" + c["t"][5:7] for c in rows],
                "series": [{"nombre": "Cierre", "valores": [c["c"] for c in rows],
                            "color": _color(rows[-1]["c"] - rows[0]["c"])}]}
    if topic == "traza":
        steps = p["trazabilidad"]["pasos"]
        return {"tipo": "pasos", "titulo": f"Trazabilidad de {name}",
                "etiquetas": [s["nombre"].capitalize() for s in steps],
                "series": [{"nombre": "Registrado", "valores": [1 if s.get("hecho") else 0 for s in steps]}],
                "nota": f"{p['trazabilidad']['calculos']['hechos']} de {p['trazabilidad']['calculos']['total']} pasos"}
    if topic == "campana":
        stages = p["etapas"]
        return {"tipo": "pasos", "titulo": f"Campaña {p['campana']} en {name}",
                "etiquetas": [s["nombre"].capitalize() for s in stages],
                "series": [{"nombre": "Cumplida", "valores": [1 if s["fecha"] <= lot.today.isoformat() else 0
                                                              for s in stages]}],
                "nota": f"Avance {p['avance_pct']} % · cosecha en {p['dias_a_cosecha']} días"}
    return None


def compare_chart(market: Market, topic: str | None) -> dict:
    rows = market.summary()
    labels = [f"{r['corto']} · {r['cultivo']}" for r in rows]
    if topic == "bono":
        return {"tipo": "grupos", "titulo": "Bono por cada 100 US$ invertidos", "unidad": "US$", "referencia": 100,
                "etiquetas": labels,
                "series": [{"nombre": "Piso garantizado", "valores": [r["bono"]["piso"] for r in rows],
                            "color": "neutro"},
                           {"nombre": "Pago esperado", "valores": [r["bono"]["esperado"] for r in rows],
                            "color": "bono"}]}
    if topic == "productor":
        return {"tipo": "barras", "titulo": "Reputación de cada productor", "unidad": "de 100", "etiquetas": labels,
                "series": [{"nombre": "Reputación", "valores": [r["productor"]["puntaje"] for r in rows],
                            "colores": ["sube" if r["productor"]["puntaje"] >= 75 else "aviso" for r in rows]}]}
    if topic in ("precio", "motivos"):
        return {"tipo": "barras", "titulo": "Cómo se movió cada token en 7 días", "unidad": "%", "etiquetas": labels,
                "series": [{"nombre": "Cambio en 7 días", "valores": [r["precio"]["cambio_7d_pct"] for r in rows],
                            "colores": [_color(r["precio"]["cambio_7d_pct"]) for r in rows]}]}
    return {"tipo": "grupos", "titulo": "Los tres lotes frente a frente", "unidad": "%", "etiquetas": labels,
            "series": [{"nombre": "Rentabilidad esperada del lote",
                        "valores": [r["bono"]["rentabilidad_lote_pct"] for r in rows], "color": "acento"},
                       {"nombre": "Cupón garantizado del bono", "valores": [r["bono"]["cupon_periodo_pct"] for r in rows],
                        "color": "bono"}]}


def plan(market: Market, text: str, page_lot: str | None) -> dict:
    topic = topic_of(text)
    named = named_lots(market, text)
    focus = named[0] if len(named) == 1 else market.get(page_lot) if not named else None
    if len(named) > 1:
        topic = topic if topic in ("bono", "productor", "precio", "motivos") else "comparar"
    draw = asks_drawing(text)
    chart = None
    if focus is not None and topic in PER_LOT:
        chart = lot_chart(focus, topic)
    elif focus is not None and topic == "comparar":
        chart = compare_chart(market, None)
    elif focus is None and (topic or draw):
        chart = compare_chart(market, topic)
    elif focus is not None and draw:
        chart = lot_chart(focus, "precio")
    return {"tema": topic, "lote": focus.id if focus else None, "grafica": chart}


def context_for(market: Market, focus: Lot | None) -> str:
    head = f"Hoy es {market.today.isoformat()}."
    if focus is None:
        body = f"{head}\nLos tres lotes de la plataforma:\n{market.compare_context()}"
    else:
        body = (f"{head}\nLote que mira la persona:\n{focus.context()}\n\nLos tres lotes, para comparar:\n"
                f"{market.compare_context()}")
    return re.sub(r"(?<=\d)\.(?=\d)", ",", body)


def messages(market: Market, text: str, decision: dict, history: list[dict]) -> list[dict]:
    focus = market.get(decision["lote"])
    out: list[dict] = [{"role": "system", "content": SYSTEM}]
    for turn in history[-6:]:
        role = "assistant" if turn.get("rol") == "jota" else "user"
        content = str(turn.get("texto") or "").strip()
        if content:
            out.append({"role": role, "content": content[:600]})
    shown = decision["grafica"]
    note = f"\nEn pantalla aparece la gráfica «{shown['titulo']}»." if shown else ""
    out.append({"role": "user", "content": f"{text}\n\n<contexto>\n{context_for(market, focus)}{note}\n</contexto>"})
    return out


def clean(text: str) -> str:
    text = re.sub(r"[*#_`>]+", "", text)
    text = re.sub(r"^\s*[-•]\s*", "", text, flags=re.M)
    return re.sub(r"\s+", " ", text).strip()


def fallback(market: Market, decision: dict) -> str:
    focus = market.get(decision["lote"])
    topic = decision["tema"]
    if focus is None:
        rows = market.summary()
        best = max(rows, key=lambda r: r["bono"]["rentabilidad_lote_pct"])
        safest = max(rows, key=lambda r: r["productor"]["puntaje"])
        return (f"Hay tres lotes: {', '.join(r['corto'] + ' con ' + r['cultivo'] for r in rows)}. "
                f"El de mayor rentabilidad esperada es {best['corto']}, con {dec(best['bono']['rentabilidad_lote_pct'], 1)} %, "
                f"y el productor con mejor reputación es el de {safest['corto']}.")
    p = focus.payload()
    b, rep = p["bono"], p["productor"]
    if topic == "bono":
        worst = b["escenarios"][-1]
        return (f"Con el bono de {p['corto']} tenés un piso de {dec(b['piso'])} US$ por cada 100. Si hay granizo o "
                f"helada, con un CP cobrarías {dec(worst['cp'], 0)} y con el bono seguís cobrando {dec(worst['bono'], 0)}: "
                f"la diferencia la pone el productor.")
    if topic == "productor":
        return (f"{rep['nombre']} tiene {rep['puntaje']} de 100 de reputación, nivel {rep['nivel'].lower()}, "
                f"con {rep['manchas']} marca{'s' if rep['manchas'] != 1 else ''} en su historial.")
    if topic in ("precio", "motivos"):
        top = p["motivos"][0]
        return (f"El token {p['ticker']} vale {dec(p['precio']['ultimo'])} y se movió {dec(p['precio']['cambio_7d_pct'])} % "
                f"en 7 días. Lo que más pesó fue {top['titulo'].lower()}: {top['detalle']}")
    return focus.context().split("\n")[0]


async def answer(market: Market, llm: Any, text: str, page_lot: str | None, history: list[dict]) -> dict:
    decision = plan(market, text, page_lot)
    reply, offline = None, False
    if llm is not None:
        try:
            raw = await llm.chat(messages(market, text, decision, history), role="chat", temperature=0.4,
                                 num_predict=320)
            reply = clean(raw) or None
        except Exception:
            reply = None
    if not reply:
        offline = True
        reply = fallback(market, decision)
    return {"respuesta": reply, "grafica": decision["grafica"], "lote": decision["lote"], "tema": decision["tema"],
            "sin_modelo": offline}
