import asyncio
import zlib

import numpy as np

from jotahcron import desktop


class FakeWin:
    own_console = None

    def __init__(self):
        self.calls = []

    def hide_jota(self):
        self.calls.append("hide")

    def show_jota(self):
        self.calls.append("show")

    def launch(self, key, name):
        self.calls.append(("launch", key))
        return True

    def foreground(self):
        return 7

    def title_of(self, hwnd):
        return "Windows PowerShell"

    def class_of(self, hwnd):
        return "CASCADIA_HOSTING_WINDOW_CLASS"

    def windows(self):
        return []

    def focus(self, hwnd):
        self.calls.append(("focus", hwnd))

    def click_at(self, x, y, button="left", double=False):
        self.calls.append(("click", x, y))

    def type_text(self, text):
        self.calls.append(("type", text))

    def keys(self, combo):
        self.calls.append(("key", combo))

    def badge(self, dock, look):
        return [{"hwnd": 1, "cx": 50, "cy": 50, "size": 40, "width": 100, "height": 100, "scale": 0.5}]

    def clip(self, hwnd, cx, cy, size):
        self.calls.append("dock" if cx == 50 and size == 40 else "clip")

    def unclip(self):
        pass

    def focus_other(self):
        pass

    def focus_jota(self):
        self.calls.append("show")


class FakeUIA:
    def warm(self):
        pass

    def scan(self, hwnd):
        return [{"n": "Sete", "x": 10, "y": 20, "w": "window"}, {"n": "Kali VM pinned", "x": 1126, "y": 1050,
                                                                 "w": "taskbar"}]


class FakeOverlay:
    def show(self):
        pass

    def hide(self):
        pass

    def close(self):
        pass


class FakeLLM:
    async def resolve(self, role):
        return "gemma4:e4b"

    async def chat_json(self, messages, schema, **kw):
        return {"id": 0}


class FakeSession:
    def __init__(self):
        self.said = []

    async def _speak_lines(self, turn, text, logged):
        self.said.append(text)


class Turn:
    def __init__(self, text):
        self.text = text


class Cfg:
    def get(self, key, default=None):
        return default


def run(d, s, text):
    return asyncio.run(d.handle(s, Turn(text)))


def test_phrases():
    assert desktop.wants_desktop("Jota, abre la terminal")
    assert desktop.wants_desktop("Haz clic en Google Chrome.")
    assert not desktop.wants_desktop("¿qué tal estás?")
    assert desktop.wants_back("quiero hablar contigo")
    assert not desktop.wants_back("vuelve atrás en el navegador")
    assert desktop.parse_command("Abre el bloc de notas y escribe hola, ¿qué tal?") == [
        {"do": "open", "app": "bloc de notas"}, {"do": "wait", "seconds": 1.5}, {"do": "type", "text": "hola, ¿qué tal?"}]
    assert desktop.parse_command("presiona control más c") == [{"do": "key", "keys": "ctrl+c"}]
    assert desktop.parse_command("doble clic en la papelera")[0]["double"]
    assert desktop.parse_command("busca gatos en youtube")[0]["url"] == "https://www.youtube.com/results?search_query=gatos"
    assert desktop.parse_command("entra a mis historias")[0]["url"] == "https://www.instagram.com/"
    assert desktop.wants_desktop("pon youtube") and not desktop.wants_desktop("cuéntame un chiste")
    assert desktop.is_name_only("oye Jota") and not desktop.is_name_only("Jota, ¿qué hora es?")


def test_matching_crosses_languages():
    elements = [{"n": "Três"}, {"n": "Mais"}, {"n": "Igual a"}, {"n": "Google Chrome pinned"}]
    assert desktop.match_element("tres", elements)["n"] == "Três"
    assert desktop.match_element("más", elements)["n"] == "Mais"
    assert desktop.match_element("chrome", elements)["n"] == "Google Chrome pinned"
    assert desktop.match_element("guardar", elements) is None


def test_risk():
    assert desktop.risky({"do": "run", "command": "rm -rf ~/x"})
    assert not desktop.risky({"do": "run", "command": "ls -la"})
    assert not desktop.risky({"do": "type", "text": "el nombre del archivo"})
    assert desktop.risky({"do": "close", "target": ""})


def test_png_roundtrip():
    bgra = np.zeros((20, 40, 4), dtype=np.uint8)
    bgra[..., 2] = 255
    rgb = desktop.shrink(bgra, 10)
    assert rgb.shape == (5, 10, 3) and rgb[0, 0].tolist() == [255, 0, 0]
    png = desktop.encode_png(rgb)
    assert png.startswith(b"\x89PNG") and zlib.decompress(png[png.index(b"IDAT") + 4:-16])[:4] == b"\0\xff\0\0"


def test_flow_hides_acts_confirms_and_returns():
    win, s = FakeWin(), FakeSession()
    d = desktop.Desktop(Cfg(), FakeLLM(), system=win, automation=FakeUIA(), overlay=FakeOverlay())
    assert not run(d, s, "hola")
    assert run(d, s, "abre kali")
    assert win.calls[:2] == ["dock", ("click", 1126, 1050)]
    assert run(d, s, "haz clic en siete") and ("click", 10, 20) in win.calls
    assert run(d, s, "ejecuta el comando rm -r tmp")
    assert d.pending is not None and "¿Lo hago?" in s.said[-1]
    assert run(d, s, "no") and ("type", "rm -r tmp") not in win.calls
    assert run(d, s, "ejecuta el comando rm -r tmp") and run(d, s, "sí")
    assert ("type", "rm -r tmp") in win.calls
    assert run(d, s, "quiero hablar contigo")
    assert win.calls[-1] == "show" and not d.active
