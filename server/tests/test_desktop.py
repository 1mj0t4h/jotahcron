import asyncio
import zlib

import numpy as np

from jotahcron import desktop


class FakeWin:
    def __init__(self):
        self.calls = []

    def hide_jota(self):
        self.calls.append("hide")

    def show_jota(self):
        self.calls.append("show")

    def launch(self, app):
        self.calls.append(("open", app))
        return True

    def capture(self, max_side):
        return b"png"

    def foreground_is_jota(self):
        return False

    def foreground_class(self):
        return "CASCADIA_HOSTING_WINDOW_CLASS"

    def type_text(self, text):
        self.calls.append(("type", text))

    def keys(self, combo):
        self.calls.append(("key", combo))


class FakeLLM:
    def __init__(self, plan):
        self.plan = plan

    async def resolve(self, role):
        return "gemma4:e4b"

    async def chat_json(self, messages, schema, **kw):
        assert messages[1]["images"]
        return self.plan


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
    assert desktop.wants_desktop("muéstrame el escritorio")
    assert not desktop.wants_desktop("¿qué tal estás?")
    assert desktop.wants_back("quiero hablar contigo")
    assert desktop.wants_back("vuelve")
    assert not desktop.wants_back("vuelve atrás en el navegador")
    assert desktop.quick_app("abre kali") == ("kali", "Kali")
    assert desktop.quick_app("abre la terminal y escribe ls") is None


def test_risk():
    assert desktop.risky({"do": "run", "command": "rm -rf ~/x"})
    assert desktop.risky({"do": "run", "command": "sudo apt update"})
    assert not desktop.risky({"do": "run", "command": "ls -la"})
    assert not desktop.risky({"do": "type", "text": "el nombre del archivo"})
    assert desktop.risky({"do": "key", "keys": "alt+f4"})


def test_png_roundtrip():
    bgra = np.zeros((20, 40, 4), dtype=np.uint8)
    bgra[..., 2] = 255
    rgb = desktop.shrink(bgra, 10)
    assert rgb.shape == (5, 10, 3) and rgb[0, 0].tolist() == [255, 0, 0]
    png = desktop.encode_png(rgb)
    assert png.startswith(b"\x89PNG") and zlib.decompress(png[png.index(b"IDAT") + 4:-16])[:4] == b"\0\xff\0\0"


def test_flow_hides_opens_confirms_and_returns():
    win, s = FakeWin(), FakeSession()
    d = desktop.Desktop(Cfg(), FakeLLM({"say": "Borro la carpeta.", "risky": False,
                                        "actions": [{"do": "run", "command": "rm -r tmp"}]}), system=win)
    assert not run(d, s, "hola")
    assert run(d, s, "abre la terminal")
    assert win.calls[:2] == ["hide", ("open", "terminal")]
    assert run(d, s, "borra la carpeta tmp")
    assert d.pending is not None and "¿Lo hago?" in s.said[-1]
    assert run(d, s, "no")
    assert ("type", "rm -r tmp") not in win.calls
    assert run(d, s, "borra la carpeta tmp") and run(d, s, "sí")
    assert ("type", "rm -r tmp") in win.calls and s.said[-1] == "Borro la carpeta."
    assert run(d, s, "quiero hablar contigo")
    assert win.calls[-1] == "show" and not d.active
