from __future__ import annotations

import math
import re
import unicodedata

WORD_RE = re.compile(r"[a-z0-9]+")

_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}

STOPWORDS = frozenset("""
a al algo alguien algun alguna algunas alguno algunos ante antes aqui asi aun aunque bajo bien cada casi como con
contra cual cuales cualquier cuando cuanto de del desde donde dos e el ella ellas ello ellos en entre era eramos eran
eres es esa esas ese eso esos esta estaba estaban estado estamos estan estar estas este esto estos estoy fue fueron fui
ha habia han has hasta hay he hemos la las le les lo los mas me mi mia mias mio mios mis mucho muy nada ni no nos
nosotros nuestra nuestro o os otra otro para pero poco por porque que quien se sea ser si sido siempre sin sobre solo
son soy su sus suya suyo tal tambien tan tanto te tengo ti tiene tienen tienes tener tenia todo toda todos todas tu tus
tuya tuyo un una uno unos unas usted ustedes vez vosotros y ya yo
gusta gustan gustaba encanta encantan quiero quiere quieres puedo puede puedes hago hace haces hacer dije dijo dice
digo decir dicho conte conto contado sabes sabe se llama llamo llamas voy va vas iba
hoy ayer manana anoche ahora luego despues semana mes ano anos dia dias
cosa cosas tema temas dato datos memoria recuerdo recuerdos informacion parte vida
olvida olvidar olvides borra borrar elimina eliminar quita
the an and or of to in on at for with my your his her its our their me you he she it we they is are was were be been
am im i have has had do does did not no yes this that these those what about from so just
""".split())


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def fold(text: str) -> str:
    return "".join((unicodedata.normalize("NFD", ch)[0].lower()[:1] or ch) for ch in nfc(text))


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", fold(name)).strip("-")[:40].strip("-")
    return slug or "persona"


def is_reserved_slug(slug: str) -> bool:
    return slug in _RESERVED


def words(text: str) -> list[str]:
    return WORD_RE.findall(fold(text))


def singular(word: str) -> str:
    if len(word) > 4 and word.endswith("es") and word[-3] not in "aeiou":
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def keywords(text: str) -> frozenset[str]:
    out = set()
    for w in words(text):
        if len(w) < 2 or w in STOPWORDS:
            continue
        s = singular(w)
        if s not in STOPWORDS:
            out.add(s)
    return frozenset(out)


def overlap(query: frozenset[str], doc: frozenset[str]) -> tuple[int, int]:
    exact = len(query & doc)
    weak = sum(1 for q in query - doc if len(q) >= 5 and any(len(d) >= 5 and d[:5] == q[:5] for d in doc))
    return exact, weak


def keyword_similarity(query: frozenset[str], doc: frozenset[str]) -> float:
    if not query or not doc:
        return 0.0
    exact, weak = overlap(query, doc)
    return (exact + 0.5 * weak) / math.sqrt(len(query) * len(doc))


def clean_sentence(text: str, limit: int = 300) -> str:
    text = re.sub(r"\s+", " ", text).strip().strip("\"'«»“”").strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0]
    if not text:
        return ""
    text = text[0].upper() + text[1:]
    return text if text[-1] in ".!?…" else text + "."


def snippet(text: str, limit: int = 160) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"
