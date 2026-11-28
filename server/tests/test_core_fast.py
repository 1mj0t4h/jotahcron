import asyncio
import json
import random
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fakes import FakeLLM, FakeMemory, FakeSocket, FakeSTT, FakeTTS, default_config, until
from jotahcron import text as T
from jotahcron.app import create_app
from jotahcron.hub import Hub
from jotahcron.session import Session

ROOT = Path(__file__).resolve().parents[2]
ANSWER = "Claro que sí, la capital de Italia es Roma. ¿Quieres saber algo más de ella?"


def pieces(text, *, step=None, seed=0, **kw):
    splitter, out, i, rng = T.PieceSplitter(**kw), [], 0, random.Random(seed)
    while i < len(text):
        n = step or rng.randint(1, 6)
        out += splitter.feed(text[i : i + n])
        i += n
    return out + splitter.flush()


REPLIES = [
    ANSWER,
    "La capital de Italia es Roma, una ciudad llena de historia. ¿Quieres saber algo más de ella?",
    "Para dormir mejor te recomiendo apagar las pantallas una hora antes y mantener un horario fijo.",
    "¡Claro! Puedes preparar una ensalada con tomate y queso fresco, que es rápida y ligera.",
    "Los gatos duermen entre doce y dieciséis horas al día porque conservan energía para cazar.",
    "El Sr. López vive en Nueva York desde hace 1 500 días, más o menos.",
    "¿Sabías que los gatos pueden saltar hasta seis veces su altura? Es increíble.",
    "Bueno... no sé qué decirte sobre eso, pero puedo intentarlo.",
    "Una idea rápida es hacer unos tacos de pollo con aguacate y un poco de limón para la cena.",
]


@pytest.mark.parametrize("reply", REPLIES)
def test_pieces_put_together_are_the_reply_and_do_not_depend_on_the_streaming(reply):
    first = pieces(reply, step=1)
    assert " ".join(first) == " ".join(reply.split())
    for seed in range(4):
        assert pieces(reply, seed=seed) == first


@pytest.mark.parametrize("reply", REPLIES)
def test_a_piece_is_open_exactly_when_it_does_not_end_its_sentence(reply):
    out = pieces(reply)
    assert sum(not p.open for p in out) == len(T.split_sentences(reply))
    for piece in out:
        assert piece.open == (piece.rstrip(T.CLOSERS)[-1] not in T.TERMINATORS)
    assert not out[-1].open


def test_the_first_piece_leaves_after_a_few_words():
    assert pieces(ANSWER)[0] == "Claro que sí,"
    assert pieces(REPLIES[3])[:2] == ["¡Claro!", "Puedes preparar una ensalada"]
    assert pieces(REPLIES[1])[0] == "La capital de Italia"
    first = pieces("Te cuento una cosa muy curiosa sobre los pulpos del Atlántico norte.")[0]
    assert first.open and 2 <= len(first.split()) <= 6


def test_the_first_piece_is_out_as_soon_as_the_next_word_is_known():
    splitter = T.PieceSplitter()
    assert splitter.feed("Para dormir mejor") == []
    assert splitter.feed(",") == []
    assert splitter.feed(" ") == ["Para dormir mejor,"]


@pytest.mark.parametrize("reply, forbidden", [
    ("Vamos a ver la casa de la playa que tiene un jardín enorme y bonito.", ("la", "de", "que", "y", "un")),
    ("El Sr. López y la Dra. Ruiz llegaron ayer muy cansados del viaje largo.", ("Sr.", "Dra.", "y")),
    ("Me mudé a Nueva York con María José para trabajar en un banco grande.", ("Nueva", "María")),
    ("Eso cuesta 1 500 pesos o entre dos y tres mil dólares según la tienda.", ("1", "dos", "entre")),
    ("¿Quieres que te cuente una historia muy larga sobre los dragones del norte?", ()),
])
def test_a_piece_never_ends_where_a_speaker_would_not_stop(reply, forbidden):
    out = pieces(reply)
    for piece in out[:-1]:
        last = piece.split()[-1].rstrip(",;:")
        assert last not in forbidden and last.lower() not in T.NO_END_WORDS, out
    if reply.startswith("¿"):
        assert out[0].endswith("?")


def test_later_pieces_go_by_clauses_and_long_clauses_before_a_pause_word():
    reply = ("Claro que sí, mira. Primero puedes leer un libro tranquilo, luego escuchar algo de música suave y "
             "después meditar un rato en silencio para relajarte por completo antes de dormir esta noche.")
    out = pieces(reply)
    assert "Primero puedes leer un libro tranquilo," in out
    assert all(len(p.split()) <= 16 for p in out)


def test_the_tts_text_of_an_open_piece_keeps_its_voice_up():
    assert T.open_for_speech("La capital de Italia es Roma") == "La capital de Italia es Roma,"
    assert T.open_for_speech("es Roma,") == "es Roma,"
    assert T.open_for_speech("Puedes preparar una ensalada", "") == "Puedes preparar una ensalada"


@pytest.mark.parametrize("heard, end", [
    ("¿Cuál es la capital de Italia?", T.COMPLETE), ("Dame una idea rápida para cenar.", T.COMPLETE),
    ("¿Qué hora es?", T.COMPLETE), ("No.", T.COMPLETE), ("Sí, claro.", T.COMPLETE), ("Hola.", T.COMPLETE),
    ("Marina.", T.COMPLETE), ("Gracias.", T.COMPLETE),
    ("Cuéntame algo sobre los", T.INCOMPLETE), ("Cuéntame algo sobre los.", T.INCOMPLETE),
    ("Quiero saber cuál es la capital de", T.INCOMPLETE), ("Me gustaría ir a la playa y", T.INCOMPLETE),
    ("Quiero saber,", T.INCOMPLETE), ("Pues...", T.INCOMPLETE), ("Oye.", T.INCOMPLETE), ("Mira esto.", T.INCOMPLETE),
    ("", T.UNSURE),
])
def test_how_a_provisional_transcript_ends(heard, end):
    assert T.utterance_end(heard, {"marina", "jota"}) == end


class Rig:
    def __init__(self, *, stt=None, llm=None, tts=None, config=None):
        audio = {"reaction_chance": 1.0, "reaction_delay_ms": 40}
        self.cfg = default_config({"audio": audio, **(config or {})} if not (config or {}).get("audio")
                                  else {**config, "audio": {**audio, **config["audio"]}})
        self.hub = Hub()
        self.device, self.panel = FakeSocket(), FakeSocket()
        self.device_conn = self.hub.add(self.device, "device")
        self.hub.add(self.panel, "panel")
        self.llm = llm or FakeLLM(ANSWER, delay=0.01, piece_chars=3)
        self.stt = stt or FakeSTT()
        self.tts = tts or FakeTTS()
        self.memory = FakeMemory()
        self.session = Session(self.cfg, self.hub, self.llm, self.memory, stt=self.stt, tts=self.tts)
        self.session.start()
        self.replies: list[dict] = []

    async def reply(self, message):
        self.replies.append(message)
        return True

    async def warm(self):
        task = self.session.schedule_reactions()
        if task is not None:
            await task
        self.tts.texts.clear()

    def chunks(self):
        return [m for m in self.device.messages() if m["type"] in ("audio", "speak_text")]

    def done(self):
        return self.panel.messages("assistant_done")

    async def send(self, samples=16000, *, draft=False, confirms=None, uid="u1", reason="vad", during=False,
                   source="device"):
        header = {"type": "utterance", "id": uid, "sample_rate": 16000, "samples": samples, "reason": reason}
        if draft:
            header["draft"] = True
        if confirms:
            header["confirms"] = confirms
        if during:
            header["during_reply"] = True
        source = self.device_conn if source == "device" else source
        await self.session.on_utterance(header, np.zeros(samples, dtype="<i2").tobytes(), source=source,
                                        reply=self.reply)

    async def finished(self, count=1):
        await until(lambda: len(self.done()) >= count, message="assistant_done")
        self.session.on_playback({"type": "playback", "turn": self.done()[count - 1]["turn"], "event": "drained"})
        await until(lambda: self.session._turn is None, message="the reply ends")


@pytest.fixture
async def make_rig():
    rigs = []

    def build(**kw):
        rigs.append(Rig(**kw))
        return rigs[-1]

    yield build
    for rig in rigs:
        await rig.session.stop()


async def test_the_reply_is_spoken_in_pieces_and_read_as_written(make_rig):
    rig = make_rig(config={"audio": {"reaction": False}})
    await rig.session.on_text("¿cuál es la capital de Italia?", "panel")
    await rig.finished()
    chunks = rig.chunks()
    assert [c["text"] for c in chunks] == ["Claro que sí,", "la capital de Italia es Roma.",
                                           "¿Quieres saber algo más de ella?"]
    assert [c.get("open", False) for c in chunks] == [True, False, False]
    assert [c["last"] for c in chunks] == [False, False, True] and [c["seq"] for c in chunks] == [0, 1, 2]
    assert rig.done()[0]["text"] == ANSWER
    assert [t.text for t in rig.session.ram_turns()][-1] == ANSWER


async def test_an_open_piece_without_punctuation_reaches_the_tts_with_a_comma(make_rig):
    rig = make_rig(llm=FakeLLM("Puedes preparar una ensalada con tomate y queso fresco.", delay=0.02, piece_chars=3),
                   config={"audio": {"reaction": False}})
    await rig.session.on_text("¿qué ceno?", "panel")
    await rig.finished()
    assert rig.tts.texts == ["Puedes preparar una ensalada,", "con tomate y queso fresco."]
    assert [c["text"] for c in rig.chunks()] == ["Puedes preparar una ensalada", "con tomate y queso fresco."]


async def test_a_voice_that_falls_with_a_comma_gets_none(make_rig):
    class NoComma(FakeTTS):
        def open_mark(self, voice):
            return ""
    rig = make_rig(tts=NoComma(), llm=FakeLLM("Puedes preparar una ensalada con tomate y queso.", delay=0.02,
                                              piece_chars=3), config={"audio": {"reaction": False}})
    await rig.session.on_text("¿qué ceno?", "panel")
    await rig.finished()
    assert rig.tts.texts[0] == "Puedes preparar una ensalada"


async def test_the_sentence_cap_counts_sentences_not_pieces(make_rig):
    reply = ("Hoy puedes salir a caminar un rato por el parque, que hace buen día. Luego descansa en casa, "
             "con un libro. Y por la noche cena algo ligero. Esto ya no se dice.")
    rig = make_rig(llm=FakeLLM(reply, delay=0.01, piece_chars=3), config={"audio": {"reaction": False}})
    await rig.session.on_text("¿qué hago hoy?", "panel")
    await rig.finished()
    texts = [c["text"] for c in rig.chunks() if c["text"]]
    assert len(texts) > 2 and sum(not c.get("open") for c in rig.chunks() if c["text"]) == 2
    assert rig.done()[0]["text"].endswith("con un libro.") and rig.llm.cancelled == 1
    assert rig.panel.messages("metrics")[-1]["capped"] is True
    assert sum(c["last"] for c in rig.chunks()) == 1 and rig.chunks()[-1]["last"]


async def test_pieces_switched_off_speak_whole_sentences(make_rig):
    rig = make_rig(config={"audio": {"reaction": False, "speak_pieces": False}})
    await rig.session.on_text("¿cuál es la capital de Italia?", "panel")
    await rig.finished()
    assert [c["text"] for c in rig.chunks()] == ["Claro que sí, la capital de Italia es Roma.",
                                                 "¿Quieres saber algo más de ella?"]
    assert not any(c.get("open") for c in rig.chunks()) and rig.tts.texts[0] == "Claro que sí, la capital de Italia es Roma."


async def test_a_spoken_question_gets_a_filler_that_is_not_part_of_the_reply(make_rig):
    rig = make_rig(stt=FakeSTT("¿Cuál es la capital de Italia?"))
    await rig.warm()
    await rig.send()
    await rig.finished()
    chunks = rig.chunks()
    filler = chunks[0]
    assert filler["reaction"] is True and filler["text"] == "" and filler["seq"] == 0 and filler["last"] is False
    assert filler["emotion"] == "neutral" and filler["bytes"] > 0
    assert [c["text"] for c in chunks[1:]][0] == "Claro que sí,"
    assert [c["seq"] for c in chunks] == list(range(len(chunks))) and sum(c["last"] for c in chunks) == 1
    assert rig.tts.texts[0] == "Claro que sí,"
    assert rig.done()[0]["text"] == ANSWER
    assert [t.text for t in rig.session.ram_turns()] == ["¿Cuál es la capital de Italia?", ANSWER]
    metrics = rig.panel.messages("metrics")[-1]
    assert metrics["reaction"] in T.words("Mmm Bueno A ver Okey Eh Este") or metrics["reaction"].endswith("…")
    assert metrics["reaction_ms"] <= metrics["to_first_audio_ms"]
    assert not rig.panel.messages("transcript")[1:] or all(m["role"] == "user" for m in rig.panel.messages("transcript"))


async def test_the_filler_waits_for_its_moment_and_not_after_real_audio(make_rig):
    rig = make_rig(stt=FakeSTT("¿Cuál es la capital?"), llm=FakeLLM("Roma.", delay=0), tts=FakeTTS(),
                   config={"audio": {"reaction_delay_ms": 400}})
    await rig.warm()
    await rig.send()
    await rig.finished()
    assert not any(c.get("reaction") for c in rig.chunks())
    assert "reaction" not in rig.panel.messages("metrics")[-1]


@pytest.mark.parametrize("config", [{"reaction": False}, {"reaction_chance": 0.0}])
async def test_the_filler_can_be_switched_off_or_left_to_chance(make_rig, config):
    rig = make_rig(stt=FakeSTT("¿Cuál es la capital de Italia?"), config={"audio": config})
    await rig.warm()
    await rig.send()
    await rig.finished()
    assert not any(c.get("reaction") for c in rig.chunks())


async def test_never_the_same_filler_twice_in_a_row(make_rig):
    questions = [f"¿Pregunta número {n}?" for n in range(6)]
    rig = make_rig(stt=FakeSTT(*questions), llm=FakeLLM(*[ANSWER] * 6, delay=0.01, piece_chars=3),
                   config={"audio": {"reaction_fillers": ["Mmm…", "A ver…"]}})
    await rig.warm()
    for n in range(6):
        await rig.send(uid=f"u{n}")
        await rig.finished(n + 1)
    said = [m["reaction"] for m in rig.panel.messages("metrics")]
    assert len(said) == 6 and all(a != b for a, b in zip(said, said[1:]))


async def test_no_filler_for_typing_a_bare_switch_or_a_look(make_rig):
    rig = make_rig(stt=FakeSTT("Marina."), config={"vision": {"enabled": True}})
    await rig.warm()
    await rig.session.on_text("¿cuál es la capital de Italia?", "panel")
    await rig.finished()
    await rig.send()
    await rig.finished(2)
    assert not any(c.get("reaction") for c in rig.chunks())
    assert rig.session.personas.active_id == "marina"


async def test_no_filler_for_a_stop_word_or_dropped_input(make_rig):
    rig = make_rig(stt=FakeSTT("", "No."), llm=FakeLLM(ANSWER * 3, delay=0.05, piece_chars=3))
    await rig.warm()
    await rig.send()
    await until(lambda: rig.session._transcriptions == 0, message="stt")
    assert rig.chunks() == []
    await rig.session.on_text("cuéntame algo largo", "panel")
    await until(lambda: rig.chunks(), message="first chunk")
    await rig.send(during=True)
    await until(lambda: rig.done(), message="stopped")
    assert not any(c.get("reaction") for c in rig.chunks()) and rig.done()[0]["interrupted"] is True


async def test_a_no_during_the_filler_stops_the_turn(make_rig):
    rig = make_rig(stt=FakeSTT("¿Cuál es la capital de Italia?", "No."), llm=FakeLLM(ANSWER, delay=0.2))
    await rig.warm()
    await rig.send()
    await until(lambda: rig.chunks(), message="the filler")
    turn = rig.chunks()[0]["turn"]
    assert rig.chunks()[0]["reaction"] is True and rig.session.state == "thinking"
    rig.session.on_playback({"type": "playback", "turn": turn, "seq": 0, "event": "start"})
    await rig.send(during=True, uid="u2", samples=4000)
    await until(lambda: rig.done(), message="stopped")
    assert rig.device.messages("interrupt") == [{"type": "interrupt", "turn": turn}]
    assert rig.done()[0]["interrupted"] is True and rig.done()[0]["text"] == ""
    assert [c for c in rig.chunks() if not c.get("reaction") and c["text"]] == []


async def test_the_fillers_are_made_once_per_voice_and_again_when_a_voice_changes(make_rig):
    rig = make_rig()
    await rig.session.schedule_reactions()
    fillers = rig.session._fillers()
    assert fillers[0] == "Mmm…"
    fillers = rig.session._persona_fillers(rig.session._persona(None))
    assert len(rig.tts.texts) == len(fillers) * len(rig.session.personas) and "Mmm…" not in fillers
    rig.tts.texts.clear()
    task = rig.session.schedule_reactions()
    await task
    assert rig.tts.texts == []
    rig.cfg.patch({"personas": {"list": [{**p, "pitch": 2} if p["id"] == "marina" else p
                                         for p in rig.cfg.get("personas.list")]}})
    await rig.session.reload_personas()
    await rig.session.schedule_reactions()
    assert sorted(rig.tts.texts) == sorted(fillers)
    assert len(rig.session._reactions) == len(fillers) * len(rig.session.personas)


async def test_a_turn_that_fails_after_its_filler_still_says_so_and_closes(make_rig):
    class Broken(FakeLLM):
        async def chat_stream(self, messages, **kw):
            self.calls.append(messages)
            await asyncio.sleep(0.15)
            raise RuntimeError("roto")
            yield ""
    rig = make_rig(stt=FakeSTT("¿Cuál es la capital de Italia?"), llm=Broken())
    await rig.warm()
    await rig.send()
    await rig.finished()
    chunks = rig.chunks()
    assert chunks[0].get("reaction") is True
    assert " ".join(c["text"] for c in chunks if c["text"]) == "Perdona, algo ha fallado. ¿Lo intentamos otra vez?"
    assert sum(c["last"] for c in chunks) == 1 and chunks[-1]["last"]


async def test_a_reply_that_breaks_after_its_first_pieces_still_ends_with_one_last_chunk(make_rig):
    class Broken(FakeLLM):
        async def chat_stream(self, messages, **kw):
            self.calls.append(messages)
            for piece in ("Claro que sí, ", "la capital ", "de Italia es Roma. ", "Y además "):
                await asyncio.sleep(0.01)
                yield piece
            raise RuntimeError("roto")
    rig = make_rig(llm=Broken(), config={"audio": {"reaction": False}})
    await rig.session.on_text("¿cuál es la capital de Italia?", "panel")
    await until(lambda: rig.done(), message="assistant_done")
    await until(lambda: rig.session._turn is None, message="the turn ends")
    chunks = rig.chunks()
    assert chunks[0]["text"] == "Claro que sí," and not chunks[0]["last"]
    assert sum(c["last"] for c in chunks) == 1 and chunks[-1]["last"]


def test_a_filler_that_says_no_is_never_used():
    session = Session(default_config({"audio": {"reaction_fillers": ["No…", "Mmm…", "no sé", "  ", "A ver…"]}}),
                      Hub(), FakeLLM(), FakeMemory(), tts=FakeTTS())
    assert session._fillers() == ["Mmm…", "A ver…"]


async def test_a_confirmed_draft_is_transcribed_once_and_answered(make_rig):
    rig = make_rig(stt=FakeSTT("¿Cuál es la capital de Italia?"), config={"audio": {"reaction": False}})
    await rig.send(draft=True, uid="d1")
    await until(lambda: rig.replies, message="the advice")
    assert rig.replies == [{"type": "endpoint", "id": "d1", "wait_ms": 480, "end": "complete"}]
    assert rig.panel.messages() == [] and rig.session.state == "idle"
    await rig.send(confirms="d1", uid="u2")
    await rig.finished()
    assert len(rig.stt.calls) == 1 and rig.llm.calls[0][-1]["content"] == "¿Cuál es la capital de Italia?"
    metrics = rig.panel.messages("metrics")[-1]
    assert metrics["stt_ms"] <= 20 and metrics["draft_ready_ms"] >= 0 and "draft_stt_ms" in metrics


async def test_a_draft_ending_mid_thought_asks_for_a_longer_wait(make_rig):
    rig = make_rig(stt=FakeSTT("Quiero saber cuál es la capital de"))
    await rig.send(draft=True, uid="d1")
    await until(lambda: rig.replies, message="the advice")
    assert rig.replies[0]["wait_ms"] == 1200 and rig.replies[0]["end"] == "incomplete"


async def test_a_cancelled_draft_is_thrown_away_and_the_whole_utterance_answered(make_rig):
    rig = make_rig(stt=FakeSTT("Quiero saber cuál es la capital de", "Quiero saber cuál es la capital de Italia.",
                               delay=0.1), config={"audio": {"reaction": False}})
    await rig.send(draft=True, uid="d1", samples=8000)
    await asyncio.sleep(0.03)
    await rig.session.on_draft_cancel("d1", source=rig.device_conn)
    await rig.send(uid="u2", samples=16000)
    await rig.finished()
    assert rig.stt.calls == [8000, 16000] and rig.stt.max_active == 1 and rig.replies == []
    assert [m["text"] for m in rig.panel.messages("transcript")] == ["Quiero saber cuál es la capital de Italia."]


async def test_a_confirmation_while_the_stt_still_runs_waits_for_it(make_rig):
    rig = make_rig(stt=FakeSTT("¿Qué hora es?", delay=0.3), config={"audio": {"reaction": False}})
    await rig.send(draft=True, uid="d1")
    await rig.send(confirms="d1", uid="u2")
    assert rig.session.state == "transcribing"
    await rig.finished()
    assert len(rig.stt.calls) == 1 and rig.panel.messages("metrics")[-1]["draft_ready_ms"] < 0


async def test_stopping_while_a_confirmation_waits_for_its_draft_starts_nothing(make_rig):
    rig = make_rig(stt=FakeSTT("¿Qué hora es?", "¿Qué hora es?", delay=0.3), config={"audio": {"reaction": False}})
    await rig.send(draft=True, uid="d1")
    await rig.send(confirms="d1", uid="u2")
    await asyncio.sleep(0.05)
    await rig.session.stop()
    await asyncio.sleep(0.5)
    assert rig.stt.calls == [16000] and rig.llm.calls == [] and rig.panel.messages("transcript") == []


async def test_duplicate_and_stale_messages_change_nothing(make_rig):
    rig = make_rig(stt=FakeSTT("¿Qué hora es?", "otra cosa"), config={"audio": {"reaction": False}})
    await rig.send(draft=True, uid="d1")
    await rig.send(draft=True, uid="d1")
    await rig.session.on_draft_cancel("d9", source=rig.device_conn)
    await rig.session.on_draft_cancel("d1", source=object())
    await until(lambda: rig.replies, message="the advice")
    await rig.send(confirms="d1", uid="u2")
    await rig.finished()
    await rig.session.on_draft_cancel("d1", source=rig.device_conn)
    assert len(rig.stt.calls) == 1 and len(rig.replies) == 1 and len(rig.done()) == 1


async def test_a_confirmation_without_its_draft_is_transcribed_as_before(make_rig):
    rig = make_rig(stt=FakeSTT("una frase", "otra frase", "otra frase más larga"), config={"audio": {"reaction": False}})
    await rig.send(confirms="d7", uid="u1")
    await rig.finished()
    await rig.send(draft=True, uid="d2", samples=8000)
    await until(lambda: rig.replies, message="the advice")
    await rig.send(confirms="d2", uid="u3", samples=9000)
    await rig.finished(2)
    assert rig.stt.calls == [16000, 8000, 9000]
    assert [m["text"] for m in rig.panel.messages("transcript")] == ["una frase", "otra frase más larga"]


async def test_no_speculation_while_a_character_answers_or_for_push_to_talk(make_rig):
    rig = make_rig(stt=FakeSTT(), llm=FakeLLM(ANSWER * 3, delay=0.05, piece_chars=3))
    await rig.send(draft=True, uid="d1", reason="ptt")
    assert rig.replies == [{"type": "endpoint", "id": "d1", "wait_ms": 650, "end": "unsure"}]
    await rig.session.on_text("cuéntame algo", "panel")
    await until(lambda: rig.chunks(), message="answering")
    await rig.send(draft=True, uid="d2")
    await rig.send(draft=True, uid="d3", during=True)
    assert [r["id"] for r in rig.replies] == ["d1", "d2", "d3"] and all(r["wait_ms"] == 650 for r in rig.replies)
    assert rig.stt.calls == [] and rig.session._draft is None


async def test_drafts_switched_off_are_ignored(make_rig):
    rig = make_rig(config={"audio": {"early_pause_ms": 0}})
    await rig.send(draft=True, uid="d1")
    assert rig.stt.calls == [] and rig.replies[0]["end"] == "unsure"


async def test_a_device_that_leaves_takes_its_draft_with_it(make_rig):
    rig = make_rig(stt=FakeSTT("¿Qué hora es?", "¿Qué hora es?"), config={"audio": {"reaction": False}})
    await rig.send(draft=True, uid="d1")
    await until(lambda: rig.replies, message="the advice")
    rig.session.forget_drafts(rig.device_conn)
    await rig.send(confirms="d1", uid="u2")
    await rig.finished()
    assert len(rig.stt.calls) == 2


async def test_never_more_than_one_provisional_stt_at_a_time(make_rig):
    rig = make_rig(stt=FakeSTT("uno", "dos", "tres", "cuatro", delay=0.1))
    for n in range(4):
        await rig.send(draft=True, uid=f"d{n}", samples=4000 * (n + 1))
        await rig.session.on_draft_cancel(f"d{n}", source=rig.device_conn) if n < 3 else None
        await asyncio.sleep(0.01)
    await until(lambda: rig.replies, message="the last advice")
    await asyncio.sleep(0.15)
    assert rig.stt.max_active == 1 and len(rig.stt.calls) <= 2 and rig.stt.calls[-1] == 16000
    assert [r["id"] for r in rig.replies] == ["d3"]


class FakeGate:
    def __init__(self, answer=True, *, delay=0.0, error=None):
        self.answer, self.delay, self.error = answer, delay, error
        self.calls: list[tuple[int, int]] = []

    async def allows(self, pcm, sample_rate):
        self.calls.append((len(pcm), sample_rate))
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return self.answer


@pytest.mark.parametrize("gate, answered", [
    (FakeGate(True), True), (FakeGate(False), False), (FakeGate(False, delay=1.0), True),
    (FakeGate(False, error=RuntimeError("roto")), True),
])
async def test_the_voice_gate_decides_who_is_answered(make_rig, gate, answered):
    rig = make_rig(stt=FakeSTT("¿Qué hora es?"))
    rig.session.voice_gate = gate
    await rig.send()
    await until(lambda: rig.session._transcriptions == 0, timeout=3, message="stt")
    if answered:
        await rig.finished()
        assert rig.panel.messages("ignored") == []
    else:
        assert rig.llm.calls == [] and rig.chunks() == [] and rig.panel.messages("transcript") == []
        assert rig.device.messages("ignored") == [{"type": "ignored", "reason": "other_voice"}]
        assert rig.session.state == "idle"
    assert gate.calls == [(16000, 16000)]


async def test_the_voice_gate_runs_alongside_the_stt(make_rig):
    rig = make_rig(stt=FakeSTT("¿Qué hora es?", delay=0.3), config={"audio": {"reaction": False}})
    rig.session.voice_gate = FakeGate(True, delay=0.3)
    started = asyncio.get_running_loop().time()
    await rig.send()
    await until(lambda: rig.panel.messages("transcript"), message="the turn")
    assert asyncio.get_running_loop().time() - started < 0.5


async def test_the_voice_gate_skips_push_to_talk_and_speech_during_a_reply(make_rig):
    rig = make_rig(stt=FakeSTT("cuéntame algo", "Sigue."), llm=FakeLLM(ANSWER * 3, delay=0.05, piece_chars=3))
    gate = rig.session.voice_gate = FakeGate(False)
    await rig.send(reason="ptt")
    await until(lambda: rig.chunks(), message="answered")
    await rig.send(during=True, uid="u2", samples=4000)
    await until(lambda: rig.session._transcriptions == 0, message="stt")
    assert gate.calls == [] and rig.panel.messages("ignored") == []


async def test_the_voice_gate_answer_on_a_draft_is_reused(make_rig):
    rig = make_rig(stt=FakeSTT("¿Qué hora es?"))
    gate = rig.session.voice_gate = FakeGate(False)
    await rig.send(draft=True, uid="d1", samples=8000)
    await until(lambda: rig.replies, message="the advice")
    await rig.send(confirms="d1", uid="u2", samples=8000)
    await until(lambda: rig.device.messages("ignored"), message="dropped")
    assert gate.calls == [(8000, 16000)] and rig.llm.calls == [] and rig.chunks() == []


async def test_without_a_gate_there_is_no_extra_work(make_rig, monkeypatch):
    rig = make_rig(stt=FakeSTT("¿Qué hora es?"))
    created = []
    monkeypatch.setattr(rig.session, "_gate_answer", lambda *a: created.append(a))
    await rig.send()
    await rig.finished()
    assert created == [] and rig.session.voice_gate is None


def test_the_draft_protocol_over_the_socket(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>holo</title>", encoding="utf-8")
    cfg = default_config({"audio": {"reaction": False}})
    stt = FakeSTT("¿Cuál es la capital de Italia?")
    app = create_app(cfg, llm=FakeLLM(ANSWER), stt=stt, tts=FakeTTS(), memory=FakeMemory(), warmup=False,
                     web_dir=tmp_path)
    pcm = np.zeros(8000, dtype="<i2").tobytes()
    with TestClient(app) as client, client.websocket_connect("/ws?role=device") as device, \
            client.websocket_connect("/ws?role=panel") as panel:
        hello = device.receive_json()
        assert hello["config"]["audio"]["early_pause_ms"] == 280
        panel.receive_json()
        device.send_json({"type": "utterance", "id": "d1", "sample_rate": 16000, "samples": 8000, "reason": "vad",
                          "draft": True})
        device.send_bytes(pcm)
        advice = device.receive_json()
        assert advice == {"type": "endpoint", "id": "d1", "wait_ms": 480, "end": "complete"}
        device.send_json({"type": "utterance", "id": "u2", "sample_rate": 16000, "samples": 8000, "reason": "vad",
                          "confirms": "d1"})
        device.send_bytes(pcm)
        while (message := panel.receive_json())["type"] != "transcript":
            pass
        assert message["text"] == "¿Cuál es la capital de Italia?" and len(stt.calls) == 1
        device.send_json({"type": "utterance_cancel", "id": "d1"})


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_the_worklet_sends_drafts_and_follows_the_advice():
    script = Path(__file__).with_name("worklet_drafts.mjs")
    out = subprocess.run(["node", str(script), str(ROOT / "web" / "js" / "app" / "device" / "vad-worklet.js")],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    results = json.loads(out.stdout)
    failed = {name: r for name, r in results.items() if not r["ok"]}
    assert not failed, json.dumps(failed, indent=1, ensure_ascii=False)
