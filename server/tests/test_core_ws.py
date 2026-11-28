import asyncio
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fakes import FakeLLM, FakeMemory, FakeSocket, FakeSTT, FakeTTS, make_config
from jotahcron.app import create_app
from jotahcron.hub import Hub


@pytest.fixture
def app_parts(tmp_path):
    parts = {"llm": FakeLLM("Hola Mario. ¿Qué tal tu día?"), "stt": FakeSTT("hola, ¿qué tal?"), "tts": FakeTTS(),
             "memory": FakeMemory()}
    app = create_app(make_config(), warmup=False, web_dir=tmp_path, **parts)
    return app, parts


def read_until(ws, kind, frames=None):
    frames = [] if frames is None else frames
    while True:
        message = ws.receive()
        if message.get("bytes") is not None:
            frames.append(message["bytes"])
            continue
        frames.append(json.loads(message["text"]))
        if frames[-1]["type"] == kind:
            return frames


def test_hello_describes_the_server(app_parts):
    app, _ = app_parts
    with TestClient(app) as client, client.websocket_connect("/ws?role=device") as device:
        hello = device.receive_json()
        assert hello["type"] == "hello" and hello["server"].startswith("jotahcron/")
        assert hello["state"] == "idle" and hello["person"]["id"] == "invitado"
        assert hello["persona"]["name"] == "Marina" and hello["persona"]["id"] == "marina"
        assert [p["name"] for p in hello["personas"]] == ["Marina", "Jotah", "Mateo"] and hello["awake"] is True
        assert hello["providers"]["stt"] == {"ok": True, "name": "fake-stt", "loading": False, "error": None}
        assert hello["providers"]["tts"]["name"] == "fake-tts"
        assert set(hello["config"]) == {"audio", "display"} and hello["config"]["audio"]["barge_in"] is True


def test_utterance_round_trip_with_binary_ordering(app_parts):
    app, parts = app_parts
    with TestClient(app) as client, client.websocket_connect("/ws?role=panel") as panel, \
            client.websocket_connect("/ws?role=device") as device:
        device.receive_json(), panel.receive_json()
        pcm = np.zeros(8000, dtype="<i2").tobytes()
        device.send_json({"type": "utterance", "id": "u1", "sample_rate": 16000, "samples": 8000, "reason": "vad"})
        device.send_bytes(pcm)

        frames = read_until(device, "assistant_done")
        assert parts["stt"].calls == [8000]
        transcript = next(f for f in frames if isinstance(f, dict) and f["type"] == "transcript")
        assert transcript["text"] == "hola, ¿qué tal?" and transcript["role"] == "user"
        audio = [(i, f) for i, f in enumerate(frames) if isinstance(f, dict) and f["type"] == "audio"]
        assert [f["seq"] for _, f in audio] == [0, 1] and [f["last"] for _, f in audio] == [False, True]
        for i, header in audio:
            assert isinstance(frames[i + 1], bytes) and len(frames[i + 1]) == header["bytes"] > 44
        assert sum(isinstance(f, bytes) for f in frames) == 2

        panel_frames = read_until(panel, "assistant_done")
        assert not any(isinstance(f, bytes) for f in panel_frames)
        assert [f["bytes"] for f in panel_frames if f["type"] == "audio"] == [0, 0]

        turn = audio[0][1]["turn"]
        device.send_json({"type": "playback", "turn": turn, "seq": 0, "event": "start"})
        device.send_json({"type": "playback", "turn": turn, "event": "drained"})
        read_until(device, "metrics")
        assert read_until(device, "state")[-1] == {"type": "state", "state": "idle"}
        assert parts["memory"].logged[-1] == ("invitado", "assistant", "Hola Mario. ¿Qué tal tu día?")


def test_text_ping_and_bad_frames(app_parts):
    app, parts = app_parts
    with TestClient(app) as client, client.websocket_connect("/ws?role=panel") as panel:
        panel.receive_json()
        panel.send_json({"type": "ping"})
        assert read_until(panel, "pong")[-1] == {"type": "pong"}
        panel.send_text("esto no es json")
        error = read_until(panel, "error")[-1]
        assert error["code"] == "bad_request"
        panel.send_json({"type": "utterance", "id": "u9", "sample_rate": 16000, "samples": 100})
        panel.send_json({"type": "ping"})
        panel.send_bytes(b"\x00" * 200)
        read_until(panel, "pong")
        panel.send_json({"type": "whatever", "x": 1})
        panel.send_json({"type": "text", "text": "hola", "source": "panel"})
        done = read_until(panel, "assistant_done")[-1]
        assert done["text"] == "Hola Mario. ¿Qué tal tu día?"
        assert parts["stt"].calls == []


def test_set_person_by_name_broadcasts_person(app_parts):
    app, _ = app_parts
    with TestClient(app) as client, client.websocket_connect("/ws?role=panel") as panel:
        panel.receive_json()
        panel.send_json({"type": "set_person", "name": "Mario"})
        person = read_until(panel, "person")[-1]["person"]
        assert person["name"] == "Mario" and person["id"] == "mario"
        panel.send_json({"type": "set_person", "id": "nadie"})
        assert read_until(panel, "error")[-1]["code"] == "bad_request"


class SlowSocket(FakeSocket):
    async def send_text(self, text):
        await asyncio.sleep(0.01)
        await super().send_text(text)

    async def send_bytes(self, data):
        await asyncio.sleep(0.01)
        await super().send_bytes(data)


async def test_header_and_binary_are_never_split_by_another_message():
    hub, device = Hub(), SlowSocket()
    conn = hub.add(device, "device")
    await asyncio.gather(
        hub.broadcast({"type": "audio", "seq": 0, "bytes": 3}, b"abc"),
        hub.send(conn, {"type": "pong"}),
        hub.broadcast({"type": "audio", "seq": 1, "bytes": 3}, b"def"),
    )
    frames = device.frames
    for i, frame in enumerate(frames):
        if isinstance(frame, str) and json.loads(frame)["type"] == "audio":
            assert frames[i + 1] == (b"abc" if json.loads(frame)["seq"] == 0 else b"def")


async def test_dead_connections_are_removed():
    hub = Hub()
    good, dead = FakeSocket(), FakeSocket(fail=True)
    hub.add(good, "panel")
    hub.add(dead, "device")
    await hub.broadcast({"type": "state", "state": "idle"})
    assert hub.counts() == {"device": 0, "panel": 1} and dead.closed
    assert good.messages() == [{"type": "state", "state": "idle"}]
