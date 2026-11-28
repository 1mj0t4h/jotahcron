from __future__ import annotations

import random

from .intents import ForgetIntent
from .textutil import fold, keywords, overlap

TOPIC_HIGH = 0.75
TOPIC_MID = 0.62
TOPIC_LOW = 0.50
MAX_ASK = 12

SCOPE_SCHEMA = {
    "type": "object",
    "properties": {
        "alcance": {"type": "string", "enum": ["ultimo", "tema", "todo", "nada"]},
        "tema": {"type": "string"},
    },
    "required": ["alcance", "tema"],
}
_SCOPE_SYSTEM = (
    "Clasificas lo que un usuario le pide a una asistente de voz con memoria. Responde \"ultimo\" si pide olvidar "
    "lo que acaba de decir, \"tema\" si pide olvidar algo concreto (pon el tema en pocas palabras), \"todo\" si pide "
    "olvidar todo sobre él, y \"nada\" si en realidad no pide borrar nada de la memoria."
)
_SCOPE_EXAMPLES = (
    ("olvida lo que hablamos de mi viaje a Cusco", '{"alcance": "tema", "tema": "mi viaje a Cusco"}'),
    ("borra la lista de la compra de la pizarra", '{"alcance": "nada", "tema": ""}'),
    ("uy no, eso no lo guardes", '{"alcance": "ultimo", "tema": ""}'),
)

PICK_SCHEMA = {
    "type": "object",
    "properties": {"borrar": {"type": "array", "items": {"type": "integer"}}},
    "required": ["borrar"],
}
_PICK_SYSTEM = (
    "El usuario pidió que olvides un tema. Recibes textos numerados. Devuelve los números de los textos que hablan "
    "de ese tema, aunque sea de pasada. No incluyas los que tratan de otra cosa."
)
_PICK_EXAMPLE = (
    "Tema: mi perro\n1. Tiene un perro llamado Toby.\n2. Le gusta el café.\n3. ayer llevé a Toby al veterinario",
    '{"borrar": [1, 3]}',
)

_REPLIES = {
    "confirm_all": ("¿Seguro que quieres que olvide todo lo que sé de ti? Dime que sí para confirmar.",
                    "Eso borrará todos mis recuerdos sobre ti. ¿Lo confirmas?"),
    "all": ("Hecho. Lo he olvidado todo, empezamos de cero.", "Listo, ya no recuerdo nada de ti. Empezamos de nuevo."),
    "expired": ("La confirmación caducó. Si quieres, pídemelo otra vez.",),
    "done": ("Hecho, ya lo olvidé.", "Listo, lo he borrado de mi memoria.", "Entendido, ya no lo recuerdo."),
    "nothing_topic": ("No tenía nada guardado sobre eso.", "No encontré nada sobre eso en mi memoria."),
    "nothing_last": ("No había nada reciente que olvidar.", "No tenía nada reciente que borrar."),
}


def reply(kind: str) -> str:
    return random.choice(_REPLIES[kind])


def scope_messages(utterance: str) -> list[dict]:
    messages = [{"role": "system", "content": _SCOPE_SYSTEM}]
    for said, answer in _SCOPE_EXAMPLES:
        messages += [{"role": "user", "content": said}, {"role": "assistant", "content": answer}]
    return messages + [{"role": "user", "content": utterance}]


def scope_from_llm(raw: dict, guess: ForgetIntent) -> ForgetIntent | None:
    scope = raw.get("alcance")
    if scope == "nada":
        return None
    if scope == "todo":
        return ForgetIntent("all")
    if scope == "ultimo":
        return ForgetIntent("last")
    if scope == "tema":
        topic = fold(str(raw.get("tema") or "")).strip()
        if keywords(topic):
            return ForgetIntent("topic", topic)
        return guess if guess.scope == "topic" else ForgetIntent("last")
    return guess


def classify(topic: frozenset[str], text: frozenset[str], similarity: float | None) -> str:
    exact, weak = overlap(topic, text)
    if (topic and exact == len(topic)) or (similarity is not None and similarity >= TOPIC_HIGH):
        return "yes"
    if exact + weak == 0 and (similarity is None or similarity < TOPIC_LOW):
        return "no"
    return "maybe"


def fallback(topic: frozenset[str], text: frozenset[str], similarity: float | None) -> bool:
    exact, weak = overlap(topic, text)
    if exact + weak and (similarity is None or similarity >= TOPIC_LOW):
        return True
    return similarity is not None and similarity >= TOPIC_MID


def pick_messages(topic: str, texts: list[str]) -> list[dict]:
    listing = "\n".join(f"{i}. {' '.join(t.split())[:200]}" for i, t in enumerate(texts, 1))
    return [
        {"role": "system", "content": _PICK_SYSTEM},
        {"role": "user", "content": _PICK_EXAMPLE[0]},
        {"role": "assistant", "content": _PICK_EXAMPLE[1]},
        {"role": "user", "content": f"Tema: {topic}\n{listing}"},
    ]


def picked(raw: dict, count: int) -> set[int]:
    values = raw.get("borrar") if isinstance(raw, dict) else None
    if not isinstance(values, list):
        return set()
    return {v - 1 for v in values if isinstance(v, int) and 1 <= v <= count}
