import pytest

from fakes import FakeLLM, FakeMemory, FakeTTS, default_config, until
from jotahcron import speech_style
from jotahcron.hub import Hub
from jotahcron.session import Session


@pytest.mark.parametrize("text, gender, language", [
    ("habla como mujer", "f", None), ("Háblame como una chica", "f", None), ("pon voz femenina", "f", None),
    ("talk to me like a woman", "f", None), ("fala como mulher", "f", None), ("habla como hombre", "m", None),
    ("usa una voz de hombre", "m", None), ("habla en inglés", None, "en"), ("Speak English", None, "en"),
    ("en inglés por favor", None, "en"), ("fala português", None, "pt"), ("habla en portugués", None, "pt"),
    ("habla en español", None, "es"), ("speak spanish", None, "es"), ("habla en inglés y como mujer", "f", "en"),
])
def test_a_voice_or_language_request_is_heard(text, gender, language):
    request = speech_style.parse(text)
    assert request is not None and (request.gender, request.language) == (gender, language)


@pytest.mark.parametrize("text", ["¿cómo se dice mujer en inglés?", "mi esposa es una mujer fuerte", "me gusta el inglés",
                                  "¿qué hora es?", "dime todo sobre el lote de Rosario", "habla como si fueras mi mamá"])
def test_ordinary_sentences_change_nothing(text):
    assert speech_style.parse(text) is None


def test_the_confirmation_is_said_in_the_new_language():
    assert speech_style.confirmation(speech_style.parse("speak english"), "en") == "Okay, from now on I'll speak English."
    both = speech_style.parse("fala português com voz de mulher")
    assert speech_style.confirmation(both, "pt") == "Tudo bem, agora falo português com voz de mulher."
    assert speech_style.confirmation(speech_style.parse("vuelve a tu voz normal"), "es") == "Listo, vuelvo a mi voz de siempre."


@pytest.fixture
async def session(monkeypatch):
    monkeypatch.setattr(Session, "_style_voice", staticmethod(lambda language, gender: f"{language}-{gender}"))
    llm = FakeLLM()
    made = Session(default_config(), Hub(), llm, FakeMemory(), tts=FakeTTS())
    made.start()
    yield made, llm
    await made.stop()


async def test_a_spoken_request_switches_at_once_without_the_model_and_keeps_the_prompt(session):
    rig, llm = session
    jota = rig._persona("jota")
    assert jota.voice == "es_ES-sharvard-medium-m" and jota.pitch == 5.5
    await rig.on_text("habla como mujer", "panel")
    await until(lambda: rig.style_gender == "f" and rig._turn is None)
    assert llm.calls == [] and rig._persona("jota").voice == "es-f" and rig._persona("jota").pitch == 0
    system = rig._system_prompt(rig._persona("jota"))
    await rig.on_text("speak english", "panel")
    await until(lambda: rig.style_language == "en" and rig._turn is None)
    assert rig._persona("jota").voice == "en-f" and rig._stt_language() == "en"
    await rig.on_text("what is the weather like?", "panel")
    await until(lambda: llm.calls and rig._turn is None)
    messages = llm.calls[-1]
    assert messages[0]["content"] == system and messages[-1]["content"].endswith("(Answer in English.)")
    await rig.on_text("vuelve a tu voz normal y habla en español", "panel")
    await until(lambda: rig.style_language == "es" and rig.style_gender is None and rig._turn is None)
    assert rig._persona("jota") == jota


async def test_a_missing_voice_keeps_the_current_one(session, monkeypatch):
    rig, _ = session
    monkeypatch.setattr(Session, "_style_voice", staticmethod(lambda language, gender: None))
    await rig.on_text("habla en portugués", "panel")
    await until(lambda: rig._turn is None)
    assert rig.style_language == "es" and rig._persona("jota").voice == "es_ES-sharvard-medium-m"
