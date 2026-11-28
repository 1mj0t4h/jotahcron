import asyncio
import json

import httpx
import numpy as np
import pytest

from fakes import FakeLLM, FakeMemory, FakeSocket, FakeSTT, FakeTTS, make_config, until
from jotahcron import session as session_module
from jotahcron.hub import Hub
from jotahcron.llm import LLMUnavailable, OllamaClient
from jotahcron.session import FALLBACK_LINE, FORGET_CANCELLED_LINE, Session


class Rig:
    def __init__(self, *, llm=None, stt=None, tts="default", memory=None, device=True, config=None):
        self.cfg = make_config(config)
        self.hub = Hub()
        self.device, self.panel = FakeSocket(), FakeSocket()
        if device:
            self.hub.add(self.device, "device")
        self.hub.add(self.panel, "panel")
        self.llm = llm or FakeLLM()
        self.stt = stt
        self.tts = FakeTTS() if tts == "default" else tts
        self.memory = memory or FakeMemory()
        self.session = Session(self.cfg, self.hub, self.llm, self.memory, stt=self.stt, tts=self.tts)
        self.session.start()

    def chunks(self, turn=None):
        return [m for m in self.panel.messages() if m["type"] in ("audio", "speak_text")
                and (turn is None or m["turn"] == turn)]

    def done(self):
        return self.panel.messages("assistant_done")

    def drain(self, turn):
        self.session.on_playback({"type": "playback", "turn": turn, "event": "drained"})

    async def finish(self, count=1):
        await until(lambda: len(self.done()) >= count, message="assistant_done")
        self.drain(self.done()[count - 1]["turn"])
        await until(lambda: self.session.state == "idle" and self.session._turn is None, message="idle")

    def utterance(self, samples=16000):
        header = {"type": "utterance", "id": "u1", "sample_rate": 16000, "samples": samples, "reason": "vad"}
        return header, np.zeros(samples, dtype="<i2").tobytes()

    def logged(self, role=None):
        return [(p, r, t) for p, r, t in self.memory.logged if role is None or r == role]


@pytest.fixture
async def make_rig():
    rigs = []

    def build(**kw):
        rigs.append(Rig(**kw))
        return rigs[-1]

    yield build
    for rig in rigs:
        await rig.session.stop()


async def test_normal_turn_streams_ordered_audio_and_logs_both_sides(make_rig):
    rig = make_rig()
    await rig.session.on_text("hola", "panel")
    await rig.finish()

    chunks = rig.chunks()
    assert [c["seq"] for c in chunks] == list(range(len(chunks)))
    assert [c["last"] for c in chunks] == [False] * (len(chunks) - 1) + [True]
    assert " ".join(c["text"] for c in chunks) == "Hola. ¿Qué tal estás?"
    frames = rig.device.frames
    for i, frame in enumerate(frames):
        if isinstance(frame, str) and json.loads(frame)["type"] == "audio":
            assert isinstance(frames[i + 1], bytes) and len(frames[i + 1]) == json.loads(frame)["bytes"]
            assert frames[i + 1][:4] == b"RIFF"
    assert all(c["bytes"] == 0 for c in chunks if c["type"] == "audio")
    assert not any(isinstance(f, bytes) for f in rig.panel.frames)
    states = [m["state"] for m in rig.panel.messages("state")]
    assert states == ["thinking", "speaking", "idle"]
    assert len(rig.panel.messages("metrics")) == 1
    assert rig.logged() == [("invitado", "user", "hola"), ("invitado", "assistant", "Hola. ¿Qué tal estás?")]
    assert rig.panel.messages("transcript")[0]["text"] == "hola"


async def test_tts_runs_while_the_model_is_still_generating(make_rig):
    rig = make_rig(llm=FakeLLM("Primera frase. Y una segunda frase bastante más larga que tarda en llegar.",
                          delay=0.03, piece_chars=3))
    await rig.session.on_text("hola", "panel")
    await until(lambda: rig.chunks(), message="first chunk")
    assert rig.llm.finished == 0
    await rig.finish()
    assert rig.chunks()[0]["text"] == "Primera frase."


async def test_long_first_sentence_leaves_early_at_a_comma(make_rig):
    reply = "Me parece una idea estupenda, y creo que deberías intentarlo cuanto antes y sin miedo. Ánimo."
    rig = make_rig(llm=FakeLLM(reply))
    await rig.session.on_text("¿qué te parece?", "panel")
    await rig.finish()
    assert [c["text"] for c in rig.chunks()] == ["Me parece una idea estupenda,",
                                                 "y creo que deberías intentarlo cuanto antes y sin miedo.", "Ánimo."]


async def test_metrics_event_carries_the_timings(make_rig):
    rig = make_rig()
    await rig.session.on_text("hola", "panel")
    await rig.finish()
    (metrics,) = rig.panel.messages("metrics")
    for key in ("recall_ms", "llm_first_token_ms", "tts_first_audio_ms", "to_first_audio_ms", "turn_ms"):
        assert isinstance(metrics[key], int), key
    assert metrics["model"] == "fake-1b" and metrics["interrupted"] is False


async def test_barge_in_cancels_the_stream_and_logs_only_what_was_played(make_rig):
    rig = make_rig(llm=FakeLLM("Uno. Dos. Tres. Cuatro. Cinco. Seis. Siete. Ocho.", delay=0.05, piece_chars=3))
    await rig.session.on_text("cuenta", "panel")
    await until(lambda: rig.chunks(), message="first chunk")
    turn = rig.chunks()[0]["turn"]
    rig.session.on_playback({"type": "playback", "turn": turn, "seq": 0, "event": "start"})
    await rig.session.on_vad(True)

    await until(lambda: rig.done(), message="assistant_done")
    assert rig.session.state == "listening"
    assert rig.device.messages("interrupt") == [{"type": "interrupt", "turn": turn}]
    assert rig.done()[0]["interrupted"] is True
    await until(lambda: rig.llm.cancelled == 1, message="LLM stream cancelled")
    spoken = len(rig.tts.texts)
    await asyncio.sleep(0.3)
    assert len(rig.tts.texts) == spoken
    assert rig.logged("assistant") == [("invitado", "assistant", "Uno.")]
    assert rig.panel.messages("metrics")[0]["interrupted"] is True


async def test_interrupt_button_goes_idle(make_rig):
    rig = make_rig(llm=FakeLLM("Uno. Dos. Tres. Cuatro. Cinco.", delay=0.05, piece_chars=3))
    await rig.session.on_text("cuenta", "panel")
    await until(lambda: rig.chunks(), message="first chunk")
    await rig.session.interrupt("button")
    await until(lambda: rig.session._turn is None and rig.done(), message="interrupted")
    assert rig.session.state == "idle"
    assert rig.logged("assistant") == []


async def test_barge_in_disabled_keeps_talking(make_rig):
    rig = make_rig(llm=FakeLLM("Uno. Dos. Tres.", delay=0.02, piece_chars=3), config={"audio": {"barge_in": False}})
    await rig.session.on_text("cuenta", "panel")
    await until(lambda: rig.chunks(), message="first chunk")
    await rig.session.on_vad(True)
    await rig.session.interrupt("barge_in")
    await rig.finish()
    assert rig.done()[0]["interrupted"] is False and not rig.device.messages("interrupt")


async def test_half_duplex_ignores_voice_while_speaking(make_rig):
    stt = FakeSTT("esto no debería oírse")
    rig = make_rig(stt=stt, llm=FakeLLM("Uno. Dos. Tres.", delay=0.02), config={"audio": {"half_duplex": True}})
    await rig.session.on_text("cuenta", "panel")
    await until(lambda: rig.session.state == "speaking", message="speaking")
    await rig.session.on_vad(True)
    await rig.session.on_utterance(*rig.utterance())
    await rig.finish()
    assert stt.calls == [] and len(rig.llm.calls) == 1


async def test_echo_of_the_hologram_is_dropped(make_rig):
    reply = "Hola Mario, qué alegría verte por aquí otra vez. Cuéntame qué tal te ha ido el día."
    stt = FakeSTT("hola mario que alegria verte por aqui otra vez")
    rig = make_rig(stt=stt, llm=FakeLLM(reply), config={"audio": {"barge_in": False}})
    await rig.session.on_text("hola", "panel")
    await until(lambda: len(rig.chunks()) == 2, message="whole reply sent")
    await rig.session.on_utterance(*rig.utterance())
    await until(lambda: stt.calls, message="transcription")
    await rig.finish()
    assert len(rig.llm.calls) == 1
    assert rig.done()[0]["interrupted"] is False


async def test_echo_right_after_speaking_is_dropped_but_real_speech_is_not(make_rig):
    stt = FakeSTT("hola que tal estas", "quiero hablar de mi perro")
    rig = make_rig(stt=stt)
    await rig.session.on_text("hola", "panel")
    await rig.finish()
    await rig.session.on_utterance(*rig.utterance(8000))
    await until(lambda: len(stt.calls) == 1 and rig.session.state == "idle", message="echo dropped")
    assert len(rig.llm.calls) == 1
    await rig.session.on_utterance(*rig.utterance(8000))
    await rig.finish(2)
    assert len(rig.llm.calls) == 2
    assert rig.llm.calls[1][-1]["content"].startswith("quiero hablar de mi perro")


async def test_a_voice_sample_the_microphone_overhears_is_echo(make_rig):
    stt = FakeSTT("hola soy mateo así suena mi voz cuando hablamos", "quiero hablar de mi perro")
    rig = make_rig(stt=stt)
    await rig.session.voice_sample("mateo")
    await rig.session.on_utterance(*rig.utterance(8000))
    await until(lambda: len(stt.calls) == 1 and rig.session.state == "idle", message="sample dropped")
    assert rig.llm.calls == [] and rig.session.person.name != "Mateo"
    await rig.session.on_utterance(*rig.utterance(8000))
    await rig.finish()
    assert rig.llm.calls[0][-1]["content"].startswith("quiero hablar de mi perro")


async def test_utterance_while_thinking_interrupts_and_is_merged(make_rig):
    llm = FakeLLM("Esta respuesta es muy larga y tarda tanto en llegar que nadie la escuchará entera, la verdad.",
                  "Vale, te escucho.", delay=0.05, piece_chars=2)
    rig = make_rig(llm=llm)
    await rig.session.on_text("hola", "panel")
    await until(lambda: llm.calls and rig.session.state == "thinking", message="thinking")
    await rig.session.on_text("¿me oyes?", "panel")
    await rig.finish(2)
    assert rig.done()[0]["interrupted"] is True and rig.done()[0]["text"] == ""
    assert llm.cancelled == 1
    last_user = llm.calls[1][-1]
    assert last_user["role"] == "user" and last_user["content"].startswith("hola\n¿me oyes?\n\n<contexto>")
    assert rig.logged("user") == [("invitado", "user", "hola"), ("invitado", "user", "¿me oyes?")]
    assert [t for t in rig.logged("assistant")] == [("invitado", "assistant", "Vale, te escucho.")]


async def test_forget_with_spoken_confirmation(make_rig):
    memory = FakeMemory()
    rig = make_rig(memory=memory)
    await rig.session.on_text("me gusta el jazz", "panel")
    await rig.finish()
    await rig.session.on_text("olvida todo lo que sabes", "panel")
    await rig.finish(2)
    assert rig.done()[1]["text"] == "¿Seguro que quieres que lo olvide todo?"
    await rig.session.on_text("sí, hazlo", "panel")
    await rig.finish(3)

    assert memory.forget_calls == [("invitado", "olvida todo lo que sabes", None),
                                   ("invitado", "olvida todo lo que sabes", "tok-1")]
    assert rig.done()[2]["text"] == "Listo, lo he olvidado todo."
    forgotten = rig.panel.messages("memory")
    assert forgotten[-1]["event"] == "forgotten" and forgotten[-1]["count"] == 2
    assert all("olvida" not in text and "hazlo" not in text for _, _, text in memory.logged)
    assert rig.session._history == []
    assert len(rig.llm.calls) == 1
    await rig.session.on_text("hola de nuevo", "panel")
    await rig.finish(4)
    assert [m["role"] for m in rig.llm.calls[1]] == ["system", "user"]


async def test_forget_cancelled_by_a_spoken_no(make_rig):
    memory = FakeMemory()
    rig = make_rig(memory=memory)
    await rig.session.on_text("olvida todo", "panel")
    await rig.finish()
    await rig.session.on_text("no, mejor no", "panel")
    await rig.finish(2)
    assert rig.done()[1]["text"] == FORGET_CANCELLED_LINE
    assert len(memory.forget_calls) == 1


async def test_forget_last_drops_those_turns_from_the_history(make_rig):
    rig = make_rig()
    await rig.session.on_text("mi clave es 1234", "panel")
    await rig.finish()
    await rig.session.on_text("olvida eso", "panel")
    await rig.finish(2)
    assert rig.session._history == []
    assert rig.panel.messages("memory")[-1] == {"type": "memory", "event": "forgotten", "count": 2, "items": [],
                                                "memories": 0, "turns": 2}


async def test_confirmation_lapses_when_the_answer_is_neither_yes_nor_no(make_rig):
    memory = FakeMemory()
    rig = make_rig(memory=memory)
    await rig.session.on_text("olvida todo", "panel")
    await rig.finish()
    await rig.session.on_text("¿qué tiempo hace?", "panel")
    await rig.finish(2)
    assert len(memory.forget_calls) == 1 and len(rig.llm.calls) == 1
    assert rig.session._pending_forget is None


async def test_identity_switch_adopts_the_guest(make_rig):
    memory = FakeMemory()
    rig = make_rig(memory=memory)
    await rig.session.on_text("hola", "panel")
    await rig.finish()
    await rig.session.on_text("me llamo Ana", "panel")
    await rig.finish(2)

    assert memory.adopted == ["ana"]
    assert rig.session.person.id == "ana"
    assert rig.panel.messages("person")[-1]["person"]["name"] == "Ana"
    assert rig.logged()[-2:] == [("ana", "user", "me llamo Ana"), ("ana", "assistant", "Hola. ¿Qué tal estás?")]
    first_system, second_system = rig.llm.calls[0][0]["content"], rig.llm.calls[1][0]["content"]
    assert "Aún no sabes con quién hablas" in first_system
    assert "Hablas con Ana." in second_system and "Aún no sabes" not in second_system
    assert [m["content"].split("\n\n")[0] for m in rig.llm.calls[1][1:]] == ["hola", "Hola. ¿Qué tal estás?",
                                                                              "me llamo Ana"]


async def test_without_tts_the_device_gets_speak_text(make_rig):
    rig = make_rig(tts=None)
    await rig.session.on_text("hola", "panel")
    await rig.finish()
    chunks = rig.chunks()
    assert chunks and all(c["type"] == "speak_text" for c in chunks)
    assert chunks[-1]["last"] is True
    assert not any(isinstance(f, bytes) for f in rig.device.frames)


async def test_tts_failure_reports_once_and_falls_back_to_speak_text(make_rig):
    rig = make_rig(tts=FakeTTS(fail=True))
    await rig.session.on_text("hola", "panel")
    await rig.finish()
    errors = rig.panel.messages("error")
    assert [e["code"] for e in errors] == ["tts_failed"]
    assert all(c["type"] == "speak_text" for c in rig.chunks())


async def test_ollama_down_reports_and_speaks_a_fallback(make_rig):
    rig = make_rig(llm=FakeLLM(LLMUnavailable("No pude conectar con Ollama en http://127.0.0.1:11434")))
    reply, turn, error = await rig.session.chat("hola")
    assert error and "Ollama" in error
    assert reply == FALLBACK_LINE
    assert [e["code"] for e in rig.panel.messages("error")] == ["ollama_down"]
    assert any(c["type"] == "audio" for c in rig.chunks(turn))
    assert rig.logged("assistant") == []
    rig.drain(turn)
    await until(lambda: rig.session.state == "idle", message="idle")
    reply, _, error = await rig.session.chat("¿y ahora?")
    assert error is None and reply == "Hola. ¿Qué tal estás?"


async def test_without_a_device_every_sentence_counts_as_played(make_rig):
    rig = make_rig(device=False)
    reply, turn, error = await rig.session.chat("hola")
    assert (reply, error) == ("Hola. ¿Qué tal estás?", None)
    await until(lambda: rig.session.state == "idle", message="idle")
    assert rig.logged("assistant") == [("invitado", "assistant", "Hola. ¿Qué tal estás?")]


async def test_device_that_never_reports_drained_times_out(make_rig, monkeypatch):
    monkeypatch.setattr(session_module, "PLAYBACK_MARGIN_S", 0.05)
    rig = make_rig()
    await rig.session.on_text("hola", "panel")
    await until(lambda: rig.done(), message="assistant_done")
    assert rig.session.state == "speaking"
    await until(lambda: rig.session.state == "idle", timeout=2, message="idle after timeout")


async def test_say_speaks_without_the_model_or_the_log(make_rig):
    rig = make_rig()
    await rig.session.say("Hola. Esto es una prueba.")
    await rig.finish()
    assert [c["text"] for c in rig.chunks()] == ["Hola.", "Esto es una prueba."]
    assert rig.llm.calls == [] and rig.memory.logged == [] and not rig.panel.messages("metrics")


async def test_idle_consolidation_runs_after_quiet(make_rig):
    memory = FakeMemory(extracted=["Le gusta el jazz."])
    rig = make_rig(memory=memory, config={"memory": {"consolidate_idle_s": 0.05}})
    await rig.session.on_text("me gusta el jazz", "panel")
    await rig.finish()
    await until(lambda: memory.consolidated == ["invitado"], message="consolidation")
    added = rig.panel.messages("memory")[-1]
    assert added["event"] == "added" and added["items"][0]["text"] == "Le gusta el jazz."


async def test_activity_cancels_idle_consolidation(make_rig):
    memory = FakeMemory(consolidate_delay=0.5)
    rig = make_rig(memory=memory, config={"memory": {"consolidate_idle_s": 0.0}})
    await rig.session.on_text("hola", "panel")
    await rig.finish()
    await asyncio.sleep(0.1)
    await rig.session.on_vad(True)
    await until(lambda: memory.consolidate_cancelled == 1, message="cancelled consolidation")
    assert memory.consolidated == []


async def test_shutdown_consolidates_pending_turns(make_rig):
    memory = FakeMemory()
    rig = make_rig(memory=memory)
    await rig.session.on_text("hola", "panel")
    await rig.finish()
    await rig.session.stop()
    assert memory.consolidated == ["invitado"]


async def test_history_is_restored_at_start_and_on_switch(make_rig):
    memory = FakeMemory()
    ana = memory.get_or_create_person("Ana")
    await memory.log_turn(ana.id, "user", "me encanta el mar")
    await memory.log_turn(ana.id, "assistant", "Qué bonito.")
    await memory.log_turn("invitado", "user", "soy un invitado")
    await memory.log_turn("invitado", "assistant", "Encantada.")
    rig = make_rig(memory=memory)
    await rig.session.chat("hola")
    assert [m["content"] for m in rig.llm.calls[0][1:3]] == ["soy un invitado", "Encantada."]
    await rig.session.activate(ana)
    await rig.session.chat("¿te acuerdas?")
    assert [m["content"] for m in rig.llm.calls[1][1:3]] == ["me encanta el mar", "Qué bonito."]
    assert "Hablas con Ana." in rig.llm.calls[1][0]["content"]


async def test_provider_calls_never_overlap_even_across_interrupted_turns(make_rig):
    stt = FakeSTT("primera cosa que digo", "segunda cosa que digo", delay=0.1)
    tts = FakeTTS(delay=0.15)
    rig = make_rig(stt=stt, tts=tts, llm=FakeLLM("Uno. Dos. Tres.", "Cuatro. Cinco."))
    await rig.session.on_utterance(*rig.utterance())
    await rig.session.on_utterance(*rig.utterance())
    await until(lambda: len(rig.llm.calls) == 2, message="two turns")
    await rig.finish(2)
    assert stt.max_active == 1 and tts.max_active == 1


async def test_warm_up_primes_the_stable_prefix(make_rig):
    memory = FakeMemory(profile={"ana": ["Vive en Lima."]})
    ana = memory.get_or_create_person("Ana")
    rig = make_rig(memory=memory)
    await rig.session.activate(ana)
    await until(lambda: rig.llm.warmups, message="warm-up")
    (messages,) = rig.llm.warmups
    assert messages[0]["role"] == "system" and "Vive en Lima." in messages[0]["content"]
    await rig.session.chat("hola")
    assert rig.llm.calls[0][0] == messages[0]
    rig.drain(rig.done()[-1]["turn"])
    await until(lambda: len(rig.llm.warmups) == 2, message="re-prime after the turn")
    assert rig.llm.warmups[1] == [messages[0], {"role": "user", "content": "hola"},
                                  {"role": "assistant", "content": "Hola. ¿Qué tal estás?"}]


async def test_warm_up_anticipates_the_block_cut_of_the_next_turn(make_rig):
    rig = make_rig(config={"memory": {"history_turns": 6}})
    for text in ("uno", "dos", "tres"):
        await rig.session.chat(text)
        rig.drain(rig.done()[-1]["turn"])
        await until(lambda: rig.session.state == "idle" and rig.session._turn is None, message="idle")
    await until(lambda: len(rig.llm.warmups) == 3, message="re-prime after the third turn")
    primed = rig.llm.warmups[-1]
    assert [m["content"] for m in primed[1:]] == ["tres", "Hola. ¿Qué tal estás?"]
    await rig.session.chat("cuatro")
    request = rig.llm.calls[-1]
    assert request[: len(primed)] == primed
    assert len(request) == len(primed) + 1 and request[-1]["content"].startswith("cuatro")


async def test_consolidation_is_followed_by_a_warm_up(make_rig):
    memory = FakeMemory(extracted=["Le gusta el jazz."])
    rig = make_rig(memory=memory, config={"memory": {"consolidate_idle_s": 0.05}})
    await rig.session.on_text("me gusta el jazz", "panel")
    await rig.finish()
    await until(lambda: memory.consolidated == ["invitado"], message="consolidation")
    await until(lambda: len(rig.llm.warmups) == 2, message="warm-up after consolidation")


class _SlowOllamaStream(httpx.AsyncByteStream):
    def __init__(self):
        self.closed = False
        self.sent = 0

    async def __aiter__(self):
        for i in range(200):
            await asyncio.sleep(0.02)
            self.sent += 1
            yield (json.dumps({"message": {"content": f"Frase número {i}. "}, "done": False}) + "\n").encode()

    async def aclose(self):
        self.closed = True


async def test_interrupt_closes_the_real_ollama_http_stream(make_rig):
    stream = _SlowOllamaStream()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["completion"]})
        assert request.url.path == "/api/chat"
        return httpx.Response(200, stream=stream)

    cfg = make_config({"llm": {"chat_model": "fake:1b"}})
    client = OllamaClient(cfg)
    client._http = httpx.AsyncClient(base_url="http://ollama.test", transport=httpx.MockTransport(handler))
    rig = make_rig(llm=client)
    await rig.session.on_text("cuenta sin parar", "panel")
    await until(lambda: rig.chunks(), message="first chunk")
    await rig.session.interrupt("button")
    await until(lambda: stream.closed, timeout=2, message="HTTP stream closed")
    sent = stream.sent
    await asyncio.sleep(0.2)
    assert stream.sent == sent
    await client.aclose()


@pytest.mark.parametrize("muted", [False, True])
async def test_browser_recognition_is_echo_guarded_like_the_microphone(make_rig, muted):
    rig = make_rig(llm=FakeLLM("Hola Mario, qué alegría verte por aquí otra vez. ¿Qué tal todo?", delay=0.01),
              config={"audio": {"half_duplex": muted}})
    await rig.session.on_text("hola", "panel")
    await until(lambda: rig.session.state == "speaking", message="speaking")
    await rig.session.on_text("hola mario que alegria verte", "browser_stt")
    await rig.finish()
    assert len(rig.llm.calls) == 1
