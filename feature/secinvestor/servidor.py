from __future__ import annotations

import argparse
import os
import subprocess
import sys
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import jota
from mercado import ROOT, Market

from jotahcron.config import load_config
from jotahcron.llm import OllamaClient

WEB = HERE / "web"
JOTAHCRON = ROOT


class Turn(BaseModel):
    rol: str = "usuario"
    texto: str = ""


class Question(BaseModel):
    texto: str = Field(min_length=1, max_length=800)
    lote: str | None = None
    historial: list[Turn] = []


class Opening(BaseModel):
    lote: str | None = None


class State:

    def __init__(self, llm: object | None, today: date | None = None, hologram: str | None = None):
        self.llm = llm
        self.hologram = hologram
        self.fixed = today
        self._market: Market | None = None
        self._jota: subprocess.Popen | None = None

    def wake_jota(self) -> bool:
        if not self.hologram or not self.hologram.startswith("http://127.0.0.1:"):
            return False
        if self._jota is not None and self._jota.poll() is None:
            return True
        env = {**os.environ, "PYTHONPATH": str(JOTAHCRON / "server"), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
        extra: dict = {}
        if os.name == "nt":
            info = subprocess.STARTUPINFO()
            info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            info.wShowWindow = 7
            extra = {"creationflags": subprocess.CREATE_NEW_CONSOLE, "startupinfo": info}
        self._jota = subprocess.Popen([sys.executable, "-m", "jotahcron", "--port", self.hologram.rsplit(":", 1)[1]],
                                      cwd=JOTAHCRON, env=env, **extra)
        return True

    def market(self) -> Market:
        today = self.fixed or date.today()
        if self._market is None or self._market.today != today:
            self._market = Market(today)
        return self._market


def create_app(*, llm: object | None = "auto", today: date | None = None, hologram: str | None = "auto") -> FastAPI:
    cfg = load_config(persist=False)
    client = OllamaClient(cfg) if llm == "auto" else llm
    if hologram == "auto":
        hologram = f"http://127.0.0.1:{int(cfg.get('server.port', 8765))}"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        if hasattr(client, "aclose"):
            await client.aclose()

    app = FastAPI(title="secinvestor", docs_url=None, redoc_url=None, lifespan=lifespan)
    state = app.state.secinvestor = State(client, today, hologram)

    @app.get("/api/lotes")
    async def lots() -> dict:
        market = state.market()
        return {"hoy": market.today.isoformat(), "lotes": market.summary()}

    @app.get("/api/lotes/{lot_id}")
    async def lot(lot_id: str) -> dict:
        found = state.market().get(lot_id)
        if found is None:
            raise HTTPException(404, "No existe ese lote.")
        return found.payload()

    @app.post("/api/jota")
    async def ask(body: Question) -> dict:
        history = [t.model_dump() for t in body.historial]
        return await jota.answer(state.market(), state.llm, body.texto, body.lote, history)

    @app.get("/api/holograma")
    async def hologram() -> dict:
        if not state.hologram:
            return {"ok": False, "puerto": None}
        port = int(state.hologram.rsplit(":", 1)[1])
        try:
            async with httpx.AsyncClient(timeout=3) as http:
                ok = (await http.get(f"{state.hologram}/api/status")).status_code == 200
        except httpx.HTTPError:
            ok = False
        waking = False if ok else state.wake_jota()
        return {"ok": ok, "puerto": port, "arrancando": waking}

    @app.post("/api/holograma/abrir")
    async def open_hologram(body: Opening) -> dict:
        found = state.market().get(body.lote) if body.lote else None
        if not state.hologram:
            raise HTTPException(503, "Jota no está configurado.")
        try:
            async with httpx.AsyncClient(timeout=10) as http:
                r = await http.post(f"{state.hologram}/api/vertical/focus",
                                    json={"mode": "agrotech", "lot": found.id if found else None, "greet": True})
        except httpx.HTTPError as exc:
            raise HTTPException(503, "Jota no responde.") from exc
        if r.status_code != 200:
            raise HTTPException(503, "Jota no pudo abrir el lote.")
        return r.json()

    @app.get("/api/estado")
    async def status() -> dict:
        ok = False
        if state.llm is not None and hasattr(state.llm, "version"):
            try:
                ok = bool(await state.llm.version())
            except Exception:
                ok = False
        return {"modelo": ok}

    @app.get("/", include_in_schema=False)
    async def home() -> FileResponse:
        return FileResponse(WEB / "index.html")

    app.mount("/", StaticFiles(directory=WEB), name="web")
    return app


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="secinvestor")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--holograma", default="auto")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    uvicorn.run(create_app(hologram=args.holograma.rstrip("/")), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
