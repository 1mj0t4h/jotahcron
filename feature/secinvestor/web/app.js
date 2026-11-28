import { Velas, aro, chispa, fecha, mapaLote, miniGrafica, numero, rangoNdvi, signo } from "./graficas.js";
import { Holograma } from "./holograma.js";
import { Jota } from "./jota.js";

const vista = document.getElementById("vista");
const estadoDatos = document.getElementById("fecha-datos");
const cache = { lista: null, lotes: new Map() };
let grafico = null;
const jota = new Jota();
const holograma = new Holograma({
  alNoEstar: () => {
    aviso("El holograma de Jota no está en marcha: te abro el chat.");
    jota.alternar(true);
  },
});
jota.alPulsar = () => holograma.abrir(jota.lote);

const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const tono = (v) => (v >= 0 ? "sube" : "baja");
const usd = (v, d = 0) => `US$ ${numero(v, d)}`;
const sigla = { maíz: "MZ", soja: "SJ", trigo: "TR" };
const claseCultivo = (c) => ({ maíz: "maiz", soja: "soja", trigo: "trigo" })[c] || "";

export function aviso(texto) {
  const t = document.getElementById("toast");
  t.textContent = texto;
  t.classList.add("visible");
  clearTimeout(aviso.reloj);
  aviso.reloj = setTimeout(() => t.classList.remove("visible"), 3200);
}

async function pedir(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `Error ${r.status}`);
  return r.json();
}

async function lista() {
  if (!cache.lista) cache.lista = await pedir("/api/lotes");
  estadoDatos.innerHTML = `<span class="punto" style="background:var(--sube)"></span>Datos al ${fecha(cache.lista.hoy, true)}`;
  return cache.lista;
}

async function lote(id) {
  if (!cache.lotes.has(id)) cache.lotes.set(id, await pedir(`/api/lotes/${encodeURIComponent(id)}`));
  return cache.lotes.get(id);
}

function nivelColor(p) {
  return p >= 90 ? "var(--sube)" : p >= 75 ? "var(--acento)" : p >= 55 ? "var(--aviso)" : "var(--baja)";
}

function origen(l) {
  if (l.origen.todo_ejemplo) return `<span class="pastilla ejemplo" title="Todos los datos de este lote son de ejemplo">Lote de ejemplo</span>`;
  return `<span class="pastilla real" title="${esc(l.origen.resumen || "")}">Datos satelitales reales</span>`;
}

function filaMercado(l) {
  const b = l.bono;
  const p = l.productor;
  return `<div class="fila-mercado" data-lote="${l.id}" role="link" tabindex="0">
    <div class="activo-nombre">
      <div class="icono-cultivo ${claseCultivo(l.cultivo)}">${sigla[l.cultivo] || "AG"}</div>
      <div style="min-width:0"><strong>${esc(l.ticker)}</strong><small>${esc(l.nombre)} · ${esc(l.lugar)}</small></div>
    </div>
    <div class="precio-celda"><strong class="num ${tono(l.precio.cambio_24h_pct)}">${numero(l.precio.ultimo)}</strong>
      <small class="tenue" style="display:block;font-size:12px">${esc(l.cultivo)} · ${numero(l.hectareas, l.hectareas % 1 ? 1 : 0)} ha</small></div>
    <div class="num ${tono(l.precio.cambio_24h_pct)}">${signo(l.precio.cambio_24h_pct)} %</div>
    <div><canvas class="chispa" data-chispa="${l.id}" style="width:130px;height:38px;display:block"></canvas></div>
    <div><strong class="num sube">${signo(b.rentabilidad_lote_pct, 1)} %</strong><small class="muy-tenue" style="display:block;font-size:12px">cosecha en ${l.dias_a_cosecha} días</small></div>
    <div class="opcional"><span class="num">${numero(b.piso)}</span> <span class="muy-tenue">→</span> <span class="num">${numero(b.esperado)}</span>
      <small class="muy-tenue" style="display:block;font-size:12px">cupón ${b.cupon_anual_pct} % anual</small></div>
    <div class="opcional"><span class="reputacion"><i style="background:${nivelColor(p.puntaje)}"></i>${p.puntaje} · ${esc(p.nivel)}</span>
      <small class="muy-tenue" style="display:block;font-size:12px">${p.manchas ? `${p.manchas} marca en su historial` : "sin marcas"}</small></div>
    <div class="der"><button class="boton primario chico" data-operar="${l.id}">Ver lote</button></div>
  </div>`;
}

function marcarRuta(nombre) {
  document.querySelectorAll(".nav a").forEach((a) => a.classList.toggle("activo", a.dataset.ruta === nombre));
}

function cerrarGrafico() {
  if (grafico) grafico.destruir();
  grafico = null;
}

async function mostrarMercado() {
  marcarRuta("mercado");
  const { lotes } = await lista();
  const capital = lotes.reduce((s, l) => s + l.bono.capital_us, 0);
  const pisoMedio = lotes.reduce((s, l) => s + l.bono.cupon_periodo_pct, 0) / lotes.length;
  vista.innerHTML = `
    <section class="portada">
      <div>
        <h1>Cada lote es un token.<br><em>Si el lote pierde, el productor responde.</em></h1>
        <p>Seguí la rentabilidad y la trazabilidad de cada lote con datos de satélite, clima y mercado. Invertís con un bono: tenés un piso garantizado y cobrás una parte de lo que el lote gane por encima.</p>
      </div>
      <div class="cifras">
        <div class="cifra"><span>Lotes listados</span><strong class="num">${lotes.length}</strong></div>
        <div class="cifra"><span>Capital a financiar</span><strong class="num">${usd(capital / 1000, 0)} mil</strong></div>
        <div class="cifra"><span>Piso medio garantizado</span><strong class="num sube">+${numero(pisoMedio, 1)} %</strong></div>
      </div>
    </section>
    <div class="titulo-seccion"><h2>Mercado de lotes</h2><span class="muy-tenue" style="font-size:12px">Valor del token: base 100 al valor nominal del bono</span></div>
    <div class="mercado">
      <div class="fila-mercado cabeza"><div>Lote</div><div>Valor del token</div><div>24 h</div><div>Últimos 45 días</div>
        <div>Rentabilidad esperada</div><div class="opcional">Bono: piso → esperado</div><div class="opcional">Productor</div><div></div></div>
      ${lotes.map(filaMercado).join("")}
    </div>
    ${bloqueComparacion()}
    <p class="pie">Los valores del token se calculan cada día a partir del precio del grano, la lluvia, el índice verde satelital y el avance de la campaña de cada lote. El lote de Casilda usa datos satelitales abiertos reales para el lote, la siembra, el verdor, la lluvia y el suelo; el rinde, los costos y el resto son de ejemplo. Los lotes de Rosario y Tandil, los bonos y los productores son de ejemplo. Esta versión es una demostración y no opera dinero real.</p>`;
  lotes.forEach((l) => chispa(vista.querySelector(`[data-chispa="${l.id}"]`), l.precio.chispa));
  vista.querySelectorAll("[data-lote]").forEach((fila) => {
    const ir = () => (location.hash = `#/lote/${fila.dataset.lote}`);
    fila.addEventListener("click", ir);
    fila.addEventListener("keydown", (e) => e.key === "Enter" && ir());
  });
  jota.contexto(null, lotes);
}

function bloqueComparacion() {
  return `
    <div class="titulo-seccion"><h2>Por qué un bono y no un certificado de participación</h2></div>
    <div class="comparacion">
      <div class="tarjeta">
        <h3>Certificado de participación (CP)</h3>
        <div class="sub">El inversor es socio del resultado</div>
        <ul class="lista-puntos">
          <li>Si el lote gana, el inversor gana en proporción.</li>
          <li>Si el lote pierde por sequía, granizo o mal manejo, el inversor pierde con él.</li>
          <li>El riesgo del clima y de la gestión pasa al inversor; el productor queda cubierto.</li>
          <li>No hay consecuencias visibles para el productor que no cumple.</li>
        </ul>
      </div>
      <div class="tarjeta destacada">
        <h3>Bono secinvestor</h3>
        <div class="sub">El productor se obliga con el inversor</div>
        <ul class="lista-puntos">
          <li>Piso garantizado: el cupón se paga aunque el lote rinda menos.</li>
          <li>Si el lote pierde, el productor responde con seguro, cosecha prendada y fondo de garantía.</li>
          <li>Si el lote gana más que el cupón, el inversor cobra además una parte del excedente.</li>
          <li>Cada incumplimiento queda marcado en el perfil público del productor.</li>
        </ul>
      </div>
    </div>`;
}

async function mostrarBonos() {
  marcarRuta("bonos");
  const { lotes } = await lista();
  const filas = await Promise.all(lotes.map((l) => lote(l.id)));
  vista.innerHTML = `${bloqueComparacion()}
    <div class="titulo-seccion"><h2>Comparativa rápida</h2></div>
    <div class="tarjeta" style="overflow-x:auto"><table class="tabla">
      <thead><tr><th>Característica</th><th>Bono secinvestor (deuda)</th><th>Certificado de participación (CP)</th></tr></thead>
      <tbody>
        <tr><td><strong>Rol del inversor</strong></td><td>Acreedor: le presta al productor</td><td>Copropietario, socio en los resultados</td></tr>
        <tr><td><strong>Retorno</strong></td><td class="sube">Piso fijo (cupón) más una parte del excedente</td><td>Variable: depende del rinde y del precio</td></tr>
        <tr><td><strong>Si hay sequía</strong></td><td class="sube">El productor igual debe pagar, con sus garantías</td><td class="baja">El inversor gana menos o pierde capital</td></tr>
        <tr><td><strong>Plazo</strong></td><td>Fecha de vencimiento definida</td><td>Ligado al ciclo del cultivo o del fideicomiso</td></tr>
        <tr><td><strong>Si el productor no cumple</strong></td><td class="sube">Queda marcado en su perfil público</td><td>Sin consecuencias visibles</td></tr>
      </tbody></table></div>
    <div class="titulo-seccion"><h2>Qué cobrás por cada 100 US$ en cada escenario</h2></div>
    <div class="comparacion" style="grid-template-columns:repeat(auto-fit,minmax(320px,1fr))">
      ${filas.map((l) => `<div class="tarjeta" data-esc="${l.id}"><h3>${esc(l.ticker)} <span class="muy-tenue" style="font-weight:400">· ${esc(l.corto)}</span></h3><div class="sub">Piso garantizado ${numero(l.bono.piso)} US$ · vence el ${fecha(l.bono.vencimiento, true)}</div></div>`).join("")}
    </div>
    <p class="pie">Escenarios de ejemplo calculados con los costos, el precio y el rinde esperado de cada lote.</p>`;
  filas.forEach((l) => {
    const g = {
      tipo: "grupos", titulo: "Certificado de participación frente a bono", unidad: "US$", referencia: 100,
      etiquetas: l.bono.escenarios.map((s) => s.nombre),
      series: [
        { nombre: "Certificado de participación", valores: l.bono.escenarios.map((s) => s.cp), color: "cp" },
        { nombre: "Bono secinvestor", valores: l.bono.escenarios.map((s) => s.bono), color: "bono" },
      ],
    };
    vista.querySelector(`[data-esc="${l.id}"]`).append(miniGrafica(g));
  });
  jota.contexto(null, lotes);
}

function barraActivo(l) {
  const p = l.precio;
  return `<div class="barra-activo">
    <div class="par"><button class="volver" onclick="location.hash='#/'" aria-label="Volver al mercado">←</button>
      <div class="icono-cultivo ${claseCultivo(l.cultivo)}">${sigla[l.cultivo] || "AG"}</div>
      <div><strong>${esc(l.ticker)}</strong><small>${esc(l.nombre)} · ${esc(l.lugar)}</small></div></div>
    <div><div class="precio-grande num ${tono(p.cambio_24h_pct)}">${numero(p.ultimo)}</div><div class="muy-tenue" style="font-size:11px">valor del token</div></div>
    <div class="dato-barra"><span>Cambio 24 h</span><strong class="num ${tono(p.cambio_24h_pct)}">${signo(p.cambio_24h_pct)} %</strong></div>
    <div class="dato-barra"><span>Cambio 7 días</span><strong class="num ${tono(p.cambio_7d_pct)}">${signo(p.cambio_7d_pct)} %</strong></div>
    <div class="dato-barra opcional"><span>Máx 24 h</span><strong class="num">${numero(p.max_24h)}</strong></div>
    <div class="dato-barra opcional"><span>Mín 24 h</span><strong class="num">${numero(p.min_24h)}</strong></div>
    <div class="dato-barra opcional"><span>Volumen 24 h</span><strong class="num">${numero(p.volumen_24h, 0)} tokens</strong></div>
    <div class="dato-barra"><span>Rentabilidad esperada</span><strong class="num sube">${signo(l.bono.rentabilidad_lote_pct, 1)} %</strong></div>
    <div style="margin-left:auto">${origen(l)}</div>
  </div>`;
}

const PESTANAS = [
  ["motivos", "Por qué se mueve"],
  ["escenarios", "Bono vs CP"],
  ["metricas", "Métricas del lote"],
  ["traza", "Trazabilidad"],
  ["productor", "Productor"],
];

function pestanaMotivos(l) {
  const max = Math.max(...l.motivos.map((m) => Math.abs(m.efecto_pct)), 1);
  return `<p class="tenue" style="margin:0 0 14px">Cuánto aportó cada dato al valor del token en los últimos 150 días. Pasá el mouse sobre una vela para ver por qué se movió ese día.</p>
    <div class="motivos">${l.motivos
      .map((m) => {
        const ancho = (Math.abs(m.efecto_pct) / max) * 50;
        const izq = m.efecto_pct >= 0 ? 50 : 50 - ancho;
        return `<div class="motivo"><div><h4>${esc(m.titulo)}</h4><p>${esc(m.detalle)} ${esc(m.porque)}</p></div>
          <div class="barra-centro"><i style="left:${izq}%;width:${ancho}%;background:var(--${tono(m.efecto_pct)})"></i></div>
          <div class="efecto num ${tono(m.efecto_pct)}">${signo(m.efecto_pct, 1)} %</div></div>`;
      })
      .join("")}</div>`;
}

function pestanaEscenarios(l) {
  const b = l.bono;
  return `<p class="tenue" style="margin:0 0 12px">Por cada 100 US$ invertidos al vencimiento (${fecha(b.vencimiento, true)}). Con un CP cobrás lo que rinda el lote; con el bono cobrás al menos el piso de ${numero(b.piso)} US$ y, si el lote rinde más que el cupón, el ${b.participacion_pct} % del excedente.</p>
    <table class="tabla"><thead><tr><th>Escenario</th><th class="der">Lote</th><th class="der">Con CP</th><th class="der">Con el bono</th><th class="der">Pone el productor</th></tr></thead>
    <tbody>${b.escenarios
      .map((s) => `<tr><td>${esc(s.nombre)}</td><td class="der num ${tono(s.rentabilidad_lote_pct)}">${signo(s.rentabilidad_lote_pct, 1)} %</td>
        <td class="der num ${s.cp < 100 ? "baja" : ""}">${numero(s.cp)}</td><td class="der num sube">${numero(s.bono)}</td>
        <td class="der num ${s.cubre_productor ? "aviso" : "muy-tenue"}">${s.cubre_productor ? numero(s.cubre_productor) : "—"}</td></tr>`)
      .join("")}</tbody></table>`;
}

function pestanaMetricas(l) {
  const m = l.monitoreo;
  const c = l.clima;
  const f = l.finanzas;
  const s = l.suelo;
  const bajo = m.zonas.find((z) => z.nombre === "bajo");
  const metricas = [
    ["Índice verde (NDVI)", numero(m.ndvi_actual), m.cambio_ndvi != null ? `${signo(m.cambio_ndvi)} en ${m.dias_entre_imagenes} días` : "", m.cambio_ndvi >= 0 ? "sube" : "baja"],
    ["Zona a revisar", `${numero(m.hectareas_a_revisar, 1)} ha`, `${esc(m.zona_baja || "")}`, ""],
    ["Lluvia 30 días", `${c.lluvia_30_dias_mm} mm`, `normal ${c.lluvia_normal_30_dias_mm} mm (${signo(c.calculos.anomalia_lluvia_pct, 0)} %)`, c.calculos.anomalia_lluvia_pct >= 0 ? "sube" : "baja"],
    ["Pronóstico 7 días", `${c.pronostico_7_dias_mm} mm`, `riesgo de helada ${c.riesgo_helada}`, ""],
    ["Humedad del suelo", `${numero(c.humedad_suelo_pct, 1)} %`, `falta de agua: riesgo ${c.calculos.riesgo_falta_de_agua}`, ""],
    ["Rinde esperado", `${numero(f.rinde_t_ha, 1)} t/ha`, `${numero(f.toneladas, 0)} t en total`, ""],
    ["Rinde de indiferencia", `${numero(f.rinde_de_indiferencia_t_ha, 1)} t/ha`, "por debajo, el lote pierde", ""],
    ["Precio del grano", usd(f.precio_us_t), "por tonelada", ""],
    ["Margen", `${usd(f.margen_us_ha)}/ha`, `${usd(f.margen_total_us)} en total`, f.margen_us_ha >= 0 ? "sube" : "baja"],
    ["Suelo", esc((s.textura || "").split(",")[0]), s.materia_organica_pct ? `materia orgánica ${numero(s.materia_organica_pct, 1)} %` : "", ""],
  ];
  return `<div class="rejilla-metricas">${metricas
    .map(([t, v, sub, cl]) => `<div class="metrica"><span>${t}</span><strong class="num">${v}</strong><small class="${cl}">${sub}</small></div>`)
    .join("")}</div>
    <div class="comparacion" style="margin-top:14px" id="graficas-metricas"></div>
    <p class="aviso-ejemplo">Fuente del monitoreo: ${esc(m.fuente || "—")}${m.fecha ? `, imagen del ${fecha(m.fecha, true)}` : ""}. ${bajo ? `Zona de vigor bajo: ${numero(bajo.hectareas, 1)} ha.` : ""}</p>`;
}

function pestanaTraza(l) {
  const t = l.trazabilidad;
  return `<p class="tenue" style="margin:0 0 6px">${t.calculos.hechos} de ${t.calculos.total} pasos registrados. Próximo: ${esc(t.calculos.proximo || "ninguno")}.</p>
    <div class="pasos">${t.pasos
      .map((p) => `<div class="paso ${p.hecho ? "hecho" : ""}">${esc(p.nombre[0].toUpperCase() + p.nombre.slice(1))}<small>${p.fecha ? fecha(p.fecha) : "pendiente"}</small></div>`)
      .join("")}</div>
    <div class="titulo-seccion" style="margin-top:22px"><h2 style="font-size:14px">Campaña ${esc(l.campana)}</h2><span class="muy-tenue" style="font-size:12px">avance ${l.avance_pct} %</span></div>
    <div class="pasos">${l.etapas
      .map((e) => `<div class="paso ${e.fecha <= cache.lista.hoy ? "hecho" : ""}">${esc(e.nombre[0].toUpperCase() + e.nombre.slice(1))}<small>${fecha(e.fecha)}${e.estimada ? " (est.)" : ""}</small></div>`)
      .join("")}</div>`;
}

function pestanaProductor(l) {
  const p = l.productor;
  return `<div class="medidor"><svg class="aro" id="aro-productor"></svg>
      <div><h3 style="margin:0">${esc(p.nombre)}</h3><div class="tenue">Reputación ${esc(p.nivel.toLowerCase())} · en la plataforma desde ${p.desde}</div>
      <div class="muy-tenue" style="font-size:12px;margin-top:4px">La reputación baja con cada atraso o incumplimiento y queda visible para todos los inversores.</div></div></div>
    <div class="historial">${p.historial
      .map((h) => `<div class="fila ${h.mancha ? "mancha" : ""}"><strong>${esc(h.campana)}</strong>
        <div>${esc(h.texto)}${h.nota ? `<p>${esc(h.nota)}</p>` : ""}</div>
        <span class="num ${h.rinde_pct >= 100 ? "sube" : h.rinde_pct >= 85 ? "" : "aviso"}">${h.rinde_pct} % del rinde</span></div>`)
      .join("")}</div>
    <p class="aviso-ejemplo">El productor y su historial son de ejemplo.</p>`;
}

function columnaLote(l) {
  const b = l.bono;
  return `<div class="tarjeta">
      <h3>${esc(l.nombre)}</h3>
      <div class="sub">${esc(l.lugar)} · ${numero(l.hectareas, l.hectareas % 1 ? 1 : 0)} ha de ${esc(l.cultivo)}</div>
      <div class="lote-mapa"><canvas id="mapa-lote"></canvas></div>
      <div class="escala-ndvi"><span>NDVI ${numero(rangoNdvi(l.monitoreo)[0])}</span><i></i><span>${numero(rangoNdvi(l.monitoreo)[1])}</span></div>
      <div class="zonas-ndvi">${l.monitoreo.zonas
        .map((z) => `<div class="zona ${esc(z.nombre)}"><span>Vigor ${esc(z.nombre)}</span><strong class="num">${numero(z.hectareas, 1)} ha</strong><small>${numero(z.pct, 0)} % · NDVI ${numero(z.ndvi[0])}–${numero(z.ndvi[1])}</small></div>`)
        .join("")}</div>
      <div class="lista-datos">
        <div><span>Etapa</span><strong>${esc(l.etapa || "—")}</strong></div>
        <div><span>Próxima etapa</span><strong>${esc(l.proxima_etapa || "—")}</strong></div>
        <div><span>Cosecha</span><strong>${fecha(l.cosecha, true)} · en ${l.dias_a_cosecha} días</strong></div>
      </div>
      <div style="margin-top:10px"><div class="barra"><i style="width:${l.avance_pct}%"></i></div>
        <div class="muy-tenue" style="font-size:11px;margin-top:4px">Avance de la campaña ${l.avance_pct} %</div></div>
    </div>
    <div class="tarjeta simulador">
      <h3>Tu bono</h3>
      <div class="sub">Cupón garantizado ${b.cupon_anual_pct} % anual · ${b.participacion_pct} % del excedente · vence el ${fecha(b.vencimiento, true)}</div>
      <label for="monto">Cuánto querés invertir</label>
      <div class="monto"><span class="muy-tenue" style="margin-right:8px">US$</span><input id="monto" type="number" min="100" step="100" value="1000" inputmode="numeric"></div>
      <div class="atajos">${[500, 1000, 5000, 10000].map((v) => `<button data-monto="${v}">${numero(v, 0)}</button>`).join("")}</div>
      <div class="resultado-bono" id="resultado-bono"></div>
      <div class="aviso-bono" id="peor-caso"></div>
      <button class="boton primario" style="width:100%" id="suscribir">Suscribir bono</button>
      <div style="margin-top:10px"><div class="barra"><i style="width:${b.suscripto_pct}%;background:var(--sube)"></i></div>
        <div class="muy-tenue" style="font-size:11px;margin-top:4px">${b.suscripto_pct} % suscripto · quedan ${numero(b.tokens_disponibles, 0)} de ${numero(b.tokens, 0)} tokens</div></div>
      <ul class="garantias">${b.garantias.map((g) => `<li>${esc(g)}</li>`).join("")}</ul>
    </div>`;
}

function simular(l) {
  const b = l.bono;
  const peor = b.escenarios[b.escenarios.length - 1];
  const entrada = document.getElementById("monto");
  const salida = document.getElementById("resultado-bono");
  const caso = document.getElementById("peor-caso");
  const calcular = () => {
    const monto = Math.max(0, Number(entrada.value) || 0);
    const tokens = monto / b.valor_nominal;
    salida.innerHTML = `
      <div><span>Tokens</span><strong class="num">${numero(tokens, 2)}</strong></div>
      <div><span>Cobro mínimo garantizado</span><strong class="num">${usd(tokens * b.piso, 2)}</strong></div>
      <div class="fuerte"><span>Cobro esperado hoy</span><strong class="num sube">${usd(tokens * b.esperado, 2)}</strong></div>
      <div><span>Ganancia esperada</span><strong class="num sube">${signo(tokens * (b.esperado - b.valor_nominal), 2)} US$</strong></div>`;
    caso.innerHTML = `<strong>Si hay granizo o helada</strong> (rinde −60 %): con un CP recuperarías <span class="num baja">${usd(tokens * peor.cp, 2)}</span>. Con el bono cobrás <span class="num sube">${usd(tokens * peor.bono, 2)}</span> y la diferencia la pone el productor.`;
  };
  entrada.addEventListener("input", calcular);
  document.querySelectorAll("[data-monto]").forEach((boton) =>
    boton.addEventListener("click", () => {
      entrada.value = boton.dataset.monto;
      calcular();
    }),
  );
  document.getElementById("suscribir").addEventListener("click", () =>
    aviso("Esta versión es una demostración: no se suscriben bonos ni se mueve dinero."),
  );
  calcular();
}

async function mostrarLote(id) {
  marcarRuta("mercado");
  await lista();
  const l = await lote(id);
  vista.innerHTML = `${barraActivo(l)}
    <div class="operacion">
      <div class="columna">
        <div class="grafico">
          <div class="herramientas">
            <div class="grupo" id="periodo"><button data-p="1D" class="activo">1D</button><button data-p="1S">1S</button></div>
            <div class="grupo" id="capas"><button data-c="ma7" class="activo">MA7</button><button data-c="ma25" class="activo">MA25</button><button data-c="eventos" class="activo">Eventos</button></div>
            <div class="leyenda"><span><b style="color:#f0b429">—</b> MA7</span><span><b style="color:#b48cff">—</b> MA25</span><span><b style="color:var(--acento)">●</b> imagen satelital</span><span><b style="color:#c9d3e0">▼</b> etapa</span></div>
          </div>
          <div class="lienzo" id="lienzo"></div>
        </div>
        <div class="pestanas">
          <div class="solapas">${PESTANAS.map(([k, t], i) => `<button data-t="${k}" class="${i ? "" : "activo"}">${t}</button>`).join("")}</div>
          <div class="contenido" id="contenido-pestana"></div>
        </div>
      </div>
      <div class="columna">${columnaLote(l)}</div>
    </div>
    <p class="pie">${esc(l.origen.todo_ejemplo ? "Todos los datos de este lote son de ejemplo." : l.origen.resumen || "")} El bono y el productor son de ejemplo. El valor del token es una simulación calculada con los datos del lote.</p>`;
  cerrarGrafico();
  grafico = new Velas(document.getElementById("lienzo"));
  grafico.datos(l.velas, l.marcadores);
  document.querySelectorAll("#periodo button").forEach((b) =>
    b.addEventListener("click", () => {
      document.querySelectorAll("#periodo button").forEach((x) => x.classList.toggle("activo", x === b));
      grafico.opcion("periodo", b.dataset.p);
    }),
  );
  document.querySelectorAll("#capas button").forEach((b) =>
    b.addEventListener("click", () => {
      b.classList.toggle("activo");
      grafico.opcion(b.dataset.c, b.classList.contains("activo"));
    }),
  );
  const contenido = document.getElementById("contenido-pestana");
  const abrir = (k) => {
    document.querySelectorAll(".solapas button").forEach((x) => x.classList.toggle("activo", x.dataset.t === k));
    if (k === "motivos") contenido.innerHTML = pestanaMotivos(l);
    if (k === "escenarios") {
      contenido.innerHTML = pestanaEscenarios(l);
    }
    if (k === "metricas") {
      contenido.innerHTML = pestanaMetricas(l);
      const caja = document.getElementById("graficas-metricas");
      const lluvia = l.clima.lluvia_mensual_mm || [];
      const t1 = document.createElement("div");
      t1.className = "tarjeta";
      t1.append(miniGrafica({
        tipo: "grupos", titulo: "Lluvia por mes", unidad: "mm", etiquetas: lluvia.map((r) => r[0][0].toUpperCase() + r[0].slice(1)),
        series: [{ nombre: "Llovió", valores: lluvia.map((r) => r[1]), color: "acento" }, { nombre: "Lo normal", valores: lluvia.map((r) => r[2]), color: "neutro" }],
      }));
      const t2 = document.createElement("div");
      t2.className = "tarjeta";
      const precios = l.finanzas.serie_precio_us_t;
      t2.append(miniGrafica({
        tipo: "linea", titulo: `Precio del ${l.cultivo}`, unidad: "US$/t", etiquetas: precios.map((r) => r[0]),
        series: [{ nombre: "Precio", valores: precios.map((r) => r[1]), color: precios[precios.length - 1][1] >= precios[0][1] ? "sube" : "baja" }],
      }));
      caja.append(t1, t2);
    }
    if (k === "traza") contenido.innerHTML = pestanaTraza(l);
    if (k === "productor") {
      contenido.innerHTML = pestanaProductor(l);
      aro(document.getElementById("aro-productor"), l.productor.puntaje);
    }
  };
  document.querySelectorAll(".solapas button").forEach((b) => b.addEventListener("click", () => abrir(b.dataset.t)));
  abrir("motivos");
  mapaLote(document.getElementById("mapa-lote"), l.lote, l.monitoreo);
  simular(l);
  jota.contexto(l, cache.lista.lotes);
}

async function enrutar() {
  const [, ruta, id] = location.hash.replace(/^#/, "").split("/");
  try {
    if (ruta === "lote" && id) await mostrarLote(decodeURIComponent(id));
    else {
      cerrarGrafico();
      if (ruta === "bonos") await mostrarBonos();
      else await mostrarMercado();
    }
    window.scrollTo(0, 0);
  } catch (e) {
    cerrarGrafico();
    vista.innerHTML = `<div class="cargando">No pude cargar los datos: ${esc(e.message)}. <a href="#/" style="color:var(--acento)">Volver al mercado</a></div>`;
  }
}

jota.alAbrirLote = (id) => {
  if (!location.hash.endsWith(`/lote/${id}`)) location.hash = `#/lote/${id}`;
};
window.addEventListener("hashchange", enrutar);
enrutar();
