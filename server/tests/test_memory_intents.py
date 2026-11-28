import pytest

from jotahcron.interfaces import Memory
from jotahcron.memory import memfile
from jotahcron.memory.extraction import clean_fact, parse_facts, slot
from jotahcron.memory.intents import detect_identity, is_forget_request, parse_forget
from jotahcron.memory.textutil import fold, keywords, slugify


@pytest.mark.parametrize("text, name", [
    ("me llamo Mario", "Mario"),
    ("Hola, me llamo ana maría y vivo en Lima", "Ana María"),
    ("mi nombre es José Luis Pérez", "José Luis Pérez"),
    ("bueno, como te decía, me llamo Carla", "Carla"),
    ("soy Ana", "Ana"),
    ("hola alma soy ana", "Ana"),
    ("Hola, soy pedro, mucho gusto", "Pedro"),
    ("yo soy Lucía y tengo 30 años", "Lucía"),
    ("te habla Pedro", "Pedro"),
    ("hola, habla Mario", "Mario"),
    ("I'm Ana", "Ana"),
    ("my name is John", "John"),
    ("SOY MARTA", "Marta"),
])
def test_identity_positives(text, name):
    assert detect_identity(text, assistant_name="Alma") == name


@pytest.mark.parametrize("text", [
    "soy feliz", "soy de Lima", "soy ingeniero", "soy yo", "soy muy tímido", "soy capaz de todo",
    "soy fanático del fútbol", "soy casado", "soy peruana", "la verdad es que soy Ana",
    "no me llamo Pedro", "no soy Ana", "mi mamá me llamó ayer", "¿cómo me llamo?", "¿sabes quién soy?",
    "habla más bajo", "habla en inglés", "I'm tired", "I am fine", "I'm from Lima", "I'm going home",
    "soy estudiante", "soy periodista", "hola", "",
])
def test_identity_negatives(text):
    assert detect_identity(text, assistant_name="Alma") is None


def test_identity_matches_existing_profiles_regardless_of_case_and_accents():
    known = ["Mario", "Ana María", "Begoña"]
    assert detect_identity("soy mario", known) == "Mario"
    assert detect_identity("soy ANA", known) == "Ana María"
    assert detect_identity("me llamo begona", known) == "Begoña"
    assert detect_identity("creo que soy Mario", known) == "Mario"
    assert detect_identity("soy Feliz", ["Feliz"]) == "Feliz"
    assert detect_identity("soy ana", ["Ana María", "Ana Lucía"]) == "Ana"


@pytest.mark.parametrize("text", [
    "olvida eso", "Olvídalo", "olvídate de mi ex", "olvide eso por favor", "olvida todo", "borra eso",
    "bórralo", "elimina lo de mi trabajo", "no recuerdes eso", "no guardes eso", "deja de recordar lo de mi ex",
    "quita eso de tu memoria", "forget that", "Forget it", "oye Alma, olvida lo que te dije",
    "¿puedes olvidar lo que te acabo de decir?", "quiero que olvides eso", "quiero que me olvides",
    "por favor borra todo lo que sabes de mí", "olvídame", "bórrame", "elimina mis datos",
    "please forget everything", "can you delete that", "lo de mi ex, bórralo", "olvidá eso", "jaja olvídalo",
])
def test_forget_gate_positives(text):
    assert is_forget_request(text, "Alma")


@pytest.mark.parametrize("text", [
    "se me olvidó", "me olvidé", "olvidé las llaves", "olvide las llaves en casa", "no olvides comprar pan",
    "no te olvides de mí", "nunca olvidaré ese día", "mi mamá siempre olvida todo", "se me olvida todo",
    "ella borra sus mensajes", "borré las fotos", "no quiero que olvides mi cumpleaños", "I forgot my keys",
    "don't forget to call mom", "I'll never forget it", "I don't remember", "¿qué recuerdas de mí?",
    "quita la música", "hola, ¿cómo estás?", "",
])
def test_forget_gate_negatives(text):
    assert not is_forget_request(text, "Alma")


@pytest.mark.parametrize("text, scope, topic", [
    ("olvida todo", "all", ""),
    ("olvida todo lo que sabes de mí", "all", ""),
    ("olvídame", "all", ""),
    ("bórrame", "all", ""),
    ("quiero que me olvides", "all", ""),
    ("elimina mis datos", "all", ""),
    ("forget me", "all", ""),
    ("olvida eso", "last", ""),
    ("olvida esto", "last", ""),
    ("olvídalo", "last", ""),
    ("olvida lo que dije", "last", ""),
    ("olvida lo que te acabo de decir", "last", ""),
    ("olvida lo último", "last", ""),
    ("quita eso de tu memoria", "last", ""),
    ("olvídate de eso, por favor", "last", ""),
    ("olvida que tengo diabetes", "topic", "tengo diabetes"),
    ("olvida lo de mi ex", "topic", "mi ex"),
    ("borra lo que sabes sobre mi trabajo", "topic", "mi trabajo"),
    ("olvida todo lo que te dije de mi trabajo", "topic", "mi trabajo"),
    ("olvídate de mi ex", "topic", "mi ex"),
    ("olvida el nombre de mi perro", "topic", "el nombre de mi perro"),
    ("lo de mi ex, bórralo", "topic", "mi ex"),
    ("olvida lo que hablamos de mi trabajo la otra vez", "topic", "mi trabajo"),
    ("olvida lo de antes", "last", ""),
    ("forget that I have diabetes", "topic", "i have diabetes"),
])
def test_forget_scope_rules(text, scope, topic):
    intent = parse_forget(text, "Alma")
    assert intent is not None and intent.sure
    assert (intent.scope, intent.topic) == (scope, topic)


def test_forget_scope_unsure_cases_are_flagged_for_the_llm():
    intent = parse_forget("olvida lo que hablamos ayer", "Alma")
    assert intent is not None and not intent.sure and intent.scope == "last"
    assert parse_forget("hola", "Alma") is None


def test_slug_and_fold():
    assert slugify("Mario") == "mario"
    assert slugify("  María José Núñez ") == "maria-jose-nunez"
    assert slugify("!!!") == "persona"
    assert fold("ÁRBOL Ñandú") == "arbol nandu"
    assert len(fold("canción")) == len("canción")


def test_keywords_ignore_stopwords_and_plurals():
    assert keywords("Tengo diabetes desde los veinte") == {"diabet", "veinte"}
    assert keywords("mi ex") == {"ex"}
    assert keywords("los perros") == keywords("el perro")


@pytest.mark.parametrize("raw, expected", [
    ("Le gusta el café sin azúcar", ("Le gusta el café sin azúcar.", None)),
    ("Mario vive en Lima.", ("Vive en Lima.", None)),
    ("El usuario trabaja como enfermero.", ("Trabaja como enfermero.", None)),
    ("Mario se llama Mario.", ("Se llama Mario.", "identidad")),
    ("Su nombre es mario", ("Se llama Mario.", "identidad")),
    ("Me encanta el fútbol", ("Le encanta el fútbol.", None)),
    ("Mi hermana se llama Ana.", ("Su hermana se llama Ana.", None)),
    ("Vivo con mi hermana Ana y mi perro Toby.", ("Vive con su hermana Ana y su perro Toby.", None)),
    ("Tomo café todas las mañanas", ("Toma café todas las mañanas.", None)),
    ("El lunes tengo un examen", ("El lunes tiene un examen.", None)),
    ("Estoy cansado.", None),
    ("Está estudiando.", None),
    ("Estoy pensando en dejar mi trabajo para estudiar diseño.",
     ("Está pensando en dejar su trabajo para estudiar diseño.", None)),
    ("A Alma le gusta el jazz.", None),
    ("Te gusta la música.", None),
    ("¿Qué hora es?", None),
    ("Saluda a la asistente.", None),
    ("Se llama Ana.", None),
    ("", None),
])
def test_clean_fact(raw, expected):
    assert clean_fact(raw, "Mario", "Alma") == expected


def test_parse_facts_validates_grounds_and_dedupes():
    said = "me gusta el té verde y tengo un perro que se llama Toby"
    raw = {
        "gustos": ["Le gusta el té verde.", "le gusta el te verde", 42, "Le encanta el jazz."],
        "familia": ["Mi perro se llama Toby."],
        "salud": ["Es alérgico a las nueces."],
        "inventada": ["Tiene un perro."],
        "planes": "no es una lista",
    }
    assert parse_facts(raw, "Mario", "Alma", said) == [
        ("Le gusta el té verde.", "gustos"), ("Su perro se llama Toby.", "familia")]
    assert parse_facts({"otra": 1}, "", "Alma", said) == [] and parse_facts([], "", "Alma", said) == []


def test_ideas_category_for_the_roles():
    assert "ideas" in memfile.CATEGORIES and memfile.normalise_category("Ideas") == "ideas"
    said = "quiero vender café de especialidad por suscripción a unos 15 euros al mes"
    raw = {"ideas": ["Quiere vender café de especialidad por suscripción a unos 15 euros al mes."], "gustos": []}
    assert parse_facts(raw, "Mario", "Alma", said) == [
        ("Quiere vender café de especialidad por suscripción a unos 15 euros al mes.", "ideas")]
    idea = Memory("m3", "Piensa abrir una cafetería.", "ideas", "2026-01-01T10:00:00", "2026-01-01T10:00:00")
    text = memfile.render([idea], "Recuerdos de Mario")
    assert "\n## Ideas\n" in text and memfile.parse(text, "x")[0] == [idea]


def test_supersede_slots():
    assert slot("Vive en Lima.") == slot("Vive en Cusco.") == slot("Se mudó a Arequipa.") == "residencia"
    assert slot("Trabaja como enfermero.") == slot("Ya no trabaja como enfermero.") == "puesto"
    assert slot("Tiene 30 años.") == slot("Tiene 31 años.") == "edad"
    assert slot("Su color favorito es el verde.") == "favorito color"
    assert slot("Su hermana se llama Ana.") is None
    assert slot("Le gusta el café.") is None


def test_memfile_round_trip_and_tolerance():
    memories = [
        Memory("m1", "Se llama Mario.", "identidad", "2026-01-01T10:00:00", "2026-01-01T10:00:00", ["t1"]),
        Memory("m2", "Le gusta el café.", "gustos", "2026-01-02T10:00:00", "2026-01-03T10:00:00"),
    ]
    text = memfile.render(memories, "Recuerdos de Mario")
    assert "\n## Identidad\n" in text and "\n## Gustos\n" in text and "\n## Salud\n" not in text
    parsed, dirty = memfile.parse(text, "2026-05-05T00:00:00")
    assert parsed == memories and not dirty

    edited = text.replace("Le gusta el café.", "Le gusta el café con leche") + "\n## Salud\n\n* tiene asma\n"
    parsed, dirty = memfile.parse(edited, "2026-05-05T00:00:00")
    assert dirty
    assert [(m.text, m.category) for m in parsed] == [
        ("Se llama Mario.", "identidad"), ("Le gusta el café con leche.", "gustos"), ("Tiene asma.", "salud")]
    assert parsed[2].id.startswith("m") and parsed[2].created_at == "2026-05-05T00:00:00"

    duplicated = text + "\n- Le gusta el té. <!-- id=m2 created=2026-01-04T00:00:00 -->\n"
    parsed, dirty = memfile.parse(duplicated, "x")
    assert dirty and len({m.id for m in parsed}) == 3
