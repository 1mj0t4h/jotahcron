import numpy as np
import pytest
from fastapi.testclient import TestClient

from fakes import FakeLLM, FakeMemory, FakeSocket, FakeSTT, FakeTTS, default_config, until
from jotahcron import text as T
from jotahcron.app import create_app
from jotahcron.hub import Hub
from jotahcron.session import Session

LONG = "Uno. Dos. Tres. Cuatro. Cinco. Seis. Siete. Ocho. Nueve. Diez."


@pytest.mark.parametrize("heard, stop", [
    ("No.", True), ("no", True), ("No, no.", True), ("¡Nooo!", True), ("No no no", True), ("Nov.", True),
    ("Nop", True), ("no sé", False), ("No, espera.", False), ("no no no no", False), ("", False), ("Mmm.", False),
    ("Ahora no.", False), ("noche", False),
])
def test_what_counts_as_the_stop_word(heard, stop):
    assert T.is_stop_word(heard) is stop


def test_where_the_hologram_itself_says_no():
    assert T.stop_word_spots("Claro que sí.") == []
    spots = T.stop_word_spots("No, no lo sé.")
    assert len(spots) == 2 and spots[0] == 0 and 0 < spots[1] < 0.5
    assert T.stop_word_spots("Lo vemos mañana, ¿no?")[0] > 0.8
    assert T.stop_word_spots("Es en noviembre.") == []


class Rig:
    def __init__(self, *, stt=None, llm=None, tts=None, config=None):
        self.cfg = default_config(config)
        self.hub = Hub()
        self.device, self.panel = FakeSocket(), FakeSocket()
        self.hub.add(self.device, "device")
        self.hub.add(self.panel, "panel")
        self.llm = llm or FakeLLM(LONG, delay=0.05, piece_chars=3)
        self.stt = stt or FakeSTT()
        self.memory = FakeMemory()
        self.session = Session(self.cfg, self.hub, self.llm, self.memory, stt=self.stt, tts=tts or FakeTTS())
        self.session.start()

    def chunks(self):
        return [m for m in self.panel.messages() if m["type"] in ("audio", "speak_text") and m.get("text")]

    def done(self):
        return self.panel.messages("assistant_done")

    async def answering(self, question="cuenta hasta diez"):
        await self.session.on_text(question, "panel")
        await until(lambda: self.chunks(), message="first chunk")
        turn = self.chunks()[0]["turn"]
        self.session.on_playback({"type": "playback", "turn": turn, "seq": 0, "event": "start"})
        return turn

    async def hear(self, *, during_reply=True, reason="vad", samples=16000):
        header = {"type": "utterance", "id": "u1", "sample_rate": 16000, "samples": samples, "reason": reason}
        if during_reply:
            header["during_reply"] = True
        calls = len(self.stt.calls)
        await self.session.on_utterance(header, np.zeros(samples, dtype="<i2").tobytes())
        await until(lambda: len(self.stt.calls) > calls and self.session._transcriptions == 0, message="stt")

    async def finished(self, count=1):
        await until(lambda: len(self.done()) >= count, message="assistant_done")
        self.session.on_playback({"type": "playback", "turn": self.done()[count - 1]["turn"], "event": "drained"})
        await until(lambda: self.session._turn is None, message="the reply ends")

    def nothing_shown(self, *texts):
        shown = [m.get("text", "") for m in self.panel.messages()]
        kept = [t.text for t in self.session.ram_turns()]
        return not any(text in item for text in texts for item in [*shown, *kept]) and self.memory.logged == []


@pytest.fixture
async def make_rig():
    rigs = []

    def build(**kw):
        rigs.append(Rig(**kw))
        return rigs[-1]

    yield build
    for rig in rigs:
        await rig.session.stop()


async def test_a_voice_starting_during_a_reply_interrupts_nothing(make_rig):
    rig = make_rig()
    turn = await rig.answering()
    await rig.session.on_vad(True)
    await rig.session.interrupt("barge_in")
    assert rig.session._turn is not None and rig.session._turn.id == turn and not rig.device.messages("interrupt")
    assert rig.session.state in ("thinking", "speaking")


@pytest.mark.parametrize("heard", ["", "Mmm.", "qué bonito día hace hoy", "no sé", "No, espera."])
async def test_anything_but_no_heard_during_a_reply_is_dropped_unseen(make_rig, heard):
    rig = make_rig(stt=FakeSTT(heard))
    turn = await rig.answering()
    await rig.hear()
    assert rig.session._turn is not None and rig.session._turn.id == turn and not rig.device.messages("interrupt")
    assert len(rig.llm.calls) == 1 and len(rig.panel.messages("transcript")) == 1 and not rig.panel.messages("error")
    if heard:
        assert rig.nothing_shown(heard)
    await rig.finished()
    assert rig.done()[0]["interrupted"] is False


@pytest.mark.parametrize("heard", ["No.", "No, no.", "¡No!"])
async def test_a_clear_no_stops_the_reply(make_rig, heard):
    rig = make_rig(stt=FakeSTT(heard))
    turn = await rig.answering()
    await rig.hear()
    assert rig.device.messages("interrupt") == [{"type": "interrupt", "turn": turn}]
    await until(lambda: rig.done() and rig.session._turn is None, message="interrupted")
    assert rig.done()[0]["interrupted"] is True and rig.session.state == "idle"
    assert len(rig.llm.calls) == 1 and rig.nothing_shown(heard)
    metrics = rig.panel.messages("metrics")[-1]
    assert metrics["interrupted"] is True and metrics["stopped_by"] == "stop_word"
    assert [t.text for t in rig.session.ram_turns()] == ["cuenta hasta diez", "Uno."]


async def test_the_characters_own_no_coming_back_is_not_a_stop(make_rig):
    rig = make_rig(stt=FakeSTT("No."), llm=FakeLLM("No, no lo sé. Pero lo miramos mañana con calma.", delay=0.05,
                                                     piece_chars=3))
    turn = await rig.answering()
    await rig.hear()
    assert rig.session._turn is not None and rig.session._turn.id == turn and not rig.device.messages("interrupt")
    await rig.finished()
    assert rig.done()[0]["interrupted"] is False


async def test_a_no_the_character_says_later_in_the_chunk_does_not_shield_the_persons_no(make_rig):
    rig = make_rig(stt=FakeSTT("No."), llm=FakeLLM("Claro, lo vemos mañana sin prisa, ¿no?", delay=0.01),
                   tts=FakeTTS(seconds_per_char=0.1))
    turn = await rig.answering()
    await rig.hear()
    assert rig.device.messages("interrupt") == [{"type": "interrupt", "turn": turn}]


async def test_outside_a_reply_everything_is_heard_as_before(make_rig):
    rig = make_rig(stt=FakeSTT("no", "quiero hablar de mi perro"), llm=FakeLLM())
    await rig.hear(during_reply=False)
    await rig.finished()
    assert rig.llm.calls[0][-1]["content"] == "no"
    await until(lambda: rig.session.state == "idle", message="idle")
    await rig.hear(during_reply=False, samples=8000)
    await until(lambda: len(rig.done()) == 2, message="answered again")
    assert rig.llm.calls[1][-1]["content"].startswith("quiero hablar de mi perro")
    assert [m["text"] for m in rig.panel.messages("transcript")] == ["no", "quiero hablar de mi perro"]


async def test_a_no_flagged_during_a_reply_that_already_ended_is_dropped(make_rig):
    rig = make_rig(stt=FakeSTT("No."), llm=FakeLLM())
    await rig.session.on_text("hola", "panel")
    await rig.finished()
    await rig.hear(during_reply=True)
    assert len(rig.llm.calls) == 1 and [m["text"] for m in rig.panel.messages("transcript")] == ["hola"]


async def test_a_no_still_being_transcribed_stops_only_the_reply_it_was_said_over(make_rig):
    rig = make_rig(stt=FakeSTT("No.", delay=0.5), llm=FakeLLM(LONG, LONG, delay=0.05, piece_chars=3))
    first = await rig.answering()
    header = {"type": "utterance", "id": "u1", "sample_rate": 16000, "samples": 8000, "reason": "vad",
              "during_reply": True}
    await rig.session.on_utterance(header, np.zeros(8000, dtype="<i2").tobytes())
    await rig.session.on_text("y ahora otra cosa", "panel")
    await until(lambda: len(rig.llm.calls) == 2, message="the typed question")
    second = rig.session._turn.id
    await until(lambda: rig.stt.calls and rig.session._transcriptions == 0, message="stt")
    assert rig.device.messages("interrupt") == [{"type": "interrupt", "turn": first}]
    assert rig.session._turn is not None and rig.session._turn.id == second


async def test_keys_and_the_panel_still_interrupt(make_rig):
    rig = make_rig(stt=FakeSTT("y ahora dime otra cosa"))
    turn = await rig.answering()
    await rig.session.interrupt("ptt")
    assert rig.device.messages("interrupt") == [{"type": "interrupt", "turn": turn}]
    await rig.hear(during_reply=False, reason="ptt")
    await until(lambda: len(rig.llm.calls) == 2, message="the push-to-talk question")
    assert rig.llm.calls[1][-1]["content"].startswith("y ahora dime otra cosa")
    second = rig.session._turn.id
    await rig.session.interrupt("button")
    assert {"type": "interrupt", "turn": second} in rig.device.messages("interrupt")


async def test_push_to_talk_during_a_reply_is_explicit(make_rig):
    rig = make_rig(stt=FakeSTT("cambia de tema"))
    await rig.answering()
    await rig.hear(during_reply=True, reason="ptt")
    await until(lambda: len(rig.llm.calls) == 2, message="answered")
    assert rig.llm.calls[1][-1]["content"].startswith("cambia de tema")


async def test_typing_during_a_reply_interrupts_as_before(make_rig):
    rig = make_rig()
    await rig.answering()
    await rig.session.on_text("¿me oyes?", "panel")
    await until(lambda: len(rig.llm.calls) == 2, message="the typed question")
    assert rig.done()[0]["interrupted"] is True


async def test_browser_recognition_follows_the_same_rule(make_rig):
    rig = make_rig()
    turn = await rig.answering()
    await rig.session.on_text("hola qué tal", "browser_stt", during_reply=True)
    await rig.session.on_text("pues mira", "browser_stt")
    assert rig.session._turn is not None and not rig.device.messages("interrupt") and len(rig.llm.calls) == 1
    assert rig.nothing_shown("hola qué tal", "pues mira")
    await rig.session.on_text("No.", "browser_stt", during_reply=True)
    assert rig.device.messages("interrupt") == [{"type": "interrupt", "turn": turn}]


async def test_with_barge_in_off_not_even_no_stops_it(make_rig):
    rig = make_rig(stt=FakeSTT("No."), config={"audio": {"barge_in": False}})
    turn = await rig.answering()
    await rig.session.on_utterance({"type": "utterance", "sample_rate": 16000, "samples": 1600, "reason": "vad",
                                    "during_reply": True}, np.zeros(1600, dtype="<i2").tobytes())
    await rig.session.on_text("No.", "browser_stt", during_reply=True)
    assert rig.stt.calls == [] and not rig.device.messages("interrupt") and rig.session._turn.id == turn


async def test_the_earlier_rule_stays_behind_its_switch(make_rig):
    rig = make_rig(config={"audio": {"stop_word_only": False}})
    turn = await rig.answering()
    await rig.session.on_vad(True)
    assert rig.device.messages("interrupt") == [{"type": "interrupt", "turn": turn}]


def test_the_device_flag_reaches_the_session_over_the_socket(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>holo</title>", encoding="utf-8")
    llm = FakeLLM(LONG, delay=0.05, piece_chars=3)
    app = create_app(default_config(), llm=llm, stt=FakeSTT("No."), tts=FakeTTS(), memory=FakeMemory(),
                     warmup=False, web_dir=tmp_path)
    with TestClient(app) as client, client.websocket_connect("/ws?role=device") as device:
        assert device.receive_json()["type"] == "hello"
        device.send_json({"type": "text", "text": "cuenta", "source": "panel"})
        while True:
            message = device.receive()
            if message.get("text") and '"type": "audio"' in message["text"]:
                break
        device.send_json({"type": "text", "text": "No.", "source": "browser_stt", "during_reply": True})
        while True:
            message = device.receive()
            if message.get("text") and '"type": "interrupt"' in message["text"]:
                break
