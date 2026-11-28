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
      const estado = await fetch("/api/holograma").then((r) => r.json()).catch(() => ({ ok: false }));
      if (!estado.ok) {
        this.alNoEstar();
        return;
      }
      this.origen = `${location.protocol}//${location.hostname}:${estado.puerto}`;
      const capa = document.createElement("div");
      capa.className = "holograma";
      capa.innerHTML = `
        <iframe title="Jota" allow="microphone; camera; autoplay; fullscreen; screen-wake-lock"></iframe>
        <div class="holograma-ayuda"><span class="orbe chico"></span><span>${lote ? `Jota está mirando el lote de ${lote.corto}.` : "Jota conoce los tres lotes."} Hablale. Para volver al dashboard pulsá <kbd>Esc</kbd> o decí «salir».</span></div>
        <button class="holograma-cerrar" aria-label="Volver al dashboard">Volver al dashboard</button>`;
      const marco = capa.querySelector("iframe");
      capa.querySelector(".holograma-cerrar").addEventListener("click", () => this.cerrar());
      marco.addEventListener("load", () => {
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
      marco.src = `${this.origen}/?embed`;
      document.body.append(capa);
      document.body.classList.add("con-holograma");
      this.capa = capa;
      requestAnimationFrame(() => capa.classList.add("visible"));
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
