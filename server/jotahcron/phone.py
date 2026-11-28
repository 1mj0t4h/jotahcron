from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import hmac
import ipaddress
import json
import logging
import secrets
import socket
import subprocess
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs

import uvicorn

from .config import ROOT, Config

log = logging.getLogger(__name__)

HOTSPOT_IP = "192.168.137.1"
PHONE_PORT = 8766
CERT_PORT = 8767
COOKIE = "jotahcron_k"
CERT_DAYS = 800
HOTSPOT_WAIT_S = 20.0
CA_FILE, CERT_FILE, KEY_FILE, SECRETS_FILE = "jotahcron-ca.crt", "server.crt", "server.key", "phone.json"
CERT_PATH = "/jotahcron.crt"
REMOTE_PATHS = frozenset({"/", "/index.html", "/api/config", "/api/avatars", "/api/visuals", "/apple-touch-icon.png"})
REMOTE_PREFIXES = ("/css/", "/js/", "/vendor/", "/avatars/", "/characters/", "/visuals/")
PASSWORD_ALPHABET = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class PhoneError(Exception):
    pass


def is_remote(host: str | None) -> bool:
    if not host:
        return False
    try:
        return not ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _same(given: str, key: str | None) -> bool:
    return bool(given) and bool(key) and hmac.compare_digest(given.encode(), key.encode())


def _cookie(scope: dict, name: str) -> str:
    for header, value in scope.get("headers") or []:
        if header == b"cookie":
            for part in value.decode("latin-1").split(";"):
                key, _, val = part.strip().partition("=")
                if key == name:
                    return val
    return ""


def _allowed(scope: dict, query: dict) -> bool:
    path = scope.get("path") or ""
    if ".." in path:
        return False
    if scope["type"] == "websocket":
        return path == "/ws" and (query.get("role") or [""])[0] == "device"
    if scope.get("method") not in ("GET", "HEAD"):
        return False
    return path in REMOTE_PATHS or (path.startswith(REMOTE_PREFIXES) and "/panel" not in path)


class RemoteGuard:

    def __init__(self, app: Any, key: Callable[[], str | None]):
        self.app = app
        self.key = key

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if (scope["type"] not in ("http", "websocket") or scope.get("jotahcron.viewer") is True
                or not is_remote((scope.get("client") or (None,))[0])):
            await self.app(scope, receive, send)
            return
        key = self.key()
        query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        given = (query.get("k") or [""])[0]
        cookie = _cookie(scope, COOKIE)
        if not (_same(given, key) or _same(cookie, key)) or not _allowed(scope, query):
            await _refuse(scope, receive, send)
            return
        if scope["type"] == "http" and _same(given, key) and not _same(cookie, key):
            send = _with_cookie(send, key or "")
        await self.app(scope, receive, send)


async def _refuse(scope: dict, receive: Callable, send: Callable) -> None:
    if scope["type"] == "websocket":
        await receive()
        await send({"type": "websocket.close", "code": 1008})
        return
    body = json.dumps({"error": "Solo desde esta PC, o desde el teléfono con su clave (tecla T)."},
                      ensure_ascii=False).encode()
    await send({"type": "http.response.start", "status": 403,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                            (b"cache-control", b"no-store")]})
    await send({"type": "http.response.body", "body": body})


def _with_cookie(send: Callable, key: str) -> Callable:
    cookie = f"{COOKIE}={key}; Path=/; Max-Age=31536000; HttpOnly; Secure; SameSite=Strict".encode()

    async def wrapped(message: dict) -> None:
        if message["type"] == "http.response.start":
            message = {**message, "headers": [*message.get("headers", []), (b"set-cookie", cookie)]}
        await send(message)

    return wrapped


def ensure_certificates(folder: Path, ip: str = HOTSPOT_IP) -> bool:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    address = ipaddress.ip_address(ip)
    cert_path, key_path, ca_path = folder / CERT_FILE, folder / KEY_FILE, folder / CA_FILE
    if cert_path.is_file() and key_path.is_file() and ca_path.is_file():
        try:
            cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
            names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            fresh = cert.not_valid_after_utc - dt.timedelta(days=30) > dt.datetime.now(dt.timezone.utc)
            if fresh and address in names.get_values_for_type(x509.IPAddress):
                return False
        except Exception:
            log.warning("the phone certificate is unreadable: making a new one", exc_info=True)

    folder.mkdir(parents=True, exist_ok=True)
    start = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)
    end = start + dt.timedelta(days=CERT_DAYS)
    usage = dict(content_commitment=False, data_encipherment=False, key_agreement=False, encipher_only=False,
                 decipher_only=False)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "jotahcron (solo esta PC)"),
                         x509.NameAttribute(NameOID.ORGANIZATION_NAME, "jotahcron")])
    constraints = x509.NameConstraints(
        permitted_subtrees=[x509.IPAddress(ipaddress.ip_network(f"{address}/{address.max_prefixlen}")),
                            x509.DNSName("invalid")],
        excluded_subtrees=None)
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(start).not_valid_after(end + dt.timedelta(days=1))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=False, key_encipherment=False, key_cert_sign=True,
                                       crl_sign=True, **usage), critical=True)
          .add_extension(constraints, critical=False)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .sign(ca_key, hashes.SHA256()))
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "jotahcron telefono")]))
            .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(start).not_valid_after(end)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(address)]), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=True, key_cert_sign=False,
                                         crl_sign=False, **usage), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    del ca_key

    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    log.info("made a new phone certificate for %s", ip)
    return True


def load_secrets(folder: Path) -> dict:
    path = folder / SECRETS_FILE
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        if all(isinstance(found.get(k), str) and found[k] for k in ("ssid", "password", "key")):
            return found
    except (OSError, ValueError):
        pass
    made = {"ssid": f"jotahcron-{secrets.token_hex(2)}",
            "password": "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(14)),
            "key": secrets.token_urlsafe(24)}
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(made, indent=2), encoding="utf-8")
    return made


def wifi_qr_text(ssid: str, password: str) -> str:
    def escape(value: str) -> str:
        return "".join("\\" + c if c in '\\;,:"' else c for c in value)
    return f"WIFI:T:WPA;S:{escape(ssid)};P:{escape(password)};;"


def qr_data_uri(text: str) -> str:
    import segno
    return segno.make(text, error="m", micro=False).svg_data_uri(scale=4, border=4, dark="#000", light="#fff")


HOTSPOT_ERRORS = {
    "no_connection": "Windows no deja prender el WiFi de la PC sin ninguna conexión. Mira docs/TELEFONO.md, "
                     "«Sin ninguna conexión».",
    "start_failed": "Windows no prendió el WiFi de la PC ({detail}).",
    "wifi_direct_off": "Windows no puede crear el WiFi de la PC: falta su adaptador «Wi-Fi Direct». Reinicia la PC y "
                       "vuelve a apretar T; si sigue, mira docs/TELEFONO.md, «Si Windows no crea el WiFi».",
    "denied": "Sin el permiso de Windows el teléfono no puede entrar: el firewall lo bloquea. Aprieta T otra vez y "
              "acepta el permiso.",
    "firewall_failed": "No se creó la regla del firewall para el teléfono (código {detail}).",
    "bad_args": "Falta el nombre o la contraseña del WiFi de la PC.",
}


class WindowsHotspot:

    def __init__(self, script: Path):
        self.script = script

    def _call(self, *args: str, timeout: float = 90) -> dict:
        result = self._run(*args, timeout=timeout)
        if not result.get("ok") and not result.get("error"):
            template = HOTSPOT_ERRORS.get(str(result.get("code")), "Windows dijo: {detail}")
            result["error"] = template.format(detail=result.get("detail") or "sin detalle")
        return result

    def _run(self, *args: str, timeout: float = 90) -> dict:
        command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                   "-File", str(self.script), *args]
        try:
            done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"ok": False, "error": f"No pude ejecutar {self.script.name}: {exc}"}
        line = next((x for x in reversed(done.stdout.splitlines()) if x.strip().startswith("{")), "")
        try:
            return json.loads(line)
        except ValueError:
            return {"ok": False, "error": (done.stderr or done.stdout or "sin respuesta").strip()[-300:]}

    async def start(self, ssid: str, password: str) -> dict:
        return await asyncio.to_thread(self._call, "-Action", "start", "-Ssid", ssid, "-Passphrase", password)

    async def stop(self) -> dict:
        return await asyncio.to_thread(self._call, "-Action", "stop")

    async def status(self) -> dict:
        return await asyncio.to_thread(self._call, "-Action", "status")

    async def firewall(self, ports: list[int], address: str) -> dict:
        return await asyncio.to_thread(self._call, "-Action", "firewall", "-Ports", ",".join(map(str, ports)),
                                       "-Address", address, timeout=300)

    async def lan_firewall(self, ports: list[int]) -> dict:
        return await asyncio.to_thread(self._call, "-Action", "lanfirewall", "-Ports", ",".join(map(str, ports)),
                                       timeout=300)


class _Listener(uvicorn.Server):

    @contextlib.contextmanager
    def capture_signals(self):
        yield


async def _run_listener(server: _Listener, sock: socket.socket) -> None:
    try:
        await server.serve(sockets=[sock])
    except SystemExit:
        log.error("the phone listener on %s:%s could not start", server.config.host, server.config.port)
    except Exception:
        log.exception("the phone listener stopped")
    finally:
        sock.close()


def certificate_app(path: Path) -> Callable:

    async def app(scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] == "websocket":
            await receive()
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            return
        if scope.get("method") in ("GET", "HEAD") and scope.get("path") in ("/", CERT_PATH):
            body, status, kind = path.read_bytes(), 200, b"application/x-x509-ca-cert"
        else:
            body, status, kind = "Aquí solo está el certificado de jotahcron.".encode(), 404, b"text/plain; charset=utf-8"
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", kind), (b"content-length", str(len(body)).encode()),
                                (b"cache-control", b"no-store")]})
        await send({"type": "http.response.body", "body": b"" if scope.get("method") == "HEAD" else body})

    return app


async def _wait_for_address(ip: str, timeout: float) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.bind((ip, 0))
            return True
        except OSError:
            if loop.time() >= deadline:
                return False
            await asyncio.sleep(0.5)


class PhoneLink:

    def __init__(self, cfg: Config, app: Any, *, folder: Path | None = None, hotspot: Any = None):
        self.cfg = cfg
        self.app = app
        self.folder = Path(folder) if folder else ROOT / ".phone"
        self.hotspot = hotspot or WindowsHotspot(ROOT / "scripts" / "hotspot.ps1")
        self.state = "off"
        self.error: str | None = None
        self.new_certificate = False
        self._secrets: dict | None = None
        self._servers: list[tuple[_Listener, asyncio.Task]] = []
        self._hotspot_on = False
        self._lock = asyncio.Lock()

    @property
    def address(self) -> str:
        return str(self.cfg.get("phone.address", HOTSPOT_IP) or HOTSPOT_IP)

    @property
    def port(self) -> int:
        return int(self.cfg.get("phone.port", PHONE_PORT) or PHONE_PORT)

    @property
    def cert_port(self) -> int:
        return int(self.cfg.get("phone.cert_port", CERT_PORT) or CERT_PORT)

    def key(self) -> str | None:
        return self._secrets["key"] if self.state == "on" and self._secrets else None

    def view(self) -> dict:
        view: dict[str, Any] = {"state": self.state, "error": self.error}
        if self.state == "on" and self._secrets:
            ssid, password, key = self._secrets["ssid"], self._secrets["password"], self._secrets["key"]
            url = f"https://{self.address}:{self.port}/?k={key}"
            cert_url = f"http://{self.address}:{self.cert_port}{CERT_PATH}"
            view.update(ssid=ssid, password=password, url=url, cert_url=cert_url,
                        new_certificate=self.new_certificate,
                        qr={"wifi": qr_data_uri(wifi_qr_text(ssid, password)), "app": qr_data_uri(url),
                            "cert": qr_data_uri(cert_url)})
        return view

    async def start(self) -> dict:
        async with self._lock:
            if self.state != "on":
                self.state, self.error = "starting", None
                try:
                    await self._start()
                    self.state = "on"
                    log.info("phone mode on: https://%s:%s", self.address, self.port)
                except Exception as exc:
                    self.state = "error"
                    self.error = str(exc) if isinstance(exc, PhoneError) else f"No pude preparar el teléfono: {exc}"
                    log.warning("phone mode could not start: %s", self.error,
                                exc_info=not isinstance(exc, PhoneError))
                    await self._close_servers()
                    await self._stop_hotspot()
        return self.view()

    async def _start(self) -> None:
        self._secrets = await asyncio.to_thread(load_secrets, self.folder)
        self.new_certificate |= await asyncio.to_thread(ensure_certificates, self.folder, self.address)
        result = await self.hotspot.start(self._secrets["ssid"], self._secrets["password"])
        if not result.get("ok"):
            raise PhoneError(result.get("error") or "Windows no prendió el WiFi de la PC.")
        self._hotspot_on = True
        if not await _wait_for_address(self.address, HOTSPOT_WAIT_S):
            raise PhoneError("Windows dijo que prendió el WiFi de la PC, pero el WiFi no apareció. Suele ser el driver "
                             "de la tarjeta WiFi: mira docs/TELEFONO.md, «Si Windows no crea el WiFi», y vuelve a "
                             "apretar T.")
        result = await self.hotspot.firewall([self.port, self.cert_port], self.address)
        if not result.get("ok"):
            raise PhoneError(result.get("error") or "No pude abrir el firewall para el teléfono.")
        await self.serve(self.app, self.port, tls=True)
        await self.serve(certificate_app(self.folder / CA_FILE), self.cert_port, tls=False)

    async def serve(self, app: Any, port: int, *, tls: bool) -> int:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind((self.address, port))
        except OSError as exc:
            sock.close()
            raise PhoneError(f"El puerto {port} de {self.address} está ocupado: {exc}") from exc
        bound = sock.getsockname()[1]
        config = uvicorn.Config(app, host=self.address, port=bound, lifespan="off", log_config=None, log_level=None,
                                access_log=False, timeout_graceful_shutdown=2,
                                ssl_certfile=str(self.folder / CERT_FILE) if tls else None,
                                ssl_keyfile=str(self.folder / KEY_FILE) if tls else None)
        server = _Listener(config)
        task = asyncio.create_task(_run_listener(server, sock))
        while not server.started:
            if task.done():
                raise PhoneError(f"No pude abrir el puerto {bound} para el teléfono.")
            await asyncio.sleep(0.05)
        self._servers.append((server, task))
        return bound

    async def stop(self) -> None:
        async with self._lock:
            await self._close_servers()
            await self._stop_hotspot()
            self.state, self.error = "off", None

    async def _stop_hotspot(self) -> None:
        if self._hotspot_on:
            self._hotspot_on = False
            result = await self.hotspot.stop()
            if not result.get("ok"):
                log.warning("could not turn the PC's Wi-Fi off: %s", result.get("error"))

    async def _close_servers(self) -> None:
        servers, self._servers = self._servers, []
        for server, _ in servers:
            server.should_exit = True
        for _, task in servers:
            with contextlib.suppress(Exception, asyncio.CancelledError):
                await asyncio.wait_for(task, 5)
