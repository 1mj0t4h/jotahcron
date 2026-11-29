from __future__ import annotations

import re
from dataclasses import dataclass

from .text import fold

LANGUAGES = ("es",)
ONLY_SPANISH = "Por ahora solo hablo español."

_FEMALE = r"(?:una? )?(?:mujer|chica|nena|senora|muchacha|dama|femenin[ao]|woman|female|girl|mulher|menina|feminin[ao])"
_MALE = r"(?:un )?(?:hombre|chico|varon|senor|muchacho|masculin[ao]|man|male|guy|homem|menino|masculin[ao])"
_ASK = (r"(?:y|and|e|habla\w*|hablar|hable|pon\w*|usa|use|cambia\w*|quiero|prefiero|speak|talk|use|fala\w*|fale|falar|"
        r"responde\w*|contesta\w*|answer|reply|switch|ahora)")
_VOICE = r"(?:(?:con |en |a |una )?(?:voz|voice) (?:de |of a |of |como )?)"

_GENDER = [
    ("f", re.compile(rf"\b{_ASK}\b.{{0,24}}\b(?:(?:como|like|com voz de|igual que) (?:a )?|{_VOICE}){_FEMALE}\b")),
    ("f", re.compile(rf"\b(?:voz|voice) (?:de |of a )?{_FEMALE}\b")),
    ("f", re.compile(rf"\b{_FEMALE} (?:voice|voz)\b")),
    ("m", re.compile(rf"\b{_ASK}\b.{{0,24}}\b(?:(?:como|like|com voz de|igual que) (?:a )?|{_VOICE}){_MALE}\b")),
    ("m", re.compile(rf"\b(?:voz|voice) (?:de |of a )?{_MALE}\b")),
    ("m", re.compile(rf"\b{_MALE} (?:voice|voz)\b")),
]
_RESET = re.compile(r"\b(?:tu|your|sua) (?:voz|voice) (?:normal|de siempre|original|usual|de sempre)\b|"
                    r"\b(?:voz|voice) (?:normal|original|de siempre)\b|\bvuelve a tu voz\b|\bnormal voice\b")

_LANGUAGE_NAMES = {
    "en": r"(?:ingles|english|ingle)",
    "pt": r"(?:portugues|portuguese|brasilero|brasileno|portugues de brasil)",
    "es": r"(?:espanol|castellano|spanish|espanhol)",
}
_LANGUAGE_ASK = (r"(?:habla\w*|hablar|hable|hablemos|responde\w*|contesta\w*|speak|talk|answer|reply|fala\w*|fale|"
                 r"falar|vamos a hablar|cambia\w* (?:a|al)|switch to|pasa\w* (?:a|al)|ahora)")


@dataclass(frozen=True)
class StyleRequest:
    gender: str | None = None
    language: str | None = None
    reset_voice: bool = False


def parse(text: str) -> StyleRequest | None:
    folded = " ".join(fold(text).replace("¿", " ").replace("?", " ").split())
    folded = re.sub(r"[^\w\s]", " ", folded)
    folded = " ".join(folded.split())
    if not folded or len(folded.split()) > 14:
        return None
    if re.search(r"\b(?:como se dice|como digo|que significa|traduc\w*|how do you say)\b", folded):
        return None
    language = None
    for code, names in _LANGUAGE_NAMES.items():
        if (re.search(rf"\b{_LANGUAGE_ASK}\b.{{0,20}}\b(?:en |in |em |al |a |o )?{names}\b", folded)
                or re.fullmatch(rf"(?:en |in |em )?{names}(?: por favor| please| por favor jota)?", folded)):
            language = code
            break
    gender = next((g for g, pattern in _GENDER if pattern.search(folded)), None)
    reset = gender is None and bool(_RESET.search(folded))
    if language is None and gender is None and not reset:
        return None
    return StyleRequest(gender=gender, language=language, reset_voice=reset)


_SAID = {
    "es": {"f": "Listo, ahora hablo con voz de mujer.", "m": "Listo, ahora hablo con voz de hombre.",
           "reset": "Listo, vuelvo a mi voz de siempre.", "language": "Listo, vuelvo a hablar en español.",
           "missing": "No tengo instalada esa voz: ejecuta setup.ps1 y vuelve a pedírmelo.",
           "language f": "Listo, vuelvo al español con voz de mujer.",
           "language m": "Listo, vuelvo al español con voz de hombre."},
    "en": {"f": "Okay, I'll speak with a woman's voice.", "m": "Okay, I'll speak with a man's voice.",
           "reset": "Okay, back to my usual voice.", "language": "Okay, from now on I'll speak English.",
           "missing": "That voice is not installed: run setup.ps1 and ask me again.",
           "language f": "Okay, from now on I'll speak English with a woman's voice.",
           "language m": "Okay, from now on I'll speak English with a man's voice."},
    "pt": {"f": "Pronto, agora falo com voz de mulher.", "m": "Pronto, agora falo com voz de homem.",
           "reset": "Pronto, voltei à minha voz de sempre.", "language": "Tudo bem, agora falo português.",
           "missing": "Essa voz não está instalada: execute o setup.ps1 e peça de novo.",
           "language f": "Tudo bem, agora falo português com voz de mulher.",
           "language m": "Tudo bem, agora falo português com voz de homem."},
}

REPLY_IN = {"en": "(Answer in English.)", "pt": "(Responda em português do Brasil.)"}


def confirmation(request: StyleRequest, language: str) -> str:
    said = _SAID.get(language, _SAID["es"])
    if request.language is not None and request.gender is not None:
        return said[f"language {request.gender}"]
    parts = []
    if request.language is not None:
        parts.append(said["language"])
    if request.gender is not None:
        parts.append(said[request.gender])
    elif request.reset_voice:
        parts.append(said["reset"])
    return parts[0] if parts else said["reset"]


def missing(language: str) -> str:
    return _SAID.get(language, _SAID["es"])["missing"]
