from __future__ import annotations

import difflib
import re
from typing import Iterable

from ..text import words

NORMAL = "normal"
MAX_WORDS = 6
FUZZY = 0.85

_COMMAND = frozenset(
    "pon ponme pone poner ponlo pongamos activa activar activame activalo activemos cambia cambiar cambiame cambiate "
    "cambiemos pasa pasar pasame pasate pasemos vuelve vuel volver volve volvamos vuelva regresa regresar regresemos entra "
    "entrar entremos usa usar usemos quiero quisiera queremos dame al a el en la lo los de del un por favor porfa "
    "porfavor ahora ya oye hola bueno ok vale y otra vez modo".split())
_EXIT = frozenset("sal salir sali salgamos salte quita quitar quitame saca sacar desactiva desactivar desactivalo "
                  "apaga apagar apagalo termina terminar cierra cerrar deja dejar".split())
_ENDING = re.compile(r"(?:tech|teck|tek|tex|tec|tch|teh)$")


def _canonical(word: str) -> str:
    return _ENDING.sub("tec", word)


def _same(heard: str, name: str) -> bool:
    a, b = _canonical(heard), _canonical(name)
    return a == b or (len(b) >= 5 and difflib.SequenceMatcher(None, a, b).ratio() >= FUZZY) or (
        len(a) >= 4 and 2 * len(a) >= len(b) and b.startswith(a))


def mode_request(text: str, modes: dict[str, str], names: Iterable[str] = ()) -> str | None:
    tokens = words(text)
    if not 2 <= len(tokens) <= MAX_WORDS or "modo" not in tokens:
        return None
    allowed = _COMMAND | _EXIT | set(names)
    keys = {mode_id: {"".join(words(mode_id)), "".join(words(name))} for mode_id, name in modes.items()}
    keys[NORMAL] = {NORMAL}
    for i, token in enumerate(tokens):
        if token != "modo":
            continue
        for span in (2, 1):
            heard = "".join(tokens[i + 1:i + 1 + span])
            if len(tokens[i + 1:i + 1 + span]) < span:
                continue
            found = next((mode_id for mode_id, spellings in keys.items()
                          if any(_same(heard, s) for s in spellings)), None)
            if found is None:
                continue
            rest = tokens[:i] + tokens[i + 1 + span:]
            if any(t not in allowed for t in rest):
                return None
            if found != NORMAL and any(t in _EXIT for t in rest):
                return NORMAL
            if found == NORMAL and any(t in _EXIT for t in rest):
                return None
            return found
    return None
