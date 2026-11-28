from __future__ import annotations

import asyncio
import itertools
import json
import logging
from typing import Any

log = logging.getLogger(__name__)

ROLES = ("device", "panel")
SEND_TIMEOUT_S = 10.0


class Connection:
    _ids = itertools.count(1)

    def __init__(self, ws: Any, role: str, remote: bool = False):
        self.ws = ws
        self.role = role
        self.id = next(self._ids)
        self.remote = remote
        self.camera = False
        self._send_lock = asyncio.Lock()

    async def send(self, message: dict, payload: bytes | None = None) -> None:
        async with self._send_lock:
            await self.ws.send_text(json.dumps(message, ensure_ascii=False))
            if payload is not None:
                await self.ws.send_bytes(payload)

    def __repr__(self) -> str:
        return f"<Connection {self.id} {self.role}>"


class Hub:
    def __init__(self) -> None:
        self._connections: dict[int, Connection] = {}

    def add(self, ws: Any, role: str, remote: bool = False, *, viewer: bool = False) -> Connection:
        conn = Connection(ws, "viewer" if viewer else (role if role in ROLES else "panel"), remote)
        self._connections[conn.id] = conn
        log.info("connected %r (%s)", conn, self.counts())
        return conn

    def remove(self, conn: Connection) -> None:
        if self._connections.pop(conn.id, None) is not None:
            log.info("disconnected %r (%s)", conn, self.counts())

    def count(self, role: str) -> int:
        return sum(1 for c in self._connections.values() if c.role == role)

    def counts(self) -> dict[str, int]:
        counts = {role: self.count(role) for role in ROLES}
        if self.count("viewer"):
            counts["viewer"] = self.count("viewer")
        return counts

    def cameras(self) -> list[Connection]:
        return [c for c in self._connections.values() if c.role == "device" and c.camera and not c.remote]

    def phone_connected(self) -> bool:
        return any(c.role == "device" and c.remote for c in self._connections.values())

    async def send(self, conn: Connection, message: dict, payload: bytes | None = None) -> bool:
        try:
            await asyncio.wait_for(conn.send(message, payload), SEND_TIMEOUT_S)
            return True
        except Exception as exc:
            log.info("dropping %r: %s", conn, exc or type(exc).__name__)
            self.remove(conn)
            try:
                await conn.ws.close()
            except Exception:
                pass
            return False

    async def broadcast(self, message: dict, payload: bytes | None = None) -> None:
        sends = []
        for conn in list(self._connections.values()):
            if payload is not None and conn.role not in ("device", "viewer"):
                sends.append(self.send(conn, {**message, "bytes": 0}))
            else:
                sends.append(self.send(conn, message, payload))
        if sends:
            await asyncio.gather(*sends)
