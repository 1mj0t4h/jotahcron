const COLORES = {
  sube: "#16c784",
  baja: "#ea3943",
  aviso: "#f0b429",
  acento: "#38bdf8",
  bono: "#38bdf8",
  cp: "#8f9bb0",
  neutro: "#4a5566",
  linea: "#222a35",
  texto: "#e6ebf2",
  texto2: "#9aa5b5",
  texto3: "#6b7686",
  fondo: "#11161d",
};

export const color = (nombre) => COLORES[nombre] || nombre || COLORES.acento;

export const numero = (valor, decimales = 2) =>
  Number(valor).toLocaleString("es-AR", { minimumFractionDigits: decimales, maximumFractionDigits: decimales });

export const signo = (valor, decimales = 2) => `${valor > 0 ? "+" : ""}${numero(valor, decimales)}`;

const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

export const fecha = (iso, larga = false) => {
  const [a, m, d] = iso.split("-").map(Number);
  return larga ? `${d} de ${MESES[m - 1]} de ${a}` : `${d} ${MESES[m - 1]}`;
};

function lienzo(canvas) {
  const caja = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  const w = Math.max(1, Math.round(caja.width));
  const h = Math.max(1, Math.round(caja.height));
  if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
    canvas.width = w * dpr;
    canvas.height = h * dpr;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  return { ctx, w, h };
}

export function chispa(canvas, valores) {
  if (!canvas._observado) {
    canvas._observado = true;
    new ResizeObserver(() => chispa(canvas, canvas._valores)).observe(canvas);
  }
  canvas._valores = valores;
  const { ctx, w, h } = lienzo(canvas);
  if (valores.length < 2) return;
  const min = Math.min(...valores);
  const max = Math.max(...valores);
  const rango = max - min || 1;
  const sube = valores[valores.length - 1] >= valores[0];
  const tono = sube ? COLORES.sube : COLORES.baja;
  const x = (i) => (i / (valores.length - 1)) * (w - 2) + 1;
  const y = (v) => h - 3 - ((v - min) / rango) * (h - 6);
  const grad = ctx.createLinearGradient(0, 0, 0, h);
  grad.addColorStop(0, sube ? "rgba(22,199,132,0.28)" : "rgba(234,57,67,0.28)");
  grad.addColorStop(1, "rgba(0,0,0,0)");
  ctx.beginPath();
  valores.forEach((v, i) => (i ? ctx.lineTo(x(i), y(v)) : ctx.moveTo(x(i), y(v))));
  ctx.lineTo(x(valores.length - 1), h);
  ctx.lineTo(x(0), h);
  ctx.closePath();
  ctx.fillStyle = grad;
  ctx.fill();
  ctx.beginPath();
  valores.forEach((v, i) => (i ? ctx.lineTo(x(i), y(v)) : ctx.moveTo(x(i), y(v))));
  ctx.strokeStyle = tono;
  ctx.lineWidth = 1.6;
  ctx.stroke();
}

export function semanal(velas) {
  const out = [];
  for (let i = 0; i < velas.length; i += 7) {
    const grupo = velas.slice(i, i + 7);
    const motivos = {};
    for (const v of grupo) for (const [k, n] of Object.entries(v.m || {})) motivos[k] = (motivos[k] || 0) + n;
    out.push({
      t: grupo[0].t,
      fin: grupo[grupo.length - 1].t,
      o: grupo[0].o,
      c: grupo[grupo.length - 1].c,
      h: Math.max(...grupo.map((v) => v.h)),
      l: Math.min(...grupo.map((v) => v.l)),
      v: grupo.reduce((s, v) => s + v.v, 0),
      m: motivos,
    });
  }
  return out;
}

const media = (velas, n) =>
  velas.map((_, i) => {
    if (i < n - 1) return null;
    let s = 0;
    for (let k = i - n + 1; k <= i; k++) s += velas[k].c;
    return s / n;
  });

const NOMBRES_MOTIVO = {
  precio: "Precio del grano",
  lluvia: "Lluvia",
  vigor: "Índice verde (NDVI)",
  campana: "Avance de campaña",
  mercado: "Oferta y demanda",
};

export class Velas {
  constructor(contenedor, { alMover } = {}) {
    this.caja = contenedor;
    this.canvas = document.createElement("canvas");
    this.ficha = document.createElement("div");
    this.ficha.className = "ficha-vela num";
    this.globo = document.createElement("div");
    this.globo.className = "motivo-vela";
    contenedor.append(this.canvas, this.ficha, this.globo);
    this.alMover = alMover;
    this.opciones = { ma7: true, ma25: true, eventos: true, periodo: "1D" };
    this.cursor = null;
    this.observador = new ResizeObserver(() => this.dibujar());
    this.observador.observe(contenedor);
    const mover = (e) => {
      const caja = this.canvas.getBoundingClientRect();
      const punto = e.touches ? e.touches[0] : e;
      this.cursor = { x: punto.clientX - caja.left, y: punto.clientY - caja.top };
      this.dibujar();
    };
    this.canvas.addEventListener("mousemove", mover);
    this.canvas.addEventListener("touchstart", mover, { passive: true });
    this.canvas.addEventListener("touchmove", mover, { passive: true });
    this.canvas.addEventListener("mouseleave", () => {
      this.cursor = null;
      this.dibujar();
    });
  }

  datos(velas, marcadores) {
    this.diarias = velas;
    this.marcadores = marcadores || [];
    this.dibujar();
  }

  opcion(nombre, valor) {
    this.opciones[nombre] = valor;
    this.dibujar();
  }

  destruir() {
    this.observador.disconnect();
  }

  dibujar() {
    if (!this.diarias) return;
    const velas = this.opciones.periodo === "1S" ? semanal(this.diarias) : this.diarias;
    const { ctx, w, h } = lienzo(this.canvas);
    const ejeDer = 64;
    const ejeAbajo = 24;
    const arriba = 34;
    const anchoUtil = w - ejeDer;
    const altoVol = Math.max(50, (h - arriba - ejeAbajo) * 0.18);
    const altoPrecio = h - arriba - ejeAbajo - altoVol - 8;
    const paso = anchoUtil / velas.length;
    const cuerpo = Math.max(1, Math.min(14, paso * 0.68));
    const ma7 = media(velas, 7);
    const ma25 = media(velas, 25);
    const valores = velas.flatMap((v) => [v.h, v.l]);
    let min = Math.min(...valores);
    let max = Math.max(...valores);
    const margen = (max - min) * 0.08 || 1;
    min -= margen;
    max += margen;
    const y = (v) => arriba + (1 - (v - min) / (max - min)) * altoPrecio;
    const x = (i) => i * paso + paso / 2;
    const maxVol = Math.max(...velas.map((v) => v.v)) || 1;
    const baseVol = h - ejeAbajo;

    ctx.font = "11px Inter, Segoe UI, system-ui, sans-serif";
    ctx.textBaseline = "middle";
    const lineas = 6;
    for (let k = 0; k <= lineas; k++) {
      const v = min + ((max - min) * k) / lineas;
      const yy = Math.round(y(v)) + 0.5;
      ctx.strokeStyle = "rgba(34,42,53,0.7)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, yy);
      ctx.lineTo(anchoUtil, yy);
      ctx.stroke();
      ctx.fillStyle = COLORES.texto3;
      ctx.fillText(numero(v), anchoUtil + 8, yy);
    }
    const cadaFecha = Math.max(1, Math.round(90 / paso));
    ctx.textAlign = "center";
    velas.forEach((v, i) => {
      if (i % cadaFecha) return;
      const xx = Math.round(x(i)) + 0.5;
      ctx.strokeStyle = "rgba(34,42,53,0.45)";
      ctx.beginPath();
      ctx.moveTo(xx, arriba);
      ctx.lineTo(xx, baseVol);
      ctx.stroke();
      ctx.fillStyle = COLORES.texto3;
      ctx.fillText(fecha(v.t), xx, h - ejeAbajo / 2);
    });
    ctx.textAlign = "left";

    velas.forEach((v, i) => {
      const sube = v.c >= v.o;
      const tono = sube ? COLORES.sube : COLORES.baja;
      const xx = x(i);
      ctx.fillStyle = sube ? "rgba(22,199,132,0.35)" : "rgba(234,57,67,0.35)";
      const altoV = (v.v / maxVol) * altoVol;
      ctx.fillRect(xx - cuerpo / 2, baseVol - altoV, cuerpo, altoV);
      ctx.strokeStyle = tono;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(Math.round(xx) + 0.5, y(v.h));
      ctx.lineTo(Math.round(xx) + 0.5, y(v.l));
      ctx.stroke();
      const y1 = y(Math.max(v.o, v.c));
      const y2 = y(Math.min(v.o, v.c));
      ctx.fillStyle = tono;
      ctx.fillRect(xx - cuerpo / 2, y1, cuerpo, Math.max(1, y2 - y1));
    });

    const trazo = (serie, tono) => {
      ctx.beginPath();
      let empezo = false;
      serie.forEach((v, i) => {
        if (v == null) return;
        if (!empezo) {
          ctx.moveTo(x(i), y(v));
          empezo = true;
        } else ctx.lineTo(x(i), y(v));
      });
      ctx.strokeStyle = tono;
      ctx.lineWidth = 1.3;
      ctx.stroke();
    };
    if (this.opciones.ma7) trazo(ma7, "#f0b429");
    if (this.opciones.ma25) trazo(ma25, "#b48cff");

    const indice = new Map(velas.map((v, i) => [v.t, i]));
    const ubicar = (t) => {
      if (indice.has(t)) return indice.get(t);
      const i = velas.findIndex((v) => (v.fin || v.t) >= t && v.t <= t);
      return i >= 0 ? i : null;
    };
    const eventos = [];
    if (this.opciones.eventos) {
      for (const m of this.marcadores) {
        const i = ubicar(m.t);
        if (i == null) continue;
        eventos.push({ ...m, i });
        const xx = x(i);
        const yy = y(velas[i].h) - 12;
        ctx.fillStyle = m.tipo === "satelite" ? COLORES.acento : "#c9d3e0";
        ctx.beginPath();
        if (m.tipo === "satelite") ctx.arc(xx, yy, 4, 0, Math.PI * 2);
        else {
          ctx.moveTo(xx, yy + 4);
          ctx.lineTo(xx - 4.5, yy - 3.5);
          ctx.lineTo(xx + 4.5, yy - 3.5);
          ctx.closePath();
        }
        ctx.fill();
        ctx.fillStyle = COLORES.texto2;
        ctx.textAlign = "center";
        ctx.fillText(m.texto, Math.min(anchoUtil - 30, Math.max(30, xx)), yy - 11);
        ctx.textAlign = "left";
      }
    }

    const ultima = velas[velas.length - 1];
    const yUlt = Math.round(y(ultima.c)) + 0.5;
    const tonoUlt = ultima.c >= ultima.o ? COLORES.sube : COLORES.baja;
    ctx.setLineDash([3, 3]);
    ctx.strokeStyle = tonoUlt;
    ctx.beginPath();
    ctx.moveTo(0, yUlt);
    ctx.lineTo(anchoUtil, yUlt);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = tonoUlt;
    ctx.fillRect(anchoUtil, yUlt - 9, ejeDer, 18);
    ctx.fillStyle = "#fff";
    ctx.fillText(numero(ultima.c), anchoUtil + 8, yUlt);

    let elegida = velas.length - 1;
    if (this.cursor && this.cursor.x < anchoUtil) {
      elegida = Math.max(0, Math.min(velas.length - 1, Math.floor(this.cursor.x / paso)));
      const xx = Math.round(x(elegida)) + 0.5;
      const yy = Math.round(this.cursor.y) + 0.5;
      ctx.setLineDash([4, 4]);
      ctx.strokeStyle = "rgba(154,165,181,0.55)";
      ctx.beginPath();
      ctx.moveTo(xx, arriba - 10);
      ctx.lineTo(xx, baseVol);
      ctx.moveTo(0, yy);
      ctx.lineTo(anchoUtil, yy);
      ctx.stroke();
      ctx.setLineDash([]);
      if (yy > arriba && yy < arriba + altoPrecio) {
        const v = min + (1 - (yy - arriba) / altoPrecio) * (max - min);
        ctx.fillStyle = "#2b3442";
        ctx.fillRect(anchoUtil, yy - 9, ejeDer, 18);
        ctx.fillStyle = COLORES.texto;
        ctx.fillText(numero(v), anchoUtil + 8, yy);
      }
    }
    const v = velas[elegida];
    const cambio = ((v.c - v.o) / v.o) * 100;
    const tono = v.c >= v.o ? "sube" : "baja";
    this.ficha.innerHTML =
      `<span>${v.fin ? `${fecha(v.t)} – ${fecha(v.fin)}` : fecha(v.t, true)}</span>` +
      `<span>A <b class="${tono}">${numero(v.o)}</b></span><span>Máx <b class="${tono}">${numero(v.h)}</b></span>` +
      `<span>Mín <b class="${tono}">${numero(v.l)}</b></span><span>C <b class="${tono}">${numero(v.c)}</b></span>` +
      `<span class="${tono}">${signo(cambio)} %</span>` +
      (this.opciones.ma7 && ma7[elegida] ? `<span style="color:#f0b429">MA7 ${numero(ma7[elegida])}</span>` : "") +
      (this.opciones.ma25 && ma25[elegida] ? `<span style="color:#b48cff">MA25 ${numero(ma25[elegida])}</span>` : "");

    if (this.cursor && this.cursor.x < anchoUtil && v.m && Object.keys(v.m).length) {
      const filas = Object.entries(v.m)
        .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
        .map(([k, n]) => `<div class="renglon"><span>${NOMBRES_MOTIVO[k] || k}</span><span class="num ${n >= 0 ? "sube" : "baja"}">${signo(n)} %</span></div>`)
        .join("");
      const ev = eventos.filter((e) => e.i === elegida).map((e) => `<div class="evento">${e.tipo === "satelite" ? "Imagen satelital: " : "Etapa: "}${e.texto}</div>`).join("");
      this.globo.innerHTML = `<h4>Por qué se movió ${cambio >= 0 ? "arriba" : "abajo"}</h4>${filas}${ev}`;
      this.globo.style.display = "block";
      const ancho = 250;
      const izq = this.cursor.x + 18 + ancho > anchoUtil ? this.cursor.x - ancho - 18 : this.cursor.x + 18;
      this.globo.style.left = `${Math.max(4, izq)}px`;
      this.globo.style.top = `${Math.min(h - 170, Math.max(36, this.cursor.y - 40))}px`;
    } else {
      this.globo.style.display = "none";
    }
    if (this.alMover) this.alMover(v);
  }
}

const NDVI = [
  [0.1, [166, 59, 42]],
  [0.25, [224, 163, 58]],
  [0.4, [232, 224, 90]],
  [0.55, [124, 196, 90]],
  [0.75, [31, 138, 62]],
];

export function tonoNdvi(v) {
  if (v <= NDVI[0][0]) return `rgb(${NDVI[0][1]})`;
  for (let k = 1; k < NDVI.length; k++) {
    const [v1, c1] = NDVI[k];
    const [v0, c0] = NDVI[k - 1];
    if (v <= v1) {
      const t = (v - v0) / (v1 - v0);
      return `rgb(${c0.map((c, i) => Math.round(c + (c1[i] - c) * t)).join(",")})`;
    }
  }
  return `rgb(${NDVI[NDVI.length - 1][1]})`;
}

export function rangoNdvi(monitoreo) {
  const valores = monitoreo.zonas.flatMap((z) => z.ndvi);
  return [Math.min(...valores), Math.max(...valores)];
}

export function mapaLote(canvas, lote, monitoreo) {
  const [bajo, alto] = rangoNdvi(monitoreo);
  const escala = (v) => 0.12 + ((v - bajo) / (alto - bajo || 1)) * 0.6;
  const dibujar = () => {
    const { ctx, w, h } = lienzo(canvas);
    const proporcion = lote.proporcion || 1;
    const lado = Math.min(w - 30, (h - 30) / proporcion);
    const ancho = lado;
    const alto = lado * proporcion;
    const ox = (w - ancho) / 2;
    const oy = (h - alto) / 2;
    const px = ([cx, cy]) => [ox + cx * ancho, oy + cy * alto];
    ctx.fillStyle = "#0d1218";
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = "rgba(255,255,255,0.03)";
    for (let k = 0; k < w; k += 18) {
      ctx.beginPath();
      ctx.moveTo(k, 0);
      ctx.lineTo(k + h, h);
      ctx.stroke();
    }
    ctx.save();
    ctx.beginPath();
    lote.contorno.forEach((p, i) => (i ? ctx.lineTo(...px(p)) : ctx.moveTo(...px(p))));
    ctx.closePath();
    ctx.clip();
    const g = monitoreo.grilla;
    const cw = ancho / g.columnas;
    const ch = alto / g.filas;
    for (let f = 0; f < g.filas; f++) {
      for (let c = 0; c < g.columnas; c++) {
        let v = g.ndvi[f][c];
        if (v == null) {
          const vecinos = [];
          for (const [df, dc] of [[0, 1], [0, -1], [1, 0], [-1, 0]]) {
            const n = g.ndvi[f + df]?.[c + dc];
            if (n != null) vecinos.push(n);
          }
          v = vecinos.length ? vecinos.reduce((a, b) => a + b, 0) / vecinos.length : monitoreo.ndvi_actual || 0.3;
        }
        ctx.fillStyle = tonoNdvi(escala(v));
        ctx.fillRect(ox + c * cw - 0.5, oy + f * ch - 0.5, cw + 1, ch + 1);
      }
    }
    ctx.restore();
    ctx.beginPath();
    lote.contorno.forEach((p, i) => (i ? ctx.lineTo(...px(p)) : ctx.moveTo(...px(p))));
    ctx.closePath();
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = 1.5;
    ctx.stroke();
    ctx.fillStyle = COLORES.texto2;
    ctx.font = "600 11px Inter, Segoe UI, sans-serif";
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.fillText("N ↑", 8, 8);
  };
  dibujar();
  new ResizeObserver(dibujar).observe(canvas);
}

export function aro(svg, puntaje) {
  const tono = puntaje >= 90 ? COLORES.sube : puntaje >= 75 ? COLORES.acento : puntaje >= 55 ? COLORES.aviso : COLORES.baja;
  const r = 32;
  const largo = 2 * Math.PI * r;
  svg.setAttribute("viewBox", "0 0 76 76");
  svg.innerHTML =
    `<circle cx="38" cy="38" r="${r}" fill="none" stroke="${COLORES.linea}" stroke-width="7"/>` +
    `<circle cx="38" cy="38" r="${r}" fill="none" stroke="${tono}" stroke-width="7" stroke-linecap="round" ` +
    `stroke-dasharray="${(largo * puntaje) / 100} ${largo}" transform="rotate(-90 38 38)"/>` +
    `<text x="38" y="39" text-anchor="middle" dominant-baseline="middle" fill="${COLORES.texto}" font-size="19" font-weight="700">${puntaje}</text>`;
  return tono;
}

const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

function barras(g) {
  const valores = g.series.flatMap((s) => s.valores);
  const grupos = g.series.length;
  const minimo = Math.min(0, ...valores, g.referencia ?? 0);
  const maximo = Math.max(0, ...valores, g.referencia ?? 0);
  const ancho = 360;
  const etiqueta = 128;
  const util = ancho - etiqueta - 52;
  const altoBarra = grupos > 1 ? 9 : 14;
  const alto = altoBarra * grupos + 12;
  const total = g.etiquetas.length * alto + 6;
  const rango = maximo - minimo || 1;
  const x = (v) => etiqueta + ((v - minimo) / rango) * util;
  let svg = `<svg viewBox="0 0 ${ancho} ${total}" role="img" aria-label="${esc(g.titulo)}">`;
  svg += `<line x1="${x(0)}" x2="${x(0)}" y1="0" y2="${total - 4}" stroke="${COLORES.linea}"/>`;
  if (g.referencia != null && g.referencia !== 0) {
    svg += `<line x1="${x(g.referencia)}" x2="${x(g.referencia)}" y1="0" y2="${total - 4}" stroke="${COLORES.texto3}" stroke-dasharray="3 3"/>`;
  }
  g.etiquetas.forEach((et, i) => {
    const y0 = i * alto + 4;
    const texto = et.length > 24 ? `${et.slice(0, 23)}…` : et;
    svg += `<text x="0" y="${y0 + (alto - 8) / 2 + 2}" fill="${COLORES.texto2}" font-size="10.5" dominant-baseline="middle"><title>${esc(et)}</title>${esc(texto)}</text>`;
    g.series.forEach((s, k) => {
      const v = s.valores[i];
      const tono = color((s.colores && s.colores[i]) || s.color || "acento");
      const xa = Math.min(x(0), x(v));
      const largo = Math.max(1.5, Math.abs(x(v) - x(0)));
      const yy = y0 + k * altoBarra;
      svg += `<rect x="${xa}" y="${yy}" width="${largo}" height="${altoBarra - 2}" rx="2" fill="${tono}"/>`;
      const dec = Math.abs(v) >= 10 || Number.isInteger(v) ? 0 : 1;
      const tx = v >= 0 ? xa + largo + 4 : xa - 4;
      svg += `<text x="${tx}" y="${yy + (altoBarra - 2) / 2}" fill="${COLORES.texto}" font-size="10" dominant-baseline="middle" text-anchor="${v >= 0 ? "start" : "end"}">${numero(v, dec)}</text>`;
    });
  });
  return svg + "</svg>";
}

function linea(g) {
  const s = g.series[0];
  const ancho = 360;
  const alto = 150;
  const izq = 40;
  const min = Math.min(...s.valores);
  const max = Math.max(...s.valores);
  const rango = max - min || 1;
  const x = (i) => izq + (i / (s.valores.length - 1)) * (ancho - izq - 6);
  const y = (v) => 8 + (1 - (v - min) / rango) * (alto - 30);
  const tono = color(s.color);
  const puntos = s.valores.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  let svg = `<svg viewBox="0 0 ${ancho} ${alto}" role="img" aria-label="${esc(g.titulo)}">`;
  for (let k = 0; k <= 3; k++) {
    const v = min + (rango * k) / 3;
    svg += `<line x1="${izq}" x2="${ancho}" y1="${y(v)}" y2="${y(v)}" stroke="${COLORES.linea}"/>`;
    svg += `<text x="${izq - 6}" y="${y(v)}" fill="${COLORES.texto3}" font-size="9.5" text-anchor="end" dominant-baseline="middle">${numero(v, rango < 10 ? 1 : 0)}</text>`;
  }
  const cada = Math.ceil(g.etiquetas.length / 5);
  g.etiquetas.forEach((et, i) => {
    if (i % cada) return;
    svg += `<text x="${x(i)}" y="${alto - 4}" fill="${COLORES.texto3}" font-size="9.5" text-anchor="middle">${esc(et)}</text>`;
  });
  svg += `<polygon points="${x(0)},${alto - 22} ${puntos} ${x(s.valores.length - 1)},${alto - 22}" fill="${tono}" opacity="0.12"/>`;
  svg += `<polyline points="${puntos}" fill="none" stroke="${tono}" stroke-width="1.8" stroke-linejoin="round"/>`;
  const ult = s.valores[s.valores.length - 1];
  svg += `<circle cx="${x(s.valores.length - 1)}" cy="${y(ult)}" r="3" fill="${tono}"/>`;
  return svg + "</svg>";
}

function pasos(g) {
  const valores = g.series[0].valores;
  return `<div class="pasos">${g.etiquetas
    .map((et, i) => `<div class="paso ${valores[i] ? "hecho" : ""}">${esc(et)}</div>`)
    .join("")}</div>`;
}

export function miniGrafica(g) {
  const caja = document.createElement("div");
  caja.className = "mini-grafica";
  const cuerpo = g.tipo === "linea" ? linea(g) : g.tipo === "pasos" ? pasos(g) : barras(g);
  const leyenda =
    g.series.length > 1
      ? `<div class="leyenda-mini">${g.series.map((s) => `<span><i style="background:${color(s.color)}"></i>${esc(s.nombre)}</span>`).join("")}</div>`
      : "";
  caja.innerHTML = `<h5>${esc(g.titulo)}${g.unidad ? ` <span class="muy-tenue">· ${esc(g.unidad)}</span>` : ""}</h5>${cuerpo}${leyenda}${g.nota ? `<div class="nota">${esc(g.nota)}</div>` : ""}`;
  return caja;
}
