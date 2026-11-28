import datetime as dt
import ipaddress
import json
import ssl
from pathlib import Path

import httpx
import pytest
from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fakes import FakeLLM, FakeMemory, FakeSTT, FakeTTS, make_config
from jotahcron import phone
from jotahcron.app import create_app

PHONE = ("192.168.137.20", 50000)


class FakeHotspot:
    def __init__(self, ok=True, error=None):
        self.ok, self.error = ok, error
        self.calls = []

    async def start(self, ssid, password):
        self.calls.append(("start", ssid, password))
        return {"ok": self.ok, "error": self.error}

    async def stop(self):
        self.calls.append(("stop",))
        return {"ok": True}

    async def firewall(self, ports, address):
        self.calls.append(("firewall", tuple(ports), address))
        return {"ok": True}


@pytest.fixture
def app(tmp_path):
    web = tmp_path / "web"
    (web / "js" / "app" / "panel").mkdir(parents=True)
    (web / "index.html").write_text("<!doctype html><title>holo</title>", encoding="utf-8")
    (web / "panel.html").write_text("<!doctype html><title>panel</title>", encoding="utf-8")
    (web / "js" / "app.js").write_text("export const ok = true;", encoding="utf-8")
    (web / "js" / "app" / "panel" / "x.js").write_text("export {};", encoding="utf-8")
    return create_app(make_config(), warmup=False, web_dir=web, llm=FakeLLM(), stt=FakeSTT(), tts=FakeTTS(),
                      memory=FakeMemory(), phone_dir=tmp_path / "phone", hotspot=FakeHotspot())


def turn_on(app, key="s3cret"):
    app.state.runtime.phone.key = lambda: key


def read_until(ws, kind):
    while True:
        message = ws.receive()
        if message.get("text") is not None and json.loads(message["text"])["type"] == kind:
            return json.loads(message["text"])


def test_the_certificate_vouches_for_the_hotspot_address_and_nothing_else(tmp_path):
    assert phone.ensure_certificates(tmp_path) is True
    assert sorted(p.name for p in tmp_path.iterdir()) == ["jotahcron-ca.crt", "server.crt", "server.key"]
    ca = x509.load_pem_x509_certificate((tmp_path / "jotahcron-ca.crt").read_bytes())
    cert = x509.load_pem_x509_certificate((tmp_path / "server.crt").read_bytes())
    basic = ca.extensions.get_extension_for_class(x509.BasicConstraints).value
    assert basic.ca is True and basic.path_length == 0
    permitted = ca.extensions.get_extension_for_class(x509.NameConstraints).value.permitted_subtrees
    assert x509.IPAddress(ipaddress.ip_network("192.168.137.1/32")) in permitted
    names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert names.get_values_for_type(x509.IPAddress) == [ipaddress.ip_address("192.168.137.1")]
    assert ExtendedKeyUsageOID.SERVER_AUTH in cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert cert.not_valid_after_utc - cert.not_valid_before_utc <= dt.timedelta(days=825)
    cert.verify_directly_issued_by(ca)

    kept = (tmp_path / "server.crt").read_bytes()
    assert phone.ensure_certificates(tmp_path) is False and (tmp_path / "server.crt").read_bytes() == kept
    assert phone.ensure_certificates(tmp_path, "192.168.137.2") is True


def test_the_wifi_and_the_key_are_made_once(tmp_path):
    made = phone.load_secrets(tmp_path)
    assert made["ssid"].startswith("jotahcron-") and len(made["password"]) >= 8 and len(made["key"]) >= 24
    assert phone.load_secrets(tmp_path) == made
    assert phone.wifi_qr_text("a;b", 'p:"1') == 'WIFI:T:WPA;S:a\\;b;P:p\\:\\"1;;'


def test_only_another_machine_is_remote():
    assert phone.is_remote("192.168.137.20")
    assert not any(phone.is_remote(h) for h in ("127.0.0.1", "::1", "testclient", None))


def test_the_script_codes_become_words(monkeypatch):
    hotspot = phone.WindowsHotspot(Path("hotspot.ps1"))
    monkeypatch.setattr(hotspot, "_run", lambda *a, **k: {"ok": False, "code": "start_failed", "detail": "Algo"})
    assert hotspot._call("-Action", "start")["error"] == "Windows no prendió el WiFi de la PC (Algo)."


def test_a_phone_needs_phone_mode_and_its_key_and_reaches_the_hologram_only(app):
    with TestClient(app, base_url="https://testserver", client=PHONE) as remote:
        assert remote.get("/").status_code == 403
        turn_on(app)
        assert remote.get("/?k=wrong").status_code == 403
        page = remote.get("/?k=s3cret")
        cookie = page.headers["set-cookie"]
        assert page.status_code == 200 and "jotahcron_k=s3cret" in cookie and "HttpOnly" in cookie and "Secure" in cookie
        assert remote.get("/js/app.js").status_code == 200
        assert remote.get("/api/config").status_code == 200
        for method, path in [("PATCH", "/api/config"), ("GET", "/api/people"), ("GET", "/api/status"),
                             ("GET", "/api/people/invitado/history"), ("POST", "/api/chat"), ("GET", "/panel"),
                             ("GET", "/panel.html"), ("GET", "/js/app/panel/x.js"), ("GET", "/api/phone"),
                             ("POST", "/api/phone"), ("GET", "/openapi.json")]:
            assert remote.request(method, path).status_code == 403, (method, path)


def test_this_pc_needs_no_key(app):
    with TestClient(app) as local:
        assert local.get("/api/people").status_code == 200
        assert local.get("/api/phone").json() == {"state": "off", "error": None, "connected": False}


def test_the_phone_socket_needs_the_key_and_the_pc_hears_about_it(app):
    turn_on(app)
    with TestClient(app) as local:
        remote = TestClient(app, base_url="https://testserver", client=PHONE)
        remote.portal = local.portal
        with pytest.raises(WebSocketDisconnect), remote.websocket_connect("/ws?role=device&k=wrong"):
            pass
        with pytest.raises(WebSocketDisconnect), remote.websocket_connect("/ws?role=panel&k=s3cret"):
            pass
        with local.websocket_connect("/ws?role=device") as pc:
            assert read_until(pc, "hello")["phone"] == {"connected": False}
            with remote.websocket_connect("/ws?role=device&k=s3cret") as handset:
                assert read_until(handset, "hello")["phone"] == {"connected": True}
                assert read_until(pc, "phone") == {"type": "phone", "connected": True}
            assert read_until(pc, "phone") == {"type": "phone", "connected": False}


async def test_with_a_phone_connected_only_the_phone_is_heard_and_its_camera_never_opens(app):
    rt = app.state.runtime
    pc = rt.hub.add(object(), "device")
    assert rt.hears(pc)
    handset = rt.hub.add(object(), "device", remote=True)
    assert rt.hub.phone_connected() and rt.hears(handset) and not rt.hears(pc)
    await rt.set_camera(handset, True)
    handset.camera = True
    assert rt.hub.cameras() == []
    rt.hub.remove(handset)
    assert rt.hears(pc) and not rt.hub.phone_connected()


async def test_t_turns_the_pc_wifi_on_and_answers_with_the_qr_codes(tmp_path, monkeypatch):
    hotspot = FakeHotspot()
    link = phone.PhoneLink(make_config(), app=None, folder=tmp_path, hotspot=hotspot)
    served = []

    async def address_ready(ip, timeout):
        return True

    async def serve(app, port, *, tls):
        served.append((port, tls))
        return port

    monkeypatch.setattr(phone, "_wait_for_address", address_ready)
    monkeypatch.setattr(link, "serve", serve)
    view = await link.start()
    assert view["state"] == "on" and view["url"] == f"https://192.168.137.1:8766/?k={link.key()}"
    assert view["cert_url"] == "http://192.168.137.1:8767/jotahcron.crt" and view["new_certificate"] is True
    assert all(view["qr"][k].startswith("data:image/svg+xml") for k in ("wifi", "app", "cert"))
    assert hotspot.calls[0][0] == "start" and hotspot.calls[1] == ("firewall", (8766, 8767), "192.168.137.1")
    assert served == [(8766, True), (8767, False)]
    await link.stop()
    assert link.state == "off" and link.key() is None and hotspot.calls[-1] == ("stop",)


async def test_when_windows_refuses_the_wifi_the_screen_says_why(tmp_path):
    link = phone.PhoneLink(make_config(), app=None, folder=tmp_path,
                           hotspot=FakeHotspot(ok=False, error="Windows dijo que no."))
    assert await link.start() == {"state": "error", "error": "Windows dijo que no."}
    assert link.key() is None


async def test_a_wifi_that_never_shows_up_is_turned_off_again(tmp_path, monkeypatch):
    hotspot = FakeHotspot()

    async def never(ip, timeout):
        return False

    monkeypatch.setattr(phone, "_wait_for_address", never)
    link = phone.PhoneLink(make_config(), app=None, folder=tmp_path, hotspot=hotspot)
    view = await link.start()
    assert view["state"] == "error" and "no apareció" in view["error"] and "TELEFONO.md" in view["error"]
    assert hotspot.calls[-1] == ("stop",) and link.key() is None


async def test_the_https_listener_is_trusted_through_its_own_authority_only(tmp_path):
    link = phone.PhoneLink(make_config({"phone": {"address": "127.0.0.1"}}), app=None, folder=tmp_path,
                           hotspot=FakeHotspot())
    phone.ensure_certificates(tmp_path, "127.0.0.1")

    async def hello(scope, receive, send):
        if scope["type"] == "http":
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"hola"})

    port = await link.serve(hello, 0, tls=True)
    cert_port = await link.serve(phone.certificate_app(tmp_path / phone.CA_FILE), 0, tls=False)
    try:
        trust = ssl.create_default_context(cafile=str(tmp_path / phone.CA_FILE))
        async with httpx.AsyncClient(verify=trust) as http:
            assert (await http.get(f"https://127.0.0.1:{port}/")).text == "hola"
            ca = await http.get(f"http://127.0.0.1:{cert_port}/jotahcron.crt")
            assert ca.headers["content-type"] == "application/x-x509-ca-cert"
            assert ca.content == (tmp_path / phone.CA_FILE).read_bytes()
            assert (await http.get(f"http://127.0.0.1:{cert_port}/otra-cosa")).status_code == 404
        async with httpx.AsyncClient(verify=ssl.create_default_context()) as http:
            with pytest.raises(httpx.ConnectError):
                await http.get(f"https://127.0.0.1:{port}/")
    finally:
        await link.stop()
