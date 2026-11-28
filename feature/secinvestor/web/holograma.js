export class Holograma {
  constructor({ alNoEstar }) {
    this.alNoEstar = alNoEstar;
    this.capa = null;
    this.origen = null;
    this.abriendo = false;
    window.addEventListener("message", (e) => {
      if (this.capa && e.origin === this.origen && e.data && e.data.type === "jotahcron:leave") this.cerrar();
    });
    document.addEventListener("keydown", (e) => {
      if (this.capa && e.key === "Escape") {
        e.preventDefault();
        this.cerrar();
      }
    });
  }

  get abierto() {
    return Boolean(this.capa);
  }

  async abrir(lote) {
    if (this.capa || this.abriendo) return;
    this.abriendo = true;
    try {
      const consultar = () => fetch("/api/holograma").then((r) => r.json()).catch(() => ({ ok: false }));
      let estado = await consultar();
      if (!estado.ok && !estado.arrancando) {
        this.alNoEstar();
        return;
      }
      const capa = document.createElement("div");
      capa.className = "holograma";
      capa.innerHTML = `
        <div class="holograma-espera"><span class="orbe"></span><span>Despertando a Jota…</span></div>
        <iframe title="Jota" allow="microphone; camera; autoplay; fullscreen; screen-wake-lock"></iframe>
        <div class="holograma-ayuda"><span class="orbe chico"></span><span>${lote ? `Jota está mirando el lote de ${lote.corto}.` : "Jota conoce los tres lotes."} Hablale. Para volver al dashboard pulsá <kbd>Esc</kbd> o decí «salir».</span></div>
        <button class="holograma-cerrar" aria-label="Volver al dashboard">Volver al dashboard</button>`;
      const marco = capa.querySelector("iframe");
      capa.querySelector(".holograma-cerrar").addEventListener("click", () => this.cerrar());
      marco.addEventListener("load", () => {
        if (!marco.src.startsWith("http")) return;
        marco.focus();
        setTimeout(() => {
          if (this.capa !== capa) return;
          fetch("/api/holograma/abrir", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ lote: lote ? lote.id : null }),
          }).catch(() => {});
        }, 2500);
        setTimeout(() => capa.classList.add("asentado"), 6000);
      });
      document.body.append(capa);
      document.body.classList.add("con-holograma");
      this.capa = capa;
      requestAnimationFrame(() => capa.classList.add("visible"));
      const limite = Date.now() + 90000;
      while (!estado.ok && this.capa === capa && Date.now() < limite) {
        await new Promise((r) => setTimeout(r, 1500));
        estado = await consultar();
      }
      if (this.capa !== capa) return;
      if (!estado.ok) {
        this.cerrar();
        this.alNoEstar();
        return;
      }
      this.origen = `${location.protocol}//${location.hostname}:${estado.puerto}`;
      marco.addEventListener("load", () => capa.classList.add("listo"), { once: true });
      marco.src = `${this.origen}/?embed`;
    } finally {
      this.abriendo = false;
    }
  }

  cerrar() {
    const capa = this.capa;
    if (!capa) return;
    this.capa = null;
    capa.querySelector("iframe").src = "about:blank";
    capa.classList.remove("visible");
    document.body.classList.remove("con-holograma");
    setTimeout(() => capa.remove(), 250);
  }
}
