from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fakes import FakeLLM, FakeMemory, FakeSTT, FakeTTS, default_config
from jotahcron import phone, prompts, visuals
from jotahcron.app import create_app
from jotahcron.knowledge import KnowledgeBase

ROOT = Path(__file__).resolve().parents[2]
PHONE = ("192.168.137.20", 50000)
PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")


@pytest.fixture
def kb(tmp_path):
    folder = tmp_path / "kb"
    images = folder / "imagenes"
    images.mkdir(parents=True)
    (images / "soja.png").write_bytes(PNG)
    (images / "lote norte.jpg").write_bytes(b"\xff\xd8\xff\xe0fake")
    (images / "vaca_lechera.webp").write_bytes(b"RIFFfakeWEBP")
    (images / "silo.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
                                     encoding="utf-8")
    (images / "notas.txt").write_text("no es una imagen", encoding="utf-8")
    (images / ".oculta.png").write_bytes(PNG)
    (images / "sub").mkdir()
    (images / "sub" / "x.png").write_bytes(PNG)
    (folder / "secreto.txt").write_text("un documento", encoding="utf-8")
    return folder


def make_app(tmp_path, kb, overrides=None):
    web = tmp_path / "web"
    web.mkdir(exist_ok=True)
    (web / "index.html").write_text("<!doctype html><title>holo</title>", encoding="utf-8")
    cfg = default_config({"knowledge": {"dir": str(kb)}, "memory": {"kb_dir": str(kb)}, **(overrides or {})})
    return create_app(cfg, warmup=False, web_dir=web, llm=FakeLLM(), stt=FakeSTT(), tts=FakeTTS(),
                      memory=FakeMemory(), phone_dir=tmp_path / "phone")


def test_the_own_images_are_listed_by_their_words(tmp_path, kb):
    with TestClient(make_app(tmp_path, kb)) as client:
        body = client.get("/api/visuals").json()
    assert body["enabled"] is True
    assert body["images"] == [
        {"name": "lote norte", "file": "lote norte.jpg", "url": "/visuals/lote%20norte.jpg"},
        {"name": "silo", "file": "silo.svg", "url": "/visuals/silo.svg"},
        {"name": "soja", "file": "soja.png", "url": "/visuals/soja.png"},
        {"name": "vaca lechera", "file": "vaca_lechera.webp", "url": "/visuals/vaca_lechera.webp"},
    ]
    assert visuals.list_images(tmp_path / "no-existe") == []


def test_only_the_listed_images_are_served_and_an_svg_cannot_run_anything(tmp_path, kb):
    with TestClient(make_app(tmp_path, kb)) as client:
        png = client.get("/visuals/soja.png")
        assert png.status_code == 200 and png.content == PNG and png.headers["content-type"] == "image/png"
        assert client.get("/visuals/lote%20norte.jpg").headers["content-type"] == "image/jpeg"
        svg = client.get("/visuals/silo.svg")
        assert svg.headers["content-type"].startswith("image/svg+xml")
        assert "default-src 'none'" in svg.headers["content-security-policy"] and "sandbox" in svg.headers[
            "content-security-policy"]
        for path in ("/visuals/notas.txt", "/visuals/.oculta.png", "/visuals/sub%2Fx.png", "/visuals/..%2Fsecreto.txt",
                     "/visuals/nada.png"):
            assert client.get(path).status_code == 404, path
        assert client.get("/visuals/../secreto.txt").status_code == 404
        assert client.request("DELETE", "/visuals/soja.png").status_code == 405
    assert (kb / "imagenes" / "soja.png").read_bytes() == PNG


def test_drawings_off_says_so(tmp_path, kb):
    with TestClient(make_app(tmp_path, kb, {"visuals": {"enabled": False}})) as client:
        assert client.get("/api/visuals").json()["enabled"] is False


def test_a_phone_may_read_the_drawings_and_nothing_else_new(tmp_path, kb):
    app = make_app(tmp_path, kb)
    app.state.runtime.phone.key = lambda: "s3cret"
    with TestClient(app, base_url="https://testserver", client=PHONE) as remote:
        assert remote.get("/api/visuals").status_code == 403
        assert remote.get("/api/visuals?k=s3cret").status_code == 200
        assert remote.get("/api/visuals").json()["images"][0]["name"] == "lote norte"
        assert remote.get("/visuals/soja.png").content == PNG
        for method, path in [("POST", "/api/visuals"), ("PATCH", "/api/visuals"), ("DELETE", "/visuals/soja.png"),
                             ("GET", "/visuals/..%2Fsecreto.txt"), ("GET", "/api/visualsx"), ("GET", "/visualsx/a.png")]:
            assert remote.request(method, path).status_code in (403, 404), (method, path)
        assert remote.request("PATCH", "/api/visuals").status_code == 403
    assert "/api/visuals" in phone.REMOTE_PATHS and "/visuals/" in phone.REMOTE_PREFIXES


def test_the_document_search_leaves_the_images_folder_out(tmp_path, kb):
    cfg = default_config({"knowledge": {"dir": str(kb)}})
    (kb / "imagenes" / "leyenda.txt").write_text("una nota junto a las imágenes", encoding="utf-8")
    (kb / "otra").mkdir()
    (kb / "otra" / "imagenes").mkdir()
    (kb / "otra" / "imagenes" / "dentro.txt").write_text("un documento en una subcarpeta", encoding="utf-8")
    files = set(KnowledgeBase(cfg, folder=kb)._walk().files)
    assert files == {"secreto.txt", "otra/imagenes/dentro.txt"}
    assert visuals.images_folder(cfg) == kb / "imagenes"


def test_the_prompt_rule_rides_along_only_while_drawings_are_on(tmp_path, kb):
    rule = prompts.DRAWINGS_RULE
    assert "muestras" in rule and "\n" not in rule and prompts.estimate_tokens(rule) < 70
    assert "descríbelo" not in rule and "nunca digas cómo se ve el dibujo" in rule
    on = make_app(tmp_path, kb).state.runtime
    assert on.session._system_prompt().endswith(rule)
    assert on.session._system_prompt().startswith("Eres Jota.")
    off = make_app(tmp_path, kb, {"visuals": {"enabled": False}}).state.runtime
    assert rule not in off.session._system_prompt()


def test_the_shipped_visuals_defaults():
    import json
    shipped = json.loads((ROOT / "config.default.json").read_text(encoding="utf-8"))["visuals"]
    assert shipped == {"enabled": True, "hold_s": 4, "request_hold_s": 6, "gap_s": 10, "form_s": 0.7, "back_s": 0.8,
                       "min_words": 5}
    js = (ROOT / "web" / "js" / "app" / "device" / "visuals-match.js").read_text(encoding="utf-8")
    assert "DEFAULTS = Object.freeze({ enabled: true, hold_s: 4, request_hold_s: 6, gap_s: 10, form_s: 0.7, back_s: 0.8," in js
    panel = (ROOT / "web" / "panel.html").read_text(encoding="utf-8")
    assert "Dibujar lo que nombra" in panel and 'data-path="visuals.enabled"' in panel


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_matcher_in_node():
    test = ROOT / "server" / "tests" / "js" / "visuals-match.test.mjs"
    run = subprocess.run(["node", "--test", str(test)], capture_output=True, text=True, encoding="utf-8",
                         timeout=120, cwd=ROOT)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]


def test_a_drawing_request_is_drawn_without_a_spoken_reply():
    requests = visuals.DrawingRequests(ROOT / "web" / "vendor" / "visuals-es.json", lambda: ROOT / "nada")
    assert requests.find("dibuja una mano") == "mano"
    assert requests.find("muéstrame unos barcos") == "barco"
    assert requests.find("quiero ver un gato") == "gato"
    assert requests.find("dibuja la bandera de Argentina") == "bandera de argentina"
    assert requests.find("¿por qué el cielo es azul?") is None
    assert requests.find("háblame de los barcos") is None
