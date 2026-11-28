from __future__ import annotations

import json
import re

from ..interfaces import Turn
from .memfile import CATEGORIES
from .textutil import clean_sentence, fold, keywords, nfc, overlap, words

MAX_FACTS = 8

FACTS_SCHEMA = {
    "type": "object",
    "properties": {c: {"type": "array", "items": {"type": "string"}} for c in CATEGORIES},
    "required": list(CATEGORIES),
}

_SYSTEM = (
    "Lees una conversación entre un usuario y {a}, una asistente de voz. Anota los datos duraderos sobre el "
    "USUARIO que sirvan en otra conversación, cada uno en su categoría.\n"
    "- Una frase corta en español por dato, en tercera persona y sin nombrar al usuario como sujeto.\n"
    "- Nada sobre {a}, ni saludos, preguntas, cortesías o estados de ánimo del momento.\n"
    "- No inventes ni copies los ejemplos. Deja vacías las categorías sin datos."
)


def _answer(**by_category: list[str]) -> str:
    return json.dumps({c: by_category.get(c, []) for c in CATEGORIES}, ensure_ascii=False)


_EXAMPLES = (
    ("Usuario: hola, ¿qué tal?\n{a}: ¡Hola! Muy bien, ¿y tú?\n"
     "Usuario: cansado, trabajo de enfermero en el hospital del Carmen y hoy tuve doble turno\n"
     "{a}: Uf, qué día. ¿Descansarás mañana?\nUsuario: sí, mañana llevo a mi hija Lucía al parque",
     _answer(familia=["Tiene una hija llamada Lucía."], trabajo=["Trabaja como enfermero en el hospital del Carmen."])),
    ("Usuario: ¿qué hora es?\n{a}: Son las cinco. ¿Te cuento un chiste?\n"
     "Usuario: jaja vale, ¿y a ti qué música te gusta?\n{a}: A mí me encanta el jazz.",
     _answer()),
    ("Usuario: me encanta el café sin azúcar\n{a}: ¡Buena elección! Yo prefiero el té verde.\n"
     "Usuario: y soy alérgica a las nueces, ojo. El año que viene quiero viajar a Japón, y tengo la idea de dar "
     "clases de cerámica los sábados, a unos 20 euros por persona",
     _answer(gustos=["Le encanta el café sin azúcar."], salud=["Es alérgica a las nueces."],
             planes=["Quiere viajar a Japón el próximo año."],
             ideas=["Tiene la idea de dar clases de cerámica los sábados, a unos 20 euros por persona."])),
)
_USER_CHARS, _ASSISTANT_CHARS = 400, 200


def extraction_messages(turns: list[Turn], context: Turn | None, assistant: str,
                        speakers: dict[str, str] | None = None) -> list[dict]:
    def line(t: Turn) -> str:
        if t.role == "user":
            who, limit = "Usuario", _USER_CHARS
        else:
            who, limit = (speakers or {}).get(t.persona or "", assistant), _ASSISTANT_CHARS
        return f"{who}: {' '.join(t.text.split())[:limit]}"

    lines = ([f"(antes) {line(context)}"] if context else []) + [line(t) for t in turns]
    messages = [{"role": "system", "content": _SYSTEM.format(a=assistant)}]
    for convo, answer in _EXAMPLES:
        messages += [{"role": "user", "content": convo.format(a=assistant)}, {"role": "assistant", "content": answer}]
    messages.append({"role": "user", "content": "\n".join(lines)})
    return messages


_SUBJECT = re.compile(r"^(?:el usuario|la usuaria|el hablante|la hablante|usuario|user|the user)\s*[,:]?\s+", re.I)
_FIRST_PERSON = {
    "me gusta": "Le gusta", "me gustan": "Le gustan", "me encanta": "Le encanta", "me encantan": "Le encantan",
    "me interesa": "Le interesa", "me preocupa": "Le preocupa", "me duele": "Le duele", "me llamo": "Se llama",
    "me levanto": "Se levanta", "me acuesto": "Se acuesta", "me dedico": "Se dedica", "a mi me": "Le",
    "mi": "Su", "mis": "Sus", "tengo": "Tiene", "soy": "Es", "estoy": "Está", "vivo": "Vive", "trabajo": "Trabaja",
    "estudio": "Estudia", "quiero": "Quiere", "juego": "Juega", "voy": "Va", "prefiero": "Prefiere", "odio": "Odia",
    "necesito": "Necesita", "hago": "Hace", "practico": "Practica", "toco": "Toca", "tomo": "Toma", "como": "Come",
    "bebo": "Bebe", "leo": "Lee", "escribo": "Escribe", "corro": "Corre", "camino": "Camina", "cocino": "Cocina",
    "salgo": "Sale", "duermo": "Duerme", "hablo": "Habla", "uso": "Usa", "veo": "Ve", "cuido": "Cuida",
    "viajo": "Viaja", "llevo": "Lleva", "conozco": "Conoce", "he": "Ha", "naci": "Nació", "fui": "Fue",
    "tuve": "Tuvo", "estudie": "Estudió", "trabaje": "Trabajó", "vivi": "Vivió", "yo": "",
}
_INNER_FIRST_PERSON = (
    (re.compile(r"\bmis\b", re.I), "sus"), (re.compile(r"\bmi\b", re.I), "su"),
    (re.compile(r"\bme (gusta|gustan|encanta|encantan|interesa)\b", re.I), r"le \1"),
    (re.compile(r"\btengo\b", re.I), "tiene"), (re.compile(r"\bsoy\b", re.I), "es"),
    (re.compile(r"\bestoy\b", re.I), "está"),
)
_ABOUT_ASSISTANT = re.compile(r"\b(?:asistente|inteligencia artificial|la ia|holograma|chatbot)\b|^(?:te|tu|a ti)\b")
_SMALL_TALK = re.compile(
    r"^(?:saluda|dice hola|se despide|agradece|da las gracias|pregunta|quiere saber|le pregunta|pide|dijo|dice que|"
    r"esta (?:bien|cansad[oa]|aburrid[oa]|content[oa]|feliz)|se siente|tiene (?:hambre|sueno|frio|calor)|"
    r"esta (?!pensando en|planeando|considerando|valorando)\w+(?:ando|iendo)|habla con)\b"
)
_NAMING = re.compile(r"^(?:se llama|su nombre es|es)\s+(?P<n>[^\W\d_][\w '-]*?)\.?$")


def _drop_prefix(text: str, prefix_len: int) -> str:
    return text[prefix_len:].lstrip(" ,:")


def _third_person(text: str) -> str:
    f = fold(text)
    for first, third in sorted(_FIRST_PERSON.items(), key=lambda kv: -len(kv[0])):
        if f == first or f.startswith(first + " "):
            rest = _drop_prefix(text, len(first))
            text = f"{third} {rest}".strip() if third else rest
            break
    for pattern, replacement in _INNER_FIRST_PERSON:
        text = pattern.sub(replacement, text)
    return text


def clean_fact(text: str, person_name: str, assistant: str) -> tuple[str, str | None] | None:
    person_name = nfc(person_name)
    s = re.sub(r"\s+", " ", nfc(text)).strip().strip("-•*\"'«»“” ").strip()
    s = re.sub(r"^\d+[.)]\s*", "", s)
    if not s or "?" in s or "¿" in s:
        return None
    s = _SUBJECT.sub("", s)
    if person_name and fold(s).startswith(fold(person_name) + " "):
        s = _drop_prefix(s, len(person_name))
    s = _third_person(s)
    f = fold(s)
    naming = _NAMING.match(f.rstrip("."))
    if naming:
        named = s[naming.start("n"):naming.end("n")].strip()
        if person_name and fold(named) == fold(person_name):
            return f"Se llama {person_name}.", "identidad"
        if f.startswith(("se llama", "su nombre es")):
            return None if person_name else (clean_sentence(f"Se llama {named}"), "identidad")
    assistant_words = set(words(assistant))
    if assistant_words & set(words(s)) or _ABOUT_ASSISTANT.search(f) or _SMALL_TALK.match(f):
        return None
    s = clean_sentence(s, 180)
    return (s, None) if len(words(s)) >= 2 else None


def grounded(fact: str, user_words: frozenset[str]) -> bool:
    kw = keywords(fact)
    exact, weak = overlap(kw, user_words)
    return bool(kw) and 2 * (exact + weak) >= len(kw)


def parse_facts(raw: dict, person_name: str, assistant: str, user_text: str) -> list[tuple[str, str]]:
    if not isinstance(raw, dict):
        return []
    user_words = keywords(user_text)
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for category in CATEGORIES:
        items = raw.get(category)
        for item in items if isinstance(items, list) else []:
            cleaned = clean_fact(item, person_name, assistant) if isinstance(item, str) else None
            if cleaned is None or not grounded(cleaned[0], user_words):
                continue
            text, forced = cleaned
            key = " ".join(words(text))
            if key not in seen and len(out) < MAX_FACTS:
                seen.add(key)
                out.append((text, forced or category))
    return out


_SLOTS = (
    ("residencia", re.compile(r"^(?:ya no )?(?:vive|reside) en\b|^se (?:mudo|ha mudado|mudara|va a mudar) a\b")),
    ("puesto", re.compile(r"^(?:ya no )?trabaja (?:como|de)\b")),
    ("empleo", re.compile(r"^(?:ya no )?trabaja (?:en|para)\b")),
    ("edad", re.compile(r"^tiene \d+ anos\b")),
    ("pareja", re.compile(r"^(?:su|tiene (?:un|una)) (?:novio|novia|pareja|esposo|esposa|marido|mujer)"
                          r"(?: se llama| llamad[oa])\b")),
    ("estado civil", re.compile(r"^(?:ya no )?(?:es|esta) (?:solter|casad|divorciad|viud|separad)")),
)
_FAVOURITE = re.compile(r"^sus? (\w+(?: \w+)?) favorit[oa]s? (?:es|son)\b")


def slot(text: str) -> str | None:
    f = fold(text)
    for name, pattern in _SLOTS:
        if pattern.match(f):
            return name
    favourite = _FAVOURITE.match(f)
    return f"favorito {favourite.group(1)}" if favourite else None
