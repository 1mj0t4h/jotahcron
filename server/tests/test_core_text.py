import random

import pytest

from jotahcron.text import SentenceSplitter, guess_emotion, is_echo, parse_confirmation, speakable, split_sentences

SPLIT_CASES = [
    ("Hola. ¿Qué tal?", ["Hola.", "¿Qué tal?"]),
    ("¡Hola! ¿Cómo estás? Bien.", ["¡Hola!", "¿Cómo estás?", "Bien."]),
    ("El Sr. López llegó. Luego se fue.", ["El Sr. López llegó.", "Luego se fue."]),
    ("La Dra. Ruiz dice que 3.5 es mucho. Vale.", ["La Dra. Ruiz dice que 3.5 es mucho.", "Vale."]),
    ("Visita www.ejemplo.com/a.b hoy. Gracias.", ["Visita www.ejemplo.com/a.b hoy.", "Gracias."]),
    ("Mira https://ejemplo.com/x?y=1. Listo.", ["Mira https://ejemplo.com/x?y=1.", "Listo."]),
    ("Bueno... no sé. ¿Y tú?", ["Bueno... no sé.", "¿Y tú?"]),
    ("Espera… Ya lo tengo.", ["Espera…", "Ya lo tengo."]),
    ("¡Genial! 😊 ¿Seguimos?", ["¡Genial! 😊", "¿Seguimos?"]),
    ("¿En serio?! Vaya.", ["¿En serio?!", "Vaya."]),
    ('Dijo "hola." Luego calló.', ['Dijo "hola."', "Luego calló."]),
    ("It costs 3.50 dollars. Mr. Smith agrees.", ["It costs 3.50 dollars.", "Mr. Smith agrees."]),
    ("e.g. this works. Yes.", ["e.g. this works.", "Yes."]),
    ("Son aprox. tres horas. Bien.", ["Son aprox. tres horas.", "Bien."]),
    ("Lo firmó J. Pérez ayer. Ok.", ["Lo firmó J. Pérez ayer.", "Ok."]),
    ("Creo que no. Vamos.", ["Creo que no.", "Vamos."]),
    ("1. Primero, haz esto.", ["1. Primero, haz esto."]),
    ("Primera línea\nSegunda línea", ["Primera línea", "Segunda línea"]),
    ("Sin punto final", ["Sin punto final"]),
    ("  ", []),
]


@pytest.mark.parametrize("text, expected", SPLIT_CASES)
def test_split_whole_text(text, expected):
    assert split_sentences(text) == expected


@pytest.mark.parametrize("text, expected", SPLIT_CASES)
def test_split_is_the_same_whatever_the_stream_chunking(text, expected):
    rng = random.Random(text)
    for _ in range(5):
        splitter, out, i = SentenceSplitter(), [], 0
        while i < len(text):
            step = rng.randint(1, 5)
            out += splitter.feed(text[i : i + step])
            i += step
        assert out + splitter.flush() == expected


def test_sentence_leaves_as_soon_as_the_next_word_starts():
    splitter = SentenceSplitter()
    assert splitter.feed("Hola.") == []
    assert splitter.feed(" ") == []
    assert splitter.feed("¿") == ["Hola."]


def test_long_first_sentence_flushes_early_at_a_clause_boundary():
    splitter = SentenceSplitter(early_flush_chars=50)
    text = "Claro, me encantaría ayudarte con eso, pero primero dime qué necesitas exactamente hoy. Vale."
    out = []
    for ch in text:
        out += splitter.feed(ch)
    out += splitter.flush()
    assert out == ["Claro, me encantaría ayudarte con eso,", "pero primero dime qué necesitas exactamente hoy.",
                   "Vale."]


def test_only_the_first_sentence_flushes_early():
    splitter = SentenceSplitter(early_flush_chars=20)
    out = splitter.feed("Hola. Esta segunda frase es larga, tiene comas, y no se corta. ")
    assert out == ["Hola."]


def test_endless_sentence_is_cut_at_max_chars():
    splitter = SentenceSplitter(max_chars=60)
    out = splitter.feed("palabra " * 20)
    assert out and all(len(s) <= 60 for s in out)


@pytest.mark.parametrize("raw, spoken", [
    ("**Hola** _amigo_", "Hola amigo"),
    ("- uno\n- dos", "uno dos"),
    ("# Título", "Título"),
    ("1. Primero, haz esto.", "Primero, haz esto."),
    ("Mira `código` aquí", "Mira código aquí"),
    ("```python\nprint(1)\n```Listo.", "Listo."),
    ("¡Hola! 😊👍", "¡Hola!"),
    ("[el enlace](http://x.com) va", "el enlace va"),
    ("Ve a https://www.ejemplo.com/ruta?x=1 ahora.", "Ve a ejemplo.com ahora."),
    ("Hola   \n\n  mundo", "Hola mundo"),
    ("*sonríe* Claro.", "sonríe Claro."),
    ("¿Qué tal?… Bien; gracias: sí.", "¿Qué tal?… Bien; gracias: sí."),
    ("Bien , gracias !", "Bien, gracias!"),
    ("¿Qué tal? </contexto>", "¿Qué tal?"),
    ("😊", ""),
    ("**", ""),
])
def test_speakable(raw, spoken):
    assert speakable(raw) == spoken


@pytest.mark.parametrize("text, emotion", [
    ("¡Qué bien, me alegro mucho!", "happy"),
    ("Jajaja, qué gracioso.", "happy"),
    ("Lo siento mucho, qué pena.", "sad"),
    ("¿En serio? ¡No me digas!", "surprised"),
    ("Tranquila, respira hondo.", "relaxed"),
    ("Me tiene harto ese ruido.", "angry"),
    ("Son las tres y cuarto.", "neutral"),
    ("Great, I'm glad you came.", "happy"),
    ("Hola 😊", "happy"),
])
def test_guess_emotion(text, emotion):
    assert guess_emotion(text) == emotion


@pytest.mark.parametrize("text, answer", [
    ("sí", True), ("Sí, hazlo.", True), ("claro", True), ("dale", True), ("de acuerdo", True), ("vale", True),
    ("no", False), ("mejor no", False), ("cancela", False), ("claro que no", False), ("No, no lo borres", False),
    ("¿qué hora es?", None), ("hablemos de otra cosa", None),
])
def test_parse_confirmation(text, answer):
    assert parse_confirmation(text) is answer


@pytest.mark.parametrize("heard, spoken, echo", [
    ("hola mario que tal tu dia", "Hola Mario, ¿qué tal tu día?", True),
    ("que tal tu dia", "Hola Mario. ¿Qué tal tu día? Yo bien.", True),
    ("quiero pizza para cenar", "Hola Mario, ¿qué tal tu día?", False),
    ("sí", "¿Seguro? Di sí o no.", False),
    ("algo cualquiera dicho", "", False),
])
def test_is_echo(heard, spoken, echo):
    assert is_echo(heard, spoken) is echo
