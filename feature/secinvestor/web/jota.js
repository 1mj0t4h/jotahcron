import { miniGrafica, numero, signo } from "./graficas.js";

const SUGERENCIAS_MERCADO = [
  "¿Cuál de los tres lotes conviene más?",
  "¿Qué pasa si hay sequía?",
  "¿Qué productor es más confiable?",
  "¿Cómo se movieron los tokens esta semana?",
];

const sugerenciasLote = (l) => [
  "¿Por qué se mueve el token?",
  "¿Qué pasa con mi plata si el lote pierde?",
  "¿Cómo viene el vigor del cultivo?",
  "Dibujame la lluvia",
  "¿Cuánto gana el lote por hectárea?",
  `¿Es confiable el productor de ${l.corto}?`,
];

export class Jota {
  constructor() {
    this.lote = null;
    this.lotes = [];
    this.historial = [];
    this.saludos = new Set();
    this.ocupado = false;
    this.alAbrirLote = null;
    this.alPulsar = null;
    this.boton = document.createElement("button");
    this.boton.className = "jota-boton";
    this.boton.setAttribute("aria-label", "Abrir a Jota");
    this.boton.innerHTML = `<span class="etiqueta">Hablá con Jota</span><span class="orbe"></span>`;
    this.panel = document.createElement("section");
    this.panel.className = "jota-panel";
    this.panel.setAttribute("aria-label", "Jota");
    this.panel.innerHTML = `
      <div class="jota-cabeza"><span class="orbe chico" id="jota-orbe"></span>
        <div><strong>Jota</strong><small id="jota-mirando">Conoce los tres lotes</small></div>
        <button class="cerrar" aria-label="Cerrar">×</button></div>
      <div class="jota-mensajes" id="jota-mensajes" aria-live="polite"></div>
      <div class="sugerencias" id="jota-sugerencias"></div>
      <form class="jota-entrada" id="jota-form"><input id="jota-texto" autocomplete="off" placeholder="Preguntale a Jota sobre el lote…" maxlength="800"><button type="submit">Enviar</button></form>`;
    document.body.append(this.panel, this.boton);
    this.mensajes = this.panel.querySelector("#jota-mensajes");
    this.sugerencias = this.panel.querySelector("#jota-sugerencias");
    this.entrada = this.panel.querySelector("#jota-texto");
    this.enviarBoton = this.panel.querySelector(".jota-entrada button");
    this.orbe = this.panel.querySelector("#jota-orbe");
    this.boton.addEventListener("click", () => (this.alPulsar && !this.abierto ? this.alPulsar() : this.alternar()));
    this.panel.querySelector(".cerrar").addEventListener("click", () => this.alternar(false));
    this.panel.querySelector("#jota-form").addEventListener("submit", (e) => {
      e.preventDefault();
      this.preguntar(this.entrada.value);
    });
    document.addEventListener("keydown", (e) => e.key === "Escape" && this.abierto && this.alternar(false));
  }

  get abierto() {
    return this.panel.classList.contains("abierto");
  }

  alternar(abrir = !this.abierto) {
    this.panel.classList.toggle("abierto", abrir);
    this.boton.classList.toggle("abierto", abrir);
    if (abrir) {
      this.saludar();
      setTimeout(() => this.entrada.focus(), 120);
    }
  }

  contexto(lote, lotes) {
    this.lote = lote;
    this.lotes = lotes || this.lotes;
    this.panel.querySelector("#jota-mirando").textContent = lote
      ? `Mirando ${lote.ticker} · ${lote.corto}`
      : "Mirando los tres lotes";
    this.entrada.placeholder = lote ? `Preguntá sobre el lote de ${lote.corto}…` : "Preguntá sobre los tres lotes…";
    this.ponerSugerencias();
    if (this.abierto) this.saludar();
  }

  ponerSugerencias() {
    const lista = this.lote ? sugerenciasLote(this.lote) : SUGERENCIAS_MERCADO;
    this.sugerencias.innerHTML = "";
    for (const texto of lista) {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = texto;
      b.addEventListener("click", () => this.preguntar(texto));
      this.sugerencias.append(b);
    }
  }

  saludar() {
    const clave = this.lote ? this.lote.id : "mercado";
    if (this.saludos.has(clave)) return;
    this.saludos.add(clave);
    let texto;
    if (this.lote) {
      const l = this.lote;
      texto = `Estás viendo ${l.ticker}: ${l.cultivo} en ${l.lugar}, en ${l.etapa}. El token vale ${numero(l.precio.ultimo)} y se movió ${signo(l.precio.cambio_7d_pct)} % en 7 días. Preguntame por qué se mueve, qué pasa si el lote pierde o pedime una gráfica.`;
    } else {
      const nombres = this.lotes.map((l) => l.corto);
      const lista = nombres.length > 1 ? `${nombres.slice(0, -1).join(", ")} y ${nombres[nombres.length - 1]}` : nombres[0] || "";
      texto = `Hola, soy Jota. Conozco todo sobre los lotes de ${lista}: su cultivo, el satélite, la lluvia, los números y cada productor. ¿Qué querés saber?`;
    }
    this.burbuja("jota", texto);
  }

  burbuja(rol, texto, extra) {
    const b = document.createElement("div");
    b.className = `burbuja ${rol}`;
    b.textContent = texto;
    if (extra) b.append(extra);
    this.mensajes.append(b);
    this.mensajes.scrollTop = this.mensajes.scrollHeight;
    return b;
  }

  async preguntar(texto) {
    texto = String(texto || "").trim();
    if (!texto || this.ocupado) return;
    if (!this.abierto) this.alternar(true);
    this.entrada.value = "";
    this.sugerencias.classList.add("compacta");
    this.burbuja("usuario", texto);
    this.ocupado = true;
    this.enviarBoton.disabled = true;
    this.orbe.classList.add("pensando");
    this.boton.querySelector(".orbe").classList.add("pensando");
    const espera = document.createElement("div");
    espera.className = "burbuja jota";
    espera.innerHTML = `<span class="escribiendo"><i></i><i></i><i></i></span>`;
    this.mensajes.append(espera);
    this.mensajes.scrollTop = this.mensajes.scrollHeight;
    try {
      const r = await fetch("/api/jota", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ texto, lote: this.lote ? this.lote.id : null, historial: this.historial.slice(-6) }),
      });
      const datos = await r.json();
      if (!r.ok) throw new Error(datos.detail || "No pude responder");
      espera.remove();
      const nota = datos.sin_modelo ? Object.assign(document.createElement("span"), { className: "nota-modelo", textContent: "Respuesta corta: el modelo local no está disponible." }) : null;
      this.burbuja("jota", datos.respuesta, nota);
      if (datos.grafica) {
        const g = document.createElement("div");
        g.className = "burbuja jota grafica-burbuja";
        g.append(miniGrafica(datos.grafica));
        if (datos.lote && (!this.lote || this.lote.id !== datos.lote) && this.alAbrirLote) {
          const ir = document.createElement("button");
          ir.className = "boton chico";
          ir.style.marginTop = "10px";
          const destino = this.lotes.find((l) => l.id === datos.lote);
          ir.textContent = `Abrir el lote de ${destino ? destino.corto : datos.lote}`;
          ir.addEventListener("click", () => this.alAbrirLote(datos.lote));
          g.append(ir);
        }
        this.mensajes.append(g);
        this.mensajes.scrollTop = this.mensajes.scrollHeight;
      }
      this.historial.push({ rol: "usuario", texto }, { rol: "jota", texto: datos.respuesta });
    } catch (e) {
      espera.remove();
      this.burbuja("jota", `Se me cortó la conexión con el servidor (${e.message}). Probá de nuevo en un momento.`);
    } finally {
      this.ocupado = false;
      this.enviarBoton.disabled = false;
      this.orbe.classList.remove("pensando");
      this.boton.querySelector(".orbe").classList.remove("pensando");
    }
  }
}
