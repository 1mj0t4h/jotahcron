from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
import socket
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs

import uvicorn

from .config import ROOT, Config
from .phone import (REMOTE_PATHS, REMOTE_PREFIXES, WindowsHotspot, _cookie, _Listener, _refuse, _run_listener,
                    _same, qr_data_uri)

log = logging.getLogger(__name__)

VIEWER_PORT = 8768
VIEWER_SCOPE = "jotahcron.viewer"
COOKIE = "jotahcron_v"
KEY_FILE = "viewer.json"


class ViewerError(Exception):
    pass


def lan_address() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
            ip = probe.getsockname()[0]
    except OSError:
        return None
    return None if not ip or ip.startswith("127.") or ip == "0.0.0.0" else ip


def _viewer_allowed(scope: dict, query: dict) -> bool:
    path = scope.get("path") or ""
    if ".." in path:
        return False
    if scope["type"] == "websocket":
        return path == "/ws" and (query.get("role") or [""])[0] == "viewer"
    if scope.get("method") not in ("GET", "HEAD"):
        return False
    return path in REMOTE_PATHS or (path.startswith(REMOTE_PREFIXES) and "/panel" not in path)


def _with_cookie(send: Callable, key: str) -> Callable:
    cookie = f"{COOKIE}={key}; Path=/; Max-Age=86400; HttpOnly; SameSite=Strict".encode()

    async def wrapped(message: dict) -> None:
        if message["type"] == "http.response.start":
            message = {**message, "headers": [*message.get("headers", []), (b"set-cookie", cookie)]}
        await send(message)

    return wrapped


class ViewerGuard:

    def __init__(self, app: Any, key: Callable[[], str | None]):
        self.app = app
        self.key = key

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        key = self.key()
        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        given = (query.get("k") or [""])[0]
        cookie = _cookie(scope, COOKIE)
        if not (_same(given, key) or _same(cookie, key)) or not _viewer_allowed(scope, query):
            await _refuse(scope, receive, send)
            return
        if scope["type"] == "http" and _same(given, key) and not _same(cookie, key):
            send = _with_cookie(send, key or "")
        await self.app({**scope, VIEWER_SCOPE: True}, receive, send)


class ViewerLink:

    def __init__(self, cfg: Config, app: Any, *, hotspot: Any = None, address: Callable[[], str | None] = lan_address,
                 folder: Path | None = None):
        self.cfg = cfg
        self.folder = Path(folder) if folder else None
        self.app = app
        self.hotspot = hotspot or WindowsHotspot(ROOT / "scripts" / "hotspot.ps1")
        self.find_address = address
        self.state = "off"
        self.error: str | None = None
        self.address: str | None = None
        self._key: str | None = None
        self._servers: list[tuple[_Listener, asyncio.Task]] = []
        self._lock = asyncio.Lock()

    @property
    def port(self) -> int:
        return int(self.cfg.get("viewer.port", VIEWER_PORT) or VIEWER_PORT)

    def key(self) -> str | None:
        return self._key if self.state == "on" else None

    def view(self) -> dict:
        view: dict[str, Any] = {"state": self.state, "error": self.error}
        if self.state == "on" and self._key and self.address:
            url = f"http://{self.address}:{self.port}/?viewer&k={self._key}"
            view.update(url=url, qr=qr_data_uri(url))
        return view

    async def start(self) -> dict:
        async with self._lock:
            if self.state != "on":
                self.state, self.error = "starting", None
                try:
                    await self._start()
                    self.state = "on"
                    log.info("viewers can join on http://%s:%s", self.address, self.port)
                except Exception as exc:
                    self.state = "error"
                    self.error = str(exc) if isinstance(exc, ViewerError) else f"No pude preparar el QR: {exc}"
                    log.warning("viewer mode could not start: %s", self.error,
                                exc_info=not isinstance(exc, ViewerError))
                    await self._close_servers()
        return self.view()

    async def _start(self) -> None:
        address = str(self.cfg.get("viewer.address", "") or "") or await asyncio.to_thread(self.find_address)
        if not address:
            raise ViewerError("La PC no está conectada a ninguna red: conéctala al mismo WiFi que los teléfonos.")
        self.address = address
        self._key = self._key or await asyncio.to_thread(self._saved_key)
        result = await self.hotspot.lan_firewall([self.port])
        if not result.get("ok"):
            raise ViewerError(result.get("error") or "No pude abrir el firewall para los que miran.")
        await self._serve(ViewerGuard(self.app, self.key), address, self.port)

    def _saved_key(self) -> str:
        path = self.folder / KEY_FILE if self.folder is not None else None
        if path is not None:
            try:
                key = json.loads(path.read_text(encoding="utf-8")).get("key")
                if isinstance(key, str) and len(key) >= 12:
                    return key
            except (OSError, ValueError, AttributeError):
                pass
        key = secrets.token_urlsafe(9)
        if path is not None:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"key": key}), encoding="utf-8")
            except OSError as exc:
                log.warning("could not keep the viewer key: %s", exc)
        return key

    async def _serve(self, app: Any, address: str, port: int) -> int:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind((address, port))
        except OSError as exc:
            sock.close()
            raise ViewerError(f"El puerto {port} de {address} está ocupado: {exc}") from exc
        bound = sock.getsockname()[1]
        config = uvicorn.Config(app, host=address, port=bound, lifespan="off", log_config=None, log_level=None,
                                access_log=False, timeout_graceful_shutdown=2)
        server = _Listener(config)
        task = asyncio.create_task(_run_listener(server, sock))
        while not server.started:
            if task.done():
                raise ViewerError(f"No pude abrir el puerto {bound} para los que miran.")
            await asyncio.sleep(0.05)
        self._servers.append((server, task))
        return bound

    async def stop(self) -> None:
        async with self._lock:
            await self._close_servers()
            self.state, self.error, self._key = "off", None, None

    async def _close_servers(self) -> None:
        servers, self._servers = self._servers, []
        for server, _ in servers:
            server.should_exit = True
        for _, task in servers:
            with contextlib.suppress(Exception, asyncio.CancelledError):
                await asyncio.wait_for(task, 5)
