import asyncio
import io
import json
import wave

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fakes import FakeLLM, FakeMemory, FakeSocket, FakeSTT, FakeTTS, make_config, until
from jotahcron import personas as P
from jotahcron import prompts
from jotahcron.app import create_app
from jotahcron.hub import Hub
from jotahcron.interfaces import Person, TTSAudio
from jotahcron.session import Session
from test_speech_pipeline import median_pitch

CAST = make_config().section("personas")["list"]
REGISTRY = P.Registry(make_config().section("personas"))
TONE_HZ = 120.0


TO = {
    "mateo": ["quiero hablar con Mateo", "pásame con Mateo", "hola Mateo", "Mateo", "let me talk to Mateo",
             "Pásame con Matheo.", "Hola, Matheo.", "Quiero hablar con Matheo.", "Mattheo.", "quiero hablar con Matteo",
             "Mejor con Matheo."],
    "jotah": ["quiero hablar con Jotah", "pásame con Jotah", "hola Jotah",
              "Quiero hablar con J.", "Pásame con J.", "Hola, J.", "Tola J.", "Oye, J.", "J", "Hásame con J.",
              "Pone con J.", "Quisiera hablar con J, por favor."],
    "marina": ["quiero hablar con Marina", "pásame con Marina", "hola Marina", "Quiero hablar con Marrina.",
               "Hola, Marrina.", "Tarina.", "Ore Marrina.", "Pone con Marrina."],
}


@pytest.mark.parametrize("target, text", [(t, x) for t, texts in TO.items() for x in texts])
def test_detect_switch_reaches_each_of_three_from_both_others(target, text):
    for active in (p.id for p in REGISTRY if p.id != target):
        assert P.detect_switch(text, REGISTRY, active) == target, active
    assert P.detect_switch(text, REGISTRY, target) is None


@pytest.mark.parametrize("text", [
    "Mateo me dijo que el café no da dinero", "ayer hablé con Mateo de eso", "¿qué piensas de Mateo?",
    "no quiero hablar con Mateo", "la J es una letra", "Ana se pone con Jotah a hablar", "pásame la sal",
    "¿Mateo y Jotah se conocen?",
])
def test_narrative_mentions_of_three_characters_do_not_switch(text):
    assert P.detect_switch(text, REGISTRY, "marina") is None


def test_mateo_is_jotah_with_his_own_name_role_and_pitch():
    jotah, mateo = REGISTRY.get("jotah"), REGISTRY.get("mateo")
    for field in ("gender", "temperament", "sensitivity", "voice", "farewells", "tint"):
        assert getattr(mateo, field) == getattr(jotah, field), field
    assert (mateo.name, mateo.role, mateo.pitch) == ("Mateo", "rentabilidad", -3.0)
    assert [p.role for p in REGISTRY] == ["mejora continua", "trazabilidad", "rentabilidad"]
    for persona in REGISTRY:
        assert not any(other.name in persona.temperament for other in REGISTRY)


ANA = Person("ana", "Ana", "", "")


def test_role_line_then_description_then_team():
    for persona in REGISTRY:
        team = REGISTRY.others(persona.id)
        text = prompts.system_prompt(persona, ANA, ["Vive en Lima."], team=team)
        lines = text.split("\n")
        assert lines[0] == f"Eres {persona.name}. Tu rol: {persona.role}."
        assert lines[1] == persona.description and lines[2] == persona.temperament
        listed = " y ".join(f"{p.name} ({p.role})" for p in team)
        assert lines[3].startswith(f"Contigo están {listed}: si algo es más del rol de otro")
        first = team[0]
        assert f"«Eso es más de {first.name}: ¿te paso con {'él' if first.gender == 'm' else 'ella'}?»" in lines[3]
        assert text == prompts.system_prompt(persona, ANA, ["Vive en Lima."], team=team)
    alone = prompts.system_prompt(REGISTRY.get("mateo"), ANA, [], team=[])
    assert "Contigo están" not in alone
    nameless = prompts.system_prompt({"id": "x", "name": "Equis", "description": "Hola."}, ANA, [])
    assert nameless.startswith("Eres Equis.\nHola.")
    three = [P.Persona(id=i, name=n, role=r) for i, n, r in (("a", "Ana", "uno"), ("b", "Bea", ""), ("c", "Cira", "tres"))]
    assert prompts.team_line(three).startswith("Contigo están Ana (uno), Bea y Cira (tres):")


def tone_wav(seconds: float, rate: int = 16000, hz: float = TONE_HZ) -> bytes:
    t = np.arange(int(seconds * rate)) / rate
    voiced = sum(np.sin(2 * np.pi * hz * k * t) / k for k in range(1, 8))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes((0.3 * voiced / np.abs(voiced).max() * 32767).astype("<i2").tobytes())
    return buffer.getvalue()


class ToneTTS(FakeTTS):

    def synthesize(self, text, voice=None):
        audio = super().synthesize(text, voice)
        return TTSAudio(data=tone_wav(0.6), mime="audio/wav", sample_rate=16000, duration_s=0.6, elapsed_s=0.0)


def chunks(socket: FakeSocket) -> list[tuple[dict, bytes | None]]:
    out, frames = [], socket.frames
    for i, frame in enumerate(frames):
        if isinstance(frame, str) and json.loads(frame)["type"] == "audio":
            data = frames[i + 1] if i + 1 < len(frames) and isinstance(frames[i + 1], bytes) else None
            out.append((json.loads(frame), data))
    return out


@pytest.fixture
async def ring():
    hub, device, panel = Hub(), FakeSocket(), FakeSocket()
    hub.add(device, "device")
    hub.add(panel, "panel")
    llm = FakeLLM("Hola, Ana. Soy Mateo: dime cuánto cuesta.", "Hola, Ana. Vamos por partes.",
                  "Ah, has vuelto. Hola, Ana.")
    memory = FakeMemory()
    session = Session(make_config(), hub, llm, memory, tts=ToneTTS())
    session.start()
    await session.activate(memory.get_or_create_person("Ana"))
    drained: set[str] = set()

    async def drain_forever():
        while True:
            for done in panel.messages("assistant_done"):
                if done["turn"] not in drained:
                    drained.add(done["turn"])
                    session.on_playback({"type": "playback", "turn": done["turn"], "event": "drained"})
            await asyncio.sleep(0.01)

    drainer = asyncio.create_task(drain_forever())
    yield session, llm, memory, device, panel
    drainer.cancel()
    await session.stop()


async def test_switching_around_three_characters(ring):
    session, llm, memory, device, panel = ring
    replies = []
    for request, target in (("quiero hablar con Mateo", "mateo"), ("pásame con Jotah", "jotah"),
                            ("hola Marina", "marina")):
        reply, _, error = await session.chat(request)
        assert error is None and session.personas.active_id == target
        replies.append(reply)
    await until(lambda: session.state == "idle" and session._turn is None, message="idle")

    assert replies == ["Claro, te paso con Mateo. Aquí estaré. Hola, Ana. Soy Mateo: dime cuánto cuesta.",
                       "Ve tranquilo. Jotah te escucha. Hola, Ana. Vamos por partes.",
                       "Ve tranquilo. Marina te escucha. Ah, has vuelto. Hola, Ana."]
    events = [(m["previous"], m["persona"]["id"]) for m in panel.messages("persona")]
    assert events == [("marina", "mateo"), ("mateo", "jotah"), ("jotah", "marina")]

    for left, other in (("marina", "mateo"), ("mateo", "jotah"), ("jotah", "marina")):
        relation = memory.get_relation("ana", left)
        assert (relation.switched_away, relation.last_left_for) == (1, other), left
    mateo_greet, jotah_greet, marina_greet = llm.calls
    assert mateo_greet[-1]["content"].startswith("[Ana estaba hablando con Marina y acaba de pedir hablar contigo. "
                                                "Dijo: «quiero hablar con Mateo».")
    assert jotah_greet[-1]["content"].startswith("[Ana estaba hablando con Mateo y acaba de pedir hablar contigo.")
    assert marina_greet[-1]["content"].startswith("[Ana estaba hablando con Jotah y acaba de pedir hablar contigo.")
    assert "te dejó para hablar con Mateo" in marina_greet[0]["content"]
    assert mateo_greet[0]["content"].startswith("Eres Mateo. Tu rol: rentabilidad.\n")
    assert "Contigo están Marina (mejora continua) y Jotah (trazabilidad):" in mateo_greet[0]["content"]

    spoken = chunks(device)
    assert [h["persona"] for h, _ in spoken] == ["marina", "marina", "mateo", "mateo", "mateo", "mateo", "jotah", "jotah",
                                                 "jotah", "jotah", "marina", "marina"]
    pitches: dict[str, list[float]] = {}
    for header, data in spoken:
        assert data is not None and len(data) == header["bytes"]
        pcm = np.frombuffer(data[44:], dtype="<i2")
        assert len(pcm) == int(0.6 * 16000)
        pitches.setdefault(header["persona"], []).append(median_pitch(pcm, 16000))
    assert all(hz == pytest.approx(TONE_HZ, rel=0.03) for hz in pitches["jotah"] + pitches["marina"])
    assert all(hz == pytest.approx(TONE_HZ * 2 ** (-3 / 12), rel=0.05) for hz in pitches["mateo"])
    assert session.tts.voices_used == ["auto:f"] * 2 + ["auto:m"] * 8 + ["auto:f"] * 2


async def test_say_and_a_new_pitch_from_the_panel_reach_the_audio(ring):
    session, _, _, device, panel = ring
    await session.set_persona("mateo", silent=True)
    await session.say("Dime los números.")
    await until(lambda: chunks(device), message="say")
    header, data = chunks(device)[-1]
    assert header["persona"] == "mateo"
    assert median_pitch(np.frombuffer(data[44:], dtype="<i2"), 16000) == pytest.approx(TONE_HZ * 2 ** -0.25,
                                                                                       rel=0.05)
    cast = [dict(p, pitch=2) if p["id"] == "mateo" else p for p in CAST]
    session.cfg.patch({"personas": {"list": cast}})
    await session.reload_personas()
    await until(lambda: session.state == "idle" and session._turn is None, message="idle")
    await session.say("Otra vez.")
    await until(lambda: len(chunks(device)) == 2, message="second say")
    data = chunks(device)[-1][1]
    assert median_pitch(np.frombuffer(data[44:], dtype="<i2"), 16000) == pytest.approx(TONE_HZ * 2 ** (2 / 12),
                                                                                       rel=0.05)


async def test_mp3_from_the_online_voice_is_left_alone():
    class Mp3TTS(FakeTTS):
        def synthesize(self, text, voice=None):
            super().synthesize(text, voice)
            return TTSAudio(data=b"ID3-not-really-mp3", mime="audio/mpeg", sample_rate=24000, duration_s=0.5,
                            elapsed_s=0.0)

    hub, device = Hub(), FakeSocket()
    hub.add(device, "device")
    session = Session(make_config({"personas": {"active": "mateo"}}), hub, FakeLLM(), FakeMemory(), tts=Mp3TTS())
    session.start()
    await session.say("Hola.")
    await until(lambda: chunks(device), message="say")
    assert chunks(device)[0][1] == b"ID3-not-really-mp3"
    await session.stop()


@pytest.fixture
def project(tmp_path):
    web = tmp_path / "web"
    (web / "avatars").mkdir(parents=True)
    (web / "index.html").write_text("<!doctype html><title>holo</title>", encoding="utf-8")
    (web / "avatars" / "jotah.vrm").write_bytes(b"glTF")
    characters = tmp_path / "characters"
    for folder, files in {"marina": ["b.png", "a.JPG", "notas.txt"], "jotah": ["retrato.webp"], "mateo": [],
                          "invitada": ["foto.jpeg"]}.items():
        (characters / folder).mkdir(parents=True)
        for name in files:
            (characters / folder / name).write_bytes(b"\xff\xd8\xff" + name.encode())
    (tmp_path / "secreto.jpg").write_bytes(b"no")
    return tmp_path


def app_for(root, config=None, **kw):
    return create_app(make_config(config), llm=FakeLLM(), stt=FakeSTT(), tts=FakeTTS(), memory=FakeMemory(),
                      warmup=False, web_dir=root / "web", **kw)


def test_portraits_are_listed_first_one_per_character_folder(project):
    with TestClient(app_for(project)) as client:
        avatars = client.get("/api/avatars").json()["avatars"]
    assert avatars == [
        {"id": "marina/a.JPG", "url": "/characters/marina/a.JPG", "label": "Marina (retrato)", "kind": "photo",
         "gender": "f", "persona": "marina"},
        {"id": "jotah/retrato.webp", "url": "/characters/jotah/retrato.webp", "label": "Jotah (retrato)",
         "kind": "photo", "gender": "m", "persona": "jotah"},
        {"id": "invitada/foto.jpeg", "url": "/characters/invitada/foto.jpeg", "label": "Invitada (retrato)",
         "kind": "photo"},
        {"id": "jotah.vrm", "url": "/avatars/jotah.vrm", "label": "jotah", "kind": "vrm", "gender": "m"},
        {"id": "orb", "url": None, "label": "Esfera", "kind": "orb"},
        {"id": "procedural", "url": None, "label": "Avatar procedural", "kind": "procedural"},
    ]


def test_avatar_auto_is_the_portrait_then_the_vrm_then_the_procedural_bust(project):
    explicit = [dict(p, avatar="marina/b.png") if p["id"] == "jotah" else p for p in CAST]
    with TestClient(app_for(project)) as client:
        avatars = {p["id"]: p["avatar"] for p in client.get("/api/status").json()["personas"]}
        assert avatars == {"marina": "/characters/marina/a.JPG", "jotah": "/characters/jotah/retrato.webp",
                           "mateo": "procedural-m"}
        client.patch("/api/config", json={"personas": {"list": explicit}})
        avatars = {p["id"]: p["avatar"] for p in client.get("/api/personas").json()["personas"]}
        assert avatars["jotah"] == "/characters/marina/b.png"
    (project / "characters" / "jotah" / "retrato.webp").unlink()
    registry = P.Registry(make_config().section("personas"), project / "web" / "avatars", project / "characters")
    assert registry.avatar(registry.get("jotah")) == "/avatars/jotah.vrm"


def test_characters_folder_serves_images_only_and_nothing_outside_it(project):
    with TestClient(app_for(project)) as client:
        ok = client.get("/characters/marina/a.JPG")
        assert ok.status_code == 200 and ok.content == b"\xff\xd8\xffa.JPG"
        assert ok.headers["content-type"] == "image/jpeg" and ok.headers["cache-control"] == "no-store"
        assert client.get("/characters/jotah/retrato.webp").headers["content-type"] == "image/webp"
        for path in ("/characters/marina/notas.txt", "/characters/marina", "/characters/marina/",
                     "/characters/..%2Fsecreto.jpg", "/characters/marina/..%2F..%2Fsecreto.jpg",
                     "/characters/%2e%2e/secreto.jpg", "/characters/nadie/x.jpg"):
            response = client.get(path)
            assert response.status_code == 404 and response.json() == {"error": "No encontrado"}, path
        assert client.get("/index.html").status_code == 200
    with TestClient(app_for(project, characters_dir=project / "no-existe")) as client:
        assert client.get("/characters/marina/a.JPG").status_code == 404
        assert [a["kind"] for a in client.get("/api/avatars").json()["avatars"]] == ["vrm", "orb", "procedural"]


def test_a_name_the_owner_chose_is_kept():
    from jotahcron import config as C
    defaults = json.loads(C.DEFAULT_PATH.read_text(encoding="utf-8"))
    mine = [dict(defaults["personas"]["list"][0], name="Joaquín")]
    upgraded = C.upgrade_personas(defaults, {"personas": {"list": mine}})["personas"]["list"]
    assert [(p["id"], p["name"]) for p in upgraded] == [("jota", "Joaquín")]
