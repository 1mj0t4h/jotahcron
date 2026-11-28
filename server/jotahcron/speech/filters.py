from __future__ import annotations

import re
import unicodedata

_HALLUCINATIONS = {
    "gracias por ver", "gracias por ver el video", "muchas gracias por ver", "muchas gracias por ver el video",
    "gracias por ver este video", "gracias por mirar", "gracias por su atencion y hasta la proxima",
    "subtitulos realizados por la comunidad de amara org", "subtitulos por la comunidad de amara org",
    "subtitulado por la comunidad de amara org", "subtitulos en espanol", "subtitulos realizados por",
    "suscribete", "suscribete al canal", "no olvides suscribirte", "no olvides suscribirte al canal",
    "dale like y suscribete", "like y suscribete", "hasta el proximo video", "nos vemos en el proximo video",
    "aplausos", "risas",
}
_FILLERS = {"mm", "mmm", "hmm", "eh", "ehm", "ah", "uh", "um", "em", "oh"}
_ANNOTATION = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|[♪♫]+")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def simplify(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^a-z0-9ñ]+", " ", text).split())


def _is_noise(sentence: str) -> bool:
    key = simplify(sentence)
    return not key or key in _HALLUCINATIONS or "amara org" in key or all(w in _FILLERS for w in key.split())


def clean_transcript(text: str) -> str:
    text = _ANNOTATION.sub(" ", text or "")
    kept = [s.strip() for s in _SENTENCE_END.split(text) if not _is_noise(s)]
    return " ".join(" ".join(kept).split())
