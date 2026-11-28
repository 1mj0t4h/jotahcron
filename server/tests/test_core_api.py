import json
import sys
import time
import types

import pytest
from fastapi.testclient import TestClient

from fakes import FakeLLM, FakeMemory, FakeSTT, FakeTTS, make_config
from jotahcron.app import create_app
from jotahcron.llm import LLMUnavailable


@pytest.fixture
def web(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>holo</title>", encoding="utf-8")
    (tmp_path / "panel.html").write_text("<!doctype html><title>panel</title>", encoding="utf-8")
    (tmp_path / "js").mkdir()
    (tmp_path / "js" / "app.js").write_text("export const ok = true;", encoding="utf-8")
    (tmp_path / "avatars").mkdir()
    (tmp_path / "avatars" / "mi_avatar.vrm").write_bytes(b"glTF")
    return tmp_path


@pytest.fixture
def parts():
    return {"llm": FakeLLM(), "stt": FakeSTT(), "tts": FakeTTS(), "memory": FakeMemory(extracted=["Le gusta el té."])}


@pytest.fixture
def client(web, parts):
    with TestClient(create_app(make_config(), warmup=False, web_dir=web, **parts)) as test_client:
        yield test_client


def read_until(ws, kind):
    while True:
        message = ws.receive()
        if message.get("text") is not None and json.loads(message["text"])["type"] == kind:
            return json.loads(message["text"])


def test_status(client):
    status = client.get("/api/status").json()
    assert status["state"] == "idle" and status["person"]["id"] == "invitado"
    assert status["persona"] == {"id": "marina", "name": "Marina", "gender": "f", "role": "mejora continua",
                                 "voice": "auto:f", "pitch": 0.0, "speed": 1.0, "avatar": "procedural-f",
                                 "tint": None}
    assert [p["id"] for p in status["personas"]] == ["marina", "jotah", "mateo"] and status["awake"] is True
    assert status["personas"][1]["relation"] == {"bucket": "none", "hurt": 0.0, "affinity": 0.5,
                                                 "switched_away": 0, "last_left_for": None}
    assert status["providers"]["llm"]["ok"] is True and status["providers"]["llm"]["chat"] == "fake-1b"
    assert status["providers"]["memory"] == {"ok": True, "name": "FakeMemory", "loading": False, "error": None}
    assert status["ollama"] == {"ok": True, "version": "0.0-fake", "models": [{"name": "fake-1b"}]}
    assert status["clients"] == {"device": 0, "panel": 0} and status["uptime_s"] >= 0


def test_config_get_and_patch_broadcasts_display(client):
    assert client.get("/api/config").json()["llm"]["num_ctx"] == 4096
    with client.websocket_connect("/ws?role=device") as device:
        device.receive_json()
        merged = client.patch("/api/config", json={"display": {"tint": "cyan"}}).json()
        assert merged["display"]["tint"] == "cyan" and merged["display"]["mode"] == "single"
        display = read_until(device, "display")
        assert display["config"]["tint"] == "cyan" and display["calibrate"] is False
        assert client.post("/api/display/calibrate", json={"on": True}).json() == {"ok": True}
        assert read_until(device, "display")["calibrate"] is True
    assert client.patch("/api/config", json=["no"]).status_code == 400


def test_patching_tts_reloads_it_in_the_background(client, monkeypatch):
    replacement = FakeTTS()
    replacement.name = "fake-tts-2"
    fake_speech = types.SimpleNamespace(build_stt=lambda cfg: None, build_tts=lambda cfg: replacement)
    monkeypatch.setitem(sys.modules, "jotahcron.speech", fake_speech)
    client.patch("/api/config", json={"tts": {"voice": "otra"}})
    deadline = time.monotonic() + 3
    while client.get("/api/status").json()["providers"]["tts"]["name"] != "fake-tts-2":
        assert time.monotonic() < deadline, "tts was not reloaded"
        time.sleep(0.02)
    assert client.get("/api/status").json()["providers"]["stt"]["name"] == "fake-stt"


def test_patching_llm_unloads_the_model_left_without_a_role(web):
    class SwitchingLLM(FakeLLM):
        def __init__(self) -> None:
            super().__init__()
            self.chat = "fake-1b"
            self.unloaded: list[str] = []

        async def status(self) -> dict:
            return {**await super().status(), "chat": self.chat}

        async def unload(self, name: str) -> bool:
            self.unloaded.append(name)
            return True

    llm = SwitchingLLM()
    with TestClient(create_app(make_config(), llm=llm, stt=FakeSTT(), tts=FakeTTS(), memory=FakeMemory(),
                               web_dir=web)) as client:
        deadline = time.monotonic() + 3
        while client.get("/api/status").json()["providers"]["llm"].get("warm") is not True:
            assert time.monotonic() < deadline, "the first warm-up never finished"
            time.sleep(0.02)
        warmups = len(llm.warmups)
        llm.chat = "fake-4b"
        client.patch("/api/config", json={"llm": {"chat_profile": "quality"}})
        while llm.unloaded != ["fake-1b"] or len(llm.warmups) == warmups:
            assert time.monotonic() < deadline, f"unloaded {llm.unloaded}, warm-ups {len(llm.warmups)}"
            time.sleep(0.02)
        assert client.get("/api/status").json()["providers"]["llm"]["chat"] == "fake-4b"


def test_people_lifecycle(client):
    people = client.get("/api/people").json()
    assert people["active"] == "invitado" and [p["id"] for p in people["people"]] == ["invitado"]
    assert people["people"][0]["is_guest"] is True
    ana = client.post("/api/people", json={"name": "Ana"}).json()
    assert ana["id"] == "ana" and client.post("/api/people", json={"name": "Ana"}).json()["id"] == "ana"
    with client.websocket_connect("/ws?role=panel") as panel:
        panel.receive_json()
        assert client.post("/api/people/ana/activate").json()["name"] == "Ana"
        assert read_until(panel, "person")["person"]["id"] == "ana"
    assert client.get("/api/people").json()["active"] == "ana"
    assert client.delete("/api/people/ana").json() == {"ok": True}
    people = client.get("/api/people").json()
    assert people["active"] == "invitado" and [p["id"] for p in people["people"]] == ["invitado"]
    missing = client.post("/api/people/nadie/activate")
    assert missing.status_code == 404 and "nadie" in missing.json()["error"]


def test_memories_crud(client):
    created = client.post("/api/people/invitado/memories", json={"text": "Le gusta el mar.", "category": "gustos"})
    memory = created.json()
    assert memory["text"] == "Le gusta el mar." and memory["category"] == "gustos"
    assert client.get("/api/people/invitado/memories").json()["memories"] == [memory]
    updated = client.patch(f"/api/people/invitado/memories/{memory['id']}", json={"text": "Le gusta el río."})
    assert updated.json()["text"] == "Le gusta el río."
    assert client.delete(f"/api/people/invitado/memories/{memory['id']}").json() == {"ok": True}
    again = client.delete(f"/api/people/invitado/memories/{memory['id']}")
    assert again.status_code == 404 and again.json() == {"error": "No existe ese recuerdo."}
    assert client.post("/api/people/invitado/memories", json={"text": "  "}).status_code == 400
    assert client.get("/api/people/nadie/memories").status_code == 404


def test_chat_turns_forget_and_consolidate(client, parts):
    reply = client.post("/api/chat", json={"text": "hola"}).json()
    assert reply == {"reply": "Hola. ¿Qué tal estás?", "turn": reply["turn"]}
    turns = client.get("/api/people/invitado/turns?limit=50").json()["turns"]
    assert [(t["role"], t["text"]) for t in turns] == [("user", "hola"), ("assistant", "Hola. ¿Qué tal estás?")]
    assert len(client.get("/api/people/invitado/turns?limit=1").json()["turns"]) == 1
    assert client.get("/api/people/invitado/turns?limit=0").status_code == 400

    consolidated = client.post("/api/people/invitado/consolidate").json()
    assert [m["text"] for m in consolidated["memories"]] == ["Le gusta el té."]

    forgotten = client.post("/api/people/invitado/forget", json={"text": "olvida eso"}).json()
    assert forgotten["handled"] is True and forgotten["scope"] == "last" and forgotten["forgotten_turns"] == 2
    assert client.get("/api/people/invitado/turns").json()["turns"] == []
    asked = client.post("/api/people/invitado/forget", json={"text": "olvida todo"}).json()
    assert asked["needs_confirmation"] is True and asked["confirm_token"] == "tok-1"
    done = client.post("/api/people/invitado/forget", json={"text": "olvida todo", "confirm_token": "tok-1"}).json()
    assert done["scope"] == "all" and client.get("/api/people/invitado/memories").json()["memories"] == []


def test_chat_reports_ollama_down(web):
    llm = FakeLLM(LLMUnavailable("No pude conectar con Ollama"))
    with TestClient(create_app(make_config(), llm=llm, stt=FakeSTT(), tts=FakeTTS(), memory=FakeMemory(),
                               warmup=False, web_dir=web)) as client:
        response = client.post("/api/chat", json={"text": "hola"})
        assert response.status_code == 503 and response.json() == {"error": "No pude conectar con Ollama"}
        assert client.post("/api/chat", json={}).status_code == 400


def test_say_interrupt_avatars_and_voices(client, parts):
    with client.websocket_connect("/ws?role=panel") as panel:
        panel.receive_json()
        assert client.post("/api/say", json={"text": "Hola a todos."}).json() == {"ok": True}
        assert read_until(panel, "assistant_done")["text"] == "Hola a todos."
    assert parts["llm"].calls == []
    assert client.post("/api/interrupt").json() == {"ok": True}
    assert client.get("/api/avatars").json() == {"avatars": [
        {"id": "mi_avatar.vrm", "url": "/avatars/mi_avatar.vrm", "label": "mi avatar", "kind": "vrm"},
        {"id": "orb", "url": None, "label": "Esfera", "kind": "orb"},
        {"id": "procedural", "url": None, "label": "Avatar procedural", "kind": "procedural"}]}
    assert client.get("/api/voices").json()["voices"][0]["id"] == "fake"


def test_static_files_are_served_after_the_api_without_caching(client):
    for path, text in (("/", "<title>holo</title>"), ("/panel", "<title>panel</title>"),
                       ("/js/app.js", "export const ok")):
        response = client.get(path)
        assert response.status_code == 200 and text in response.text, path
        assert response.headers["cache-control"] == "no-store"
    assert client.get("/js/app.js").headers["content-type"].startswith("text/javascript")
    assert client.get("/avatars/mi_avatar.vrm").headers["content-type"] == "model/gltf-binary"
    missing = client.get("/no/existe.js")
    assert missing.status_code == 404 and missing.json() == {"error": "No encontrado"}
    assert client.get("/api/nope").json() == {"error": "No encontrado"}


def test_starts_and_talks_without_speech_or_memory_modules(web, monkeypatch):
    monkeypatch.setitem(sys.modules, "jotahcron.speech", None)
    monkeypatch.setitem(sys.modules, "jotahcron.memory", None)
    llm = FakeLLM()
    started = time.monotonic()
    with TestClient(create_app(make_config(), llm=llm, web_dir=web)) as client:
        assert time.monotonic() - started < 2
        deadline = time.monotonic() + 3
        while any(p["loading"] for p in client.get("/api/status").json()["providers"].values()):
            assert time.monotonic() < deadline, "providers never settled"
            time.sleep(0.02)
        providers = client.get("/api/status").json()["providers"]
        assert providers["stt"]["ok"] is False and "módulo de voz" in providers["stt"]["error"]
        assert providers["tts"]["ok"] is False and "módulo de voz" in providers["tts"]["error"]
        assert providers["memory"]["ok"] is False and providers["memory"]["name"] == "NullMemory"
        assert providers["llm"].get("warm") is True and llm.warmups
        with client.websocket_connect("/ws?role=device") as device:
            assert device.receive_json()["providers"]["stt"]["ok"] is False
            assert client.post("/api/chat", json={"text": "hola"}).json()["reply"] == "Hola. ¿Qué tal estás?"
            assert read_until(device, "speak_text")["text"] == "Hola."
        assert client.get("/api/people/invitado/turns").json()["turns"][0]["text"] == "hola"


def test_key_one_gets_both_qr_codes_and_the_line_jota_says(tmp_path):
    from jotahcron.app import LINKS
    app = create_app(make_config(), warmup=False, llm=FakeLLM(), stt=FakeSTT(), tts=FakeTTS(), memory=FakeMemory(),
                     phone_dir=tmp_path / "phone")
    with TestClient(app) as client:
        body = client.get("/api/links").json()
    assert [link["url"] for link in body["links"]] == [LINKS["instagram"], LINKS["github"]]
    assert all(link["qr"].startswith("data:image/svg+xml") for link in body["links"])
    assert body["line"] == "Puedes saber más de mí en este perfil de Instagram o repositorio GitHub."
