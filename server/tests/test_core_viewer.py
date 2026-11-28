import json
import socket

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fakes import FakeLLM, FakeMemory, FakeSTT, FakeTTS, make_config
from jotahcron import viewer
from jotahcron.app import create_app

PHONE = ("192.168.1.40", 50000)


class FakeFirewall:
    def __init__(self, ok=True, error=None):
        self.ok, self.error = ok, error
        self.calls = []

    async def lan_firewall(self, ports):
        self.calls.append(("lan_firewall", tuple(ports)))
        return {"ok": self.ok, "error": self.error}


@pytest.fixture
def app(tmp_path):
    web = tmp_path / "web"
    (web / "js").mkdir(parents=True)
    (web / "index.html").write_text("<!doctype html><title>holo</title>", encoding="utf-8")
    (web / "panel.html").write_text("<!doctype html><title>panel</title>", encoding="utf-8")
    (web / "js" / "app.js").write_text("export const ok = true;", encoding="utf-8")
    return create_app(make_config(), warmup=False, web_dir=web, llm=FakeLLM(), stt=FakeSTT(), tts=FakeTTS(),
                      memory=FakeMemory(), phone_dir=tmp_path / "phone", hotspot=FakeFirewall())


def watcher(app, local, key="v13w"):
    guarded = TestClient(viewer.ViewerGuard(app, lambda: key), base_url="http://192.168.1.10:8768", client=PHONE)
    guarded.portal = local.portal
    return guarded


def read_until(ws, kind):
    while True:
        message = ws.receive()
        if message.get("text") is not None and json.loads(message["text"])["type"] == kind:
            return json.loads(message["text"])


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_a_viewer_needs_the_key_and_reaches_the_hologram_only(app):
    with TestClient(app) as local:
        guarded = watcher(app, local)
        assert guarded.get("/").status_code == 403
        page = guarded.get("/?viewer&k=v13w")
        assert page.status_code == 200 and "holo" in page.text
        assert "jotahcron_v=v13w" in page.headers["set-cookie"] and "Secure" not in page.headers["set-cookie"]
        assert guarded.get("/js/app.js").status_code == 200
        for method, path in [("GET", "/panel"), ("GET", "/api/people"), ("POST", "/api/viewer"),
                             ("PATCH", "/api/config"), ("GET", "/api/phone")]:
            assert guarded.request(method, path).status_code == 403, (method, path)


def test_a_viewer_watches_and_listens_but_nothing_it_sends_is_heard(app):
    rt = app.state.runtime
    with TestClient(app) as local:
        guarded = watcher(app, local)
        for role in ("device", "panel"):
            with pytest.raises(WebSocketDisconnect), guarded.websocket_connect(f"/ws?role={role}&k=v13w"):
                pass
        with pytest.raises(WebSocketDisconnect), guarded.websocket_connect("/ws?role=viewer&k=wrong"):
            pass
        with guarded.websocket_connect("/ws?role=viewer&k=v13w") as seat:
            assert read_until(seat, "hello")["phone"] == {"connected": False}
            assert rt.hub.count("viewer") == 1 and rt.hub.count("device") == 0 and not rt.hub.phone_connected()
            seat.send_text(json.dumps({"type": "text", "text": "hola", "source": "panel"}))
            seat.send_text(json.dumps({"type": "interrupt"}))
            seat.send_text(json.dumps({"type": "set_persona", "id": "marina"}))
            seat.send_text(json.dumps({"type": "utterance", "bytes": 4}))
            seat.send_bytes(b"\0\0\0\0")
            seat.send_text(json.dumps({"type": "ping"}))
            assert read_until(seat, "pong") == {"type": "pong"}
            assert app.state.runtime.session.llm.calls == []
            assert local.get("/api/viewer").json()["watching"] == 1
        assert rt.hub.count("viewer") == 0


async def test_the_voice_reaches_every_viewer_with_its_bytes(app):
    rt = app.state.runtime
    sent = []

    class Seat:
        async def send_text(self, text):
            sent.append(("text", json.loads(text)))

        async def send_bytes(self, data):
            sent.append(("bytes", data))

    rt.hub.add(Seat(), "viewer", viewer=True)
    rt.hub.add(Seat(), "panel")
    await rt.hub.broadcast({"type": "audio", "bytes": 3}, b"abc")
    assert ("bytes", b"abc") in sent and sent.count(("bytes", b"abc")) == 1
    assert {"type": "audio", "bytes": 0} in [m for kind, m in sent if kind == "text"]


async def test_q_opens_a_plain_listener_on_the_lan_with_its_qr():
    port = free_port()
    firewall = FakeFirewall()
    seen = []

    async def app(scope, receive, send):
        seen.append(scope.get(viewer.VIEWER_SCOPE))
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
        await send({"type": "http.response.body", "body": b"ok"})

    link = viewer.ViewerLink(make_config({"viewer": {"port": port}}), app, hotspot=firewall,
                             address=lambda: "127.0.0.1")
    view = await link.start()
    try:
        assert view["state"] == "on" and view["url"] == f"http://127.0.0.1:{port}/?viewer&k={link.key()}"
        assert view["qr"].startswith("data:image/svg+xml") and firewall.calls == [("lan_firewall", (port,))]
        async with httpx.AsyncClient() as client:
            assert (await client.get(f"http://127.0.0.1:{port}/")).status_code == 403
            assert (await client.get(view["url"])).text == "ok"
        assert seen == [True]
        assert (await link.start())["url"] == view["url"]
    finally:
        await link.stop()
    assert link.state == "off" and link.key() is None


async def test_without_a_network_or_the_firewall_the_screen_says_why():
    link = viewer.ViewerLink(make_config(), None, hotspot=FakeFirewall(), address=lambda: None)
    view = await link.start()
    assert view["state"] == "error" and "mismo WiFi" in view["error"] and link.key() is None
    link = viewer.ViewerLink(make_config(), None, hotspot=FakeFirewall(ok=False, error="Windows dijo que no."),
                             address=lambda: "127.0.0.1")
    assert await link.start() == {"state": "error", "error": "Windows dijo que no."}


async def test_the_key_is_kept_so_a_home_screen_icon_keeps_working(tmp_path):
    port = free_port()

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    def link():
        return viewer.ViewerLink(make_config({"viewer": {"port": port}}), app, hotspot=FakeFirewall(),
                                 address=lambda: "127.0.0.1", folder=tmp_path)

    first = link()
    url = (await first.start())["url"]
    await first.stop()
    second = link()
    try:
        assert (await second.start())["url"] == url
    finally:
        await second.stop()


def test_the_home_screen_icon_is_reachable_with_the_key(app):
    with TestClient(app) as local:
        guarded = watcher(app, local)
        assert guarded.get("/apple-touch-icon.png?k=v13w").status_code == 404
