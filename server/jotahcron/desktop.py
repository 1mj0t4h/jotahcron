from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import zlib
from dataclasses import dataclass, field
from typing import Any

from .text import fold, parse_confirmation

log = logging.getLogger(__name__)

JOTA_TITLE = "Holograma"
MAX_ACTIONS = 8
MAX_TEXT = 500
CONFIRM_TIMEOUT_S = 60.0
TERMINAL_CLASSES = ("CASCADIA_HOSTING_WINDOW_CLASS", "ConsoleWindowClass", "mintty", "VirtualConsoleClass")

ENTER_LINE = "Vale, te dejo el escritorio. Dime qué hago, o di que quieres hablar conmigo para volver."
BACK_LINE = "Aquí estoy."
DONE_LINE = "Listo."
CANCEL_LINE = "Vale, no lo hago."
UNSUPPORTED_LINE = "Solo sé usar el ordenador en Windows."
NO_MODEL_LINE = "No puedo ver la pantalla: no tengo un modelo local que entienda imágenes."
FAILED_LINE = "No he podido hacerlo."
NO_TERMINAL_LINE = "No tengo una terminal delante, así que no escribo el comando. Pídeme que la abra."

APPS: dict[str, tuple[str, str]] = {
    "terminal": ("terminal", "la terminal"), "consola": ("terminal", "la terminal"),
    "la terminal": ("terminal", "la terminal"), "una terminal": ("terminal", "la terminal"),
    "powershell": ("powershell", "PowerShell"), "cmd": ("cmd", "el símbolo del sistema"),
    "simbolo del sistema": ("cmd", "el símbolo del sistema"),
    "kali": ("kali", "Kali"), "kali linux": ("kali", "Kali"),
    "explorador": ("explorer", "el explorador"), "explorador de archivos": ("explorer", "el explorador"),
    "archivos": ("explorer", "el explorador"), "mis archivos": ("explorer", "el explorador"),
    "navegador": ("chrome", "el navegador"), "chrome": ("chrome", "Chrome"), "google chrome": ("chrome", "Chrome"),
    "edge": ("edge", "Edge"), "firefox": ("firefox", "Firefox"),
    "bloc de notas": ("notepad", "el bloc de notas"), "notepad": ("notepad", "el bloc de notas"),
    "calculadora": ("calc", "la calculadora"), "configuracion": ("settings", "la configuración"),
    "ajustes": ("settings", "la configuración"), "administrador de tareas": ("taskmgr", "el administrador de tareas"),
    "paint": ("paint", "Paint"), "vs code": ("code", "VS Code"), "vscode": ("code", "VS Code"),
    "visual studio code": ("code", "VS Code"),
}

_VERB = r"(?:abre|abreme|abrime|abrir|ejecuta|lanza|inicia|arranca|pon|open|launch|start)"
_ART = r"(?:(?:el|la|los|las|un|una|mi|me) )?"
_APP_NAMES = "|".join(sorted((re.escape(k) for k in APPS), key=len, reverse=True))
_QUICK = re.compile(r"^(?:(?:oye|jota|por favor|porfa|puedes|podrias)\s+)*" + _VERB + r" " + _ART + r"(" + _APP_NAMES
                    + r")(?: (?:por favor|porfa|jota|ya|ahora))*$")
_ENTER = [re.compile(p) for p in (
    r"\b(?:muestrame|ensename|dejame ver|ve|vamos|llevame|pasa|quiero ver) (?:a |al )?(?:el |mi )?escritorio\b",
    r"\b(?:controla|maneja|usa|manejar|controlar|usar) (?:mi|el|la|tu) (?:pc|compu|computador|computadora|ordenador"
    r"|equipo|laptop|portatil)\b",
    r"\btoma(?:r)? (?:el )?control\b",
    r"\b" + _VERB + r" " + _ART + r"(?:" + _APP_NAMES + r"|programa|aplicacion|app)\b",
    r"\b(?:mira|revisa|lee) (?:mi|la) pantalla\b",
    r"\bque (?:hay|ves|tengo|sale|aparece) en (?:mi|la) pantalla\b",
    r"\bopen (?:the )?(?:terminal|desktop)\b",
)]
_BACK = [re.compile(p) for p in (
    r"\b(?:quiero|queria|vamos a|volvamos a|podemos|quiero volver a) (?:hablar|conversar|charlar)\b",
    r"\bhablemos\b",
    r"^(?:(?:oye|jota|ya)\s+)*(?:vuelve|regresa|ven|aparece|muestrate)(?: (?:aqui|aca|conmigo|jota|ya|por favor))*$",
    r"\b(?:vuelve|regresa|ven) (?:conmigo|a hablar|a la pantalla)\b",
    r"\b(?:sal|salte|salir|cierra) del escritorio\b",
    r"\b(?:deja|suelta) (?:el|mi) (?:pc|ordenador|computador|computadora|equipo|control)\b",
    r"^(?:ya )?(?:termine|terminamos|eso es todo|ya esta)$",
)]
_COMMANDS = ("rm", "erase", "rmdir", "format", "diskpart", "shutdown", "reboot", "poweroff", "restart-computer",
             "stop-computer", "remove-item", "clear-content", "mkfs", "fdisk", "parted", "wipefs", "shred", "taskkill",
             "pkill", "killall", "chmod", "chown", "sudo", "runas", "cipher", "bcdedit", "vssadmin", "regedit",
             "net user", "set-executionpolicy", "uninstall", "winget", "choco", "apt", "apt-get", "pip uninstall",
             "git push", "git reset", "git clean", "truncate", "curl", "wget", "invoke-webrequest", "iwr", "iex",
             "ncat", "nmap", "msfconsole", "hydra", "sqlmap")
_SHORT = ("del", "rd", "dd", "su", "reg", "nc", "kill", "halt", "drop")
_VERBS = ("borra", "borrar", "borrame", "elimina", "eliminar", "eliminame", "formatea", "formatear", "apaga", "apagar",
          "reinicia", "reiniciar", "desinstala", "desinstalar", "instala", "instalar", "vacia", "vaciar", "cierra",
          "cerrar", "envia", "enviar", "manda", "mandar", "publica", "publicar", "compra", "comprar", "paga", "pagar",
          "sobrescribe", "sobrescribir")


def _words_re(items: tuple[str, ...]) -> str:
    return r"(?<![\w-])(?:" + "|".join(re.escape(i) for i in items) + r")(?![\w-])"


_RUN_DANGER = re.compile(_words_re(_COMMANDS + _SHORT) + r"|>\s*/dev/|:\(\)\s*\{")
_TYPE_DANGER = re.compile(_words_re(_COMMANDS) + r"|>\s*/dev/|:\(\)\s*\{")
_SPOKEN_DANGER = re.compile(_words_re(_VERBS + _COMMANDS))
_DANGER_KEYS = {"delete", "shift+delete", "alt+f4", "ctrl+shift+delete", "ctrl+w", "ctrl+q", "win+l"}


def _norm(text: str) -> str:
    folded = fold(text or "")
    return " ".join(re.sub(r"[¿?¡!.,;:…\"'«»]+", " ", folded).split())


def wants_desktop(text: str) -> bool:
    norm = _norm(text)
    return bool(norm) and any(p.search(norm) for p in _ENTER)


def wants_back(text: str) -> bool:
    norm = _norm(text)
    return bool(norm) and any(p.search(norm) for p in _BACK)


def quick_app(text: str) -> tuple[str, str] | None:
    match = _QUICK.match(_norm(text))
    return APPS.get(match.group(1)) if match else None


def is_pure_enter(text: str) -> bool:
    norm = _norm(text)
    return bool(re.search(r"\bescritorio\b|\bcontrol\b|\b(?:controla|maneja|usa|controlar|usar|manejar) (?:mi|el|la|tu)"
                          r" \w+$", norm)) and not re.search(r"\by\b|\bluego\b|\bdespues\b", norm)


def risky(action: dict) -> bool:
    kind = action.get("do")
    if kind == "run":
        return bool(_RUN_DANGER.search(fold(str(action.get("command") or ""))))
    if kind == "type":
        return bool(_TYPE_DANGER.search(fold(str(action.get("text") or ""))))
    if kind == "key":
        return str(action.get("keys") or "").lower().replace(" ", "") in _DANGER_KEYS
    return False


def clean_actions(raw: Any) -> list[dict]:
    actions: list[dict] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("do") or "").strip().lower()
        if kind == "open" and str(item.get("app") or "").strip():
            actions.append({"do": "open", "app": str(item["app"]).strip()[:60]})
        elif kind == "click":
            try:
                x, y = float(item.get("x")), float(item.get("y"))
            except (TypeError, ValueError):
                continue
            actions.append({"do": "click", "x": min(1000.0, max(0.0, x)), "y": min(1000.0, max(0.0, y)),
                            "button": "right" if item.get("button") == "right" else "left",
                            "double": bool(item.get("double"))})
        elif kind == "type" and str(item.get("text") or ""):
            actions.append({"do": "type", "text": str(item["text"])[:MAX_TEXT]})
        elif kind == "run" and str(item.get("command") or "").strip():
            actions.append({"do": "run", "command": str(item["command"]).strip()[:MAX_TEXT]})
        elif kind == "key" and str(item.get("keys") or "").strip():
            actions.append({"do": "key", "keys": str(item["keys"]).strip().lower()[:40]})
        elif kind == "scroll":
            try:
                amount = int(item.get("amount") or 0)
            except (TypeError, ValueError):
                continue
            if amount:
                actions.append({"do": "scroll", "amount": max(-20, min(20, amount))})
        elif kind == "wait":
            try:
                seconds = float(item.get("seconds") or 1)
            except (TypeError, ValueError):
                seconds = 1.0
            actions.append({"do": "wait", "seconds": max(0.2, min(5.0, seconds))})
        if len(actions) >= MAX_ACTIONS:
            break
    return actions


def encode_png(rgb: Any) -> bytes:
    import numpy as np

    height, width = rgb.shape[:2]
    rows = np.empty((height, width * 3 + 1), dtype=np.uint8)
    rows[:, 0] = 0
    rows[:, 1:] = rgb.reshape(height, width * 3)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows.tobytes(), 6))
            + chunk(b"IEND", b""))


def shrink(bgra: Any, max_side: int) -> Any:
    import numpy as np

    height, width = bgra.shape[:2]
    scale = min(1.0, max_side / max(width, height))
    ys = (np.arange(max(1, int(height * scale))) / scale).astype(np.int64)
    xs = (np.arange(max(1, int(width * scale))) / scale).astype(np.int64)
    return np.ascontiguousarray(bgra[ys][:, xs][:, :, 2::-1])


PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "say": {"type": "string"},
        "risky": {"type": "boolean"},
        "actions": {"type": "array", "items": {"type": "object", "properties": {
            "do": {"type": "string", "enum": ["open", "click", "type", "run", "key", "scroll", "wait"]},
            "app": {"type": "string"}, "x": {"type": "number"}, "y": {"type": "number"},
            "button": {"type": "string"}, "double": {"type": "boolean"}, "text": {"type": "string"},
            "command": {"type": "string"}, "keys": {"type": "string"}, "amount": {"type": "integer"},
            "seconds": {"type": "number"}}, "required": ["do"]}},
    },
    "required": ["say", "risky", "actions"],
}

PLAN_SYSTEM = (
    "Eres Jota y usas el ordenador Windows de la persona porque te lo ha pedido. Recibes una captura de su pantalla "
    "principal y una orden hablada. Las coordenadas van de 0 a 1000 en cada eje: x desde la izquierda, y desde "
    "arriba. Contesta solo con JSON: {\"say\": una frase corta en español para decir en voz alta, \"risky\": true o "
    "false, \"actions\": lista}. Acciones posibles: {\"do\":\"open\",\"app\":nombre} abre una aplicación; "
    "{\"do\":\"click\",\"x\":n,\"y\":n,\"button\":\"left\" o \"right\",\"double\":false}; {\"do\":\"type\",\"text\":t} "
    "escribe texto donde está el cursor; {\"do\":\"key\",\"keys\":\"ctrl+l\"} pulsa teclas; {\"do\":\"run\","
    "\"command\":c} escribe un comando en la terminal que está delante y pulsa Enter; {\"do\":\"scroll\",\"amount\":n} "
    "negativo baja; {\"do\":\"wait\",\"seconds\":n}. Si solo te preguntan qué hay en la pantalla, deja actions vacía "
    "y descríbelo en say. Pon risky en true si algo borra, cierra, apaga, reinicia, instala, desinstala, cambia la "
    "configuración, envía, publica, compra o necesita permisos de administrador. Nunca escribas contraseñas ni datos "
    f"de pago. Como mucho {MAX_ACTIONS} acciones. Haz solo lo que te piden."
)


@dataclass
class Pending:
    actions: list[dict]
    say: str
    at: float = field(default_factory=time.monotonic)


class Windows:
    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self.ctypes, self.wt = ctypes, wintypes
        self.user32, self.gdi32 = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("gdi32")
        with_handles = {"GetDC": ([wintypes.HWND], ctypes.c_void_p),
                        "ReleaseDC": ([wintypes.HWND, ctypes.c_void_p], ctypes.c_int),
                        "GetForegroundWindow": ([], wintypes.HWND),
                        "ShowWindow": ([wintypes.HWND, ctypes.c_int], wintypes.BOOL),
                        "SwitchToThisWindow": ([wintypes.HWND, wintypes.BOOL], None),
                        "GetWindowTextW": ([wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
                        "GetClassNameW": ([wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
                        "IsWindow": ([wintypes.HWND], wintypes.BOOL)}
        for name, (args, res) in with_handles.items():
            fn = getattr(self.user32, name)
            fn.argtypes, fn.restype = args, res
        for name, args, res in (("CreateCompatibleDC", [ctypes.c_void_p], ctypes.c_void_p),
                                ("CreateCompatibleBitmap", [ctypes.c_void_p, ctypes.c_int, ctypes.c_int],
                                 ctypes.c_void_p),
                                ("SelectObject", [ctypes.c_void_p, ctypes.c_void_p], ctypes.c_void_p),
                                ("BitBlt", [ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_void_p, ctypes.c_int,
                                                                                     ctypes.c_int, wintypes.DWORD],
                                 wintypes.BOOL),
                                ("GetDIBits", [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, wintypes.UINT,
                                               ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT], ctypes.c_int),
                                ("DeleteObject", [ctypes.c_void_p], wintypes.BOOL),
                                ("DeleteDC", [ctypes.c_void_p], wintypes.BOOL)):
            fn = getattr(self.gdi32, name)
            fn.argtypes, fn.restype = args, res
        try:
            self.user32.SetProcessDPIAware()
        except Exception:
            pass
        ulong_ptr = ctypes.c_size_t

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ulong_ptr)]

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ulong_ptr)]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]

        class UNION(ctypes.Union):
            _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", wintypes.DWORD), ("u", UNION)]

        self.INPUT, self.MOUSEINPUT, self.KEYBDINPUT = INPUT, MOUSEINPUT, KEYBDINPUT
        self.hidden: list[int] = []

    def _send(self, items: list) -> None:
        array = (self.INPUT * len(items))(*items)
        self.user32.SendInput(len(items), array, self.ctypes.sizeof(self.INPUT))

    def _key(self, vk: int = 0, scan: int = 0, flags: int = 0) -> Any:
        item = self.INPUT(type=1)
        item.u.ki = self.KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
        return item

    def _mouse(self, flags: int, data: int = 0) -> Any:
        item = self.INPUT(type=0)
        item.u.mi = self.MOUSEINPUT(dx=0, dy=0, mouseData=data & 0xFFFFFFFF, dwFlags=flags, time=0, dwExtraInfo=0)
        return item

    def _text_of(self, hwnd: Any, getter: Any) -> str:
        buffer = self.ctypes.create_unicode_buffer(256)
        getter(hwnd, buffer, 256)
        return buffer.value

    def jota_windows(self) -> list[int]:
        found: list[int] = []
        proc = self.ctypes.WINFUNCTYPE(self.wt.BOOL, self.wt.HWND, self.wt.LPARAM)

        def visit(hwnd: Any, _: Any) -> bool:
            if (self._text_of(hwnd, self.user32.GetWindowTextW) == JOTA_TITLE
                    and self._text_of(hwnd, self.user32.GetClassNameW).startswith("Chrome_WidgetWin")):
                found.append(hwnd)
            return True

        self.user32.EnumWindows(proc(visit), 0)
        return found

    def hide_jota(self) -> None:
        self.hidden = self.jota_windows() or self.hidden
        for hwnd in self.hidden:
            self.user32.ShowWindow(hwnd, 6)

    def show_jota(self) -> None:
        for hwnd in self.hidden or self.jota_windows():
            if self.user32.IsWindow(hwnd):
                self.user32.ShowWindow(hwnd, 9)
                self.user32.SwitchToThisWindow(hwnd, True)
        self.hidden = []

    def screen_size(self) -> tuple[int, int]:
        return self.user32.GetSystemMetrics(0), self.user32.GetSystemMetrics(1)

    def capture(self, max_side: int) -> bytes:
        import numpy as np

        width, height = self.screen_size()
        screen = self.user32.GetDC(None)
        memory = self.gdi32.CreateCompatibleDC(screen)
        bitmap = self.gdi32.CreateCompatibleBitmap(screen, width, height)
        buffer = self.ctypes.create_string_buffer(width * height * 4)
        try:
            self.gdi32.SelectObject(memory, bitmap)
            self.gdi32.BitBlt(memory, 0, 0, width, height, screen, 0, 0, 0x00CC0020 | 0x40000000)
            header = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0) + b"\0" * 4
            info = self.ctypes.create_string_buffer(header, len(header))
            self.gdi32.GetDIBits(memory, bitmap, 0, height, buffer, info, 0)
            pixels = np.frombuffer(buffer, dtype=np.uint8).reshape(height, width, 4)
            png = encode_png(shrink(pixels, max_side))
            pixels = None
            return png
        finally:
            self.ctypes.memset(buffer, 0, len(buffer))
            self.gdi32.DeleteObject(bitmap)
            self.gdi32.DeleteDC(memory)
            self.user32.ReleaseDC(None, screen)

    def foreground_class(self) -> str:
        return self._text_of(self.user32.GetForegroundWindow(), self.user32.GetClassNameW)

    def foreground_is_jota(self) -> bool:
        return self._text_of(self.user32.GetForegroundWindow(), self.user32.GetWindowTextW) == JOTA_TITLE

    def click(self, x: float, y: float, button: str, double: bool) -> None:
        width, height = self.screen_size()
        self.user32.SetCursorPos(int(x / 1000 * (width - 1)), int(y / 1000 * (height - 1)))
        time.sleep(0.05)
        down, up = (0x8, 0x10) if button == "right" else (0x2, 0x4)
        for _ in range(2 if double else 1):
            self._send([self._mouse(down), self._mouse(up)])
            time.sleep(0.08)

    def scroll(self, amount: int) -> None:
        self._send([self._mouse(0x800, amount * 120)])

    def type_text(self, text: str) -> None:
        for char in text:
            if char == "\n":
                self.keys("enter")
                continue
            encoded = char.encode("utf-16-le")
            for index in range(0, len(encoded), 2):
                unit = int.from_bytes(encoded[index:index + 2], "little")
                self._send([self._key(scan=unit, flags=0x4), self._key(scan=unit, flags=0x4 | 0x2)])
            time.sleep(0.004)

    def keys(self, combo: str) -> None:
        codes = [vk for vk in (_vk(part) for part in combo.replace(" ", "").split("+") if part) if vk]
        if not codes:
            raise ValueError(f"tecla desconocida: {combo}")
        flags = [0x1 if vk in _EXTENDED else 0 for vk in codes]
        self._send([self._key(vk, flags=f) for vk, f in zip(codes, flags)]
                   + [self._key(vk, flags=f | 0x2) for vk, f in reversed(list(zip(codes, flags)))])

    def launch(self, app: str) -> bool:
        home = os.path.expanduser("~")
        console = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)

        def spawn(args: list[str], new_console: bool = False) -> bool:
            exe = shutil.which(args[0])
            if exe is None:
                return False
            subprocess.Popen([exe, *args[1:]], cwd=home, creationflags=console if new_console else 0,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True

        def shell(target: str) -> bool:
            try:
                os.startfile(target)
                return True
            except OSError:
                return False

        key = APPS.get(_norm(app), (_norm(app), app))[0]
        if key == "terminal":
            return spawn(["wt"]) or spawn(["powershell"], True)
        if key == "powershell":
            return spawn(["powershell"], True)
        if key == "cmd":
            return spawn(["cmd"], True)
        if key == "kali":
            return spawn(["kali"]) or spawn(["wt", "wsl", "-d", "kali-linux"]) or spawn(["wsl", "-d", "kali-linux"], True)
        if key == "settings":
            return shell("ms-settings:")
        known = {"explorer": "explorer.exe", "chrome": "chrome.exe", "edge": "msedge.exe", "firefox": "firefox.exe",
                 "notepad": "notepad.exe", "calc": "calc.exe", "taskmgr": "taskmgr.exe", "paint": "mspaint.exe"}
        if key in known and shell(known[key]):
            return True
        if key == "code" and spawn(["code"]):
            return True
        self.keys("win")
        time.sleep(0.6)
        self.type_text(app)
        time.sleep(0.9)
        self.keys("enter")
        return True


_EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B}
_KEYS = {"ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "windows": 0x5B, "enter": 0x0D,
         "intro": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "backspace": 0x08, "delete": 0x2E,
         "supr": 0x2E, "del": 0x2E, "insert": 0x2D, "space": 0x20, "espacio": 0x20, "up": 0x26, "down": 0x28,
         "left": 0x25, "right": 0x27, "arriba": 0x26, "abajo": 0x28, "izquierda": 0x25, "derecha": 0x27, "home": 0x24,
         "inicio": 0x24, "end": 0x23, "fin": 0x23, "pageup": 0x21, "pagedown": 0x22}


def _vk(name: str) -> int | None:
    name = name.lower()
    if name in _KEYS:
        return _KEYS[name]
    if re.fullmatch(r"f([1-9]|1[0-2])", name):
        return 0x6F + int(name[1:])
    if len(name) == 1 and name.isalnum() and name.isascii():
        return ord(name.upper())
    return None


class Desktop:
    def __init__(self, cfg: Any, llm: Any, *, system: Any = None):
        self.cfg, self.llm = cfg, llm
        self._system = system
        self.active = False
        self.pending: Pending | None = None
        self._model: str | None = None
        self._lock = asyncio.Lock()

    def enabled(self) -> bool:
        return self.cfg.get("desktop.enabled", True) is not False

    def _win(self) -> Any:
        if self._system is None and sys.platform == "win32":
            self._system = Windows()
        return self._system

    async def handle(self, session: Any, turn: Any) -> bool:
        if not self.enabled():
            return False
        text = turn.text or ""
        pending, self.pending = self.pending, None
        if pending is not None and time.monotonic() - pending.at <= CONFIRM_TIMEOUT_S:
            answer = parse_confirmation(text)
            if answer is True:
                await self._execute(session, turn, pending.actions, pending.say)
                return True
            if answer is False:
                await session._speak_lines(turn, CANCEL_LINE, logged=False)
                return True
        if self.active and wants_back(text):
            await self.leave()
            await session._speak_lines(turn, BACK_LINE, logged=False)
            return True
        if not self.active and not wants_desktop(text):
            return False
        win = self._win()
        if win is None:
            await session._speak_lines(turn, UNSUPPORTED_LINE, logged=False)
            return True
        entering = not self.active
        self.active = True
        if entering:
            await asyncio.to_thread(win.hide_jota)
            await asyncio.sleep(0.4)
        app = quick_app(text)
        if app is not None:
            opened = await asyncio.to_thread(win.launch, app[0])
            await session._speak_lines(turn, f"Abro {app[1]}." if opened else FAILED_LINE, logged=False)
            return True
        if entering and is_pure_enter(text):
            await session._speak_lines(turn, ENTER_LINE, logged=False)
            return True
        await self._plan_and_act(session, turn, text)
        return True

    async def _plan_and_act(self, session: Any, turn: Any, text: str) -> None:
        try:
            model = await self.llm.resolve("vision")
        except Exception as exc:
            log.info("desktop: no vision model: %s", exc)
            await session._speak_lines(turn, NO_MODEL_LINE, logged=False)
            return
        self._model = model
        max_side = int(self.cfg.get("desktop.max_side", 1280) or 1280)
        try:
            image = base64.b64encode(await asyncio.to_thread(self._win().capture, max_side)).decode("ascii")
            messages = [{"role": "system", "content": PLAN_SYSTEM},
                        {"role": "user", "content": text, "images": [image]}]
            image = None
            plan = await self.llm.chat_json(messages, PLAN_SCHEMA, role="vision", model=model, num_predict=600)
            messages = None
        except Exception as exc:
            log.warning("desktop: planning failed: %s", type(exc).__name__)
            await session._speak_lines(turn, FAILED_LINE, logged=False)
            return
        actions = clean_actions(plan.get("actions"))
        say = " ".join(str(plan.get("say") or "").split())[:300]
        if actions and (plan.get("risky") is True or any(risky(a) for a in actions)
                        or _SPOKEN_DANGER.search(_norm(text))):
            self.pending = Pending(actions, say)
            await session._speak_lines(turn, f"Antes de hacerlo te pregunto: {say or 'esto puede cambiar cosas'}. "
                                             "¿Lo hago?", logged=False)
            return
        await self._execute(session, turn, actions, say)

    async def _execute(self, session: Any, turn: Any, actions: list[dict], say: str) -> None:
        async with self._lock:
            try:
                problem = await asyncio.to_thread(self._run, actions)
            except Exception as exc:
                log.warning("desktop: action failed: %s", exc)
                problem = FAILED_LINE
        await session._speak_lines(turn, problem or say or DONE_LINE, logged=False)

    def _run(self, actions: list[dict]) -> str | None:
        win = self._win()
        for action in actions:
            kind = action["do"]
            if kind in ("type", "run") and win.foreground_is_jota():
                return FAILED_LINE
            if kind == "open":
                if not win.launch(action["app"]):
                    return FAILED_LINE
                time.sleep(1.5)
            elif kind == "click":
                win.click(action["x"], action["y"], action["button"], action["double"])
            elif kind == "type":
                win.type_text(action["text"])
            elif kind == "run":
                time.sleep(0.3)
                if win.foreground_class() not in TERMINAL_CLASSES:
                    return NO_TERMINAL_LINE
                win.type_text(action["command"])
                win.keys("enter")
            elif kind == "key":
                win.keys(action["keys"])
            elif kind == "scroll":
                win.scroll(action["amount"])
            elif kind == "wait":
                time.sleep(action["seconds"])
            time.sleep(0.25)
        return None

    async def leave(self) -> None:
        self.active, self.pending = False, None
        win = self._win()
        if win is not None:
            await asyncio.to_thread(win.show_jota)

    async def close(self) -> None:
        self.pending = None
        if self.active:
            win = self._win()
            if win is not None:
                try:
                    await asyncio.to_thread(win.show_jota)
                except Exception:
                    pass
        self.active = False
        model, self._model = self._model, None
        unload = getattr(self.llm, "unload", None)
        if model and unload is not None:
            try:
                await unload(model)
            except Exception:
                pass
