from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from .textutil import WORD_RE, fold, keywords, nfc

_CLAUSE_SEPARATORS = ".,;:!?¡¿\n"
_SENTENCE_END = re.compile(r"[.;!?¡¿\n]")

_FILLERS = frozenset("""
oye hey ey hola buenas buenos dias tardes noches por favor porfa porfis ok okay okey vale bueno mira y e pues
entonces ahora ya mejor eh em ah oh perdon perdona disculpa oiga escucha please just so and now also tambien solo
hi hello jaja jajaja ay uy bah mm mmm hmm uff
""".split())
_NEGATIONS = frozenset({"no", "nunca", "jamas", "tampoco", "never", "not", "dont", "don"})


def _clause_start(folded: str, pos: int) -> int:
    return max(folded.rfind(c, 0, pos) for c in _CLAUSE_SEPARATORS) + 1


def _only_fillers(segment: str, extra: frozenset[str]) -> bool:
    return all(w in _FILLERS or w in extra for w in WORD_RE.findall(segment))


def _assistant_words(assistant_name: str) -> frozenset[str]:
    return frozenset(WORD_RE.findall(fold(assistant_name)))


_NOT_NAMES = frozenset("""
yo tu el ella ellos ellas usted un una uno unos unas la las lo los su sus mi mis tus muy tan mas menos bien mal asi de
del en con por para que como quien nadie alguien todo toda nada solo sola otro otra nuevo nueva mismo misma este esta
ese esa aqui aca alli tuyo tuya tambien no si ya casi re super bastante demasiado medio
feliz felices triste alto alta bajo baja gordo gorda flaco flaca guapo guapa feo fea bueno buena malo mala joven viejo
vieja mayor menor grande pequeno pequena timido timida raro rara libre capaz fan fanatico fanatica humano humana
persona hombre mujer chico chica nino nina senor senora senorita mama papa madre padre hijo hija hermano hermana
abuelo abuela tio tia primo prima esposo esposa novio novia amigo amiga dueno duena jefe jefa vecino vecina cliente
real normal especial sincero sincera honesto honesta fuerte debil sano sana enfermo enferma listo lista tonto tonta
cansado cansada curioso curiosa vegetariano vegetariana vegano vegana zurdo zurda
ingeniero ingeniera medico medica doctor doctora profesor profesora maestro maestra estudiante abogado abogada
enfermero enfermera programador programadora desarrollador desarrolladora cocinero cocinera chef musico musica
artista escritor escritora disenador disenadora contador contadora arquitecto arquitecta policia bombero bombera
piloto vendedor vendedora empresario empresaria informatico informatica tecnico tecnica mecanico mecanica psicologo
psicologa dentista periodista actor actriz cantante obrero obrera jubilado jubilada electricista carpintero
carpintera agricultor agricultora secretario secretaria gerente administrador administradora analista cientifico
cientifica investigador investigadora veterinario veterinaria fotografo fotografa deportista futbolista peluquero
peluquera camarero camarera mesero mesera taxista chofer conductor conductora soldado militar
inteligente paciente diferente independiente consciente valiente presente docente pariente adolescente residente
creyente decente impaciente exigente eficiente prudente responsable amable
peruano peruana chileno chilena argentino argentina mexicano mexicana espanol espanola colombiano colombiana
venezolano venezolana ecuatoriano ecuatoriana boliviano boliviana uruguayo uruguaya paraguayo paraguaya cubano cubana
dominicano dominicana americano americana latino latina europeo europea frances francesa italiano italiana aleman
alemana ingles inglesa chino china japones japonesa coreano coreana ruso rusa brasileno brasilena limeno limena
invitado invitada ayer hoy manana anoche temprano tarde
a an the not so very really fine good great ok okay tired sorry happy sad here back home from in at on going gonna
trying looking sure ready done busy hungry sick bored new old your my his her glad alright well still only yes
engineer doctor teacher student nurse developer programmer single married friend user human man woman boy girl alone
cold hot late early excited nervous afraid scared sleepy lost fan just also
""".split())
_NOT_NAME_SUFFIXES = ("ista", "ero", "era", "ado", "ada", "ido", "ida", "oso", "osa", "ivo", "iva", "ble", "mente",
                      "ante", "logo", "loga", "ing")
_SOFT_TAIL = re.compile(r"\s*(?:$|[.,;:!?¡¿)]|(?:y|e|and|mucho gusto|encantad[oa]|de nuevo|otra vez|again|aqui|here)\b)")
_NAME_STOP = _NOT_NAMES | {"y", "e", "pero", "and", "but", "tengo", "vivo", "soy", "estoy", "trabajo", "porque",
                           "mucho", "gusto", "encantado", "encantada", "vez", "again", "im", "desde", "nice"}
_NAME_WORD = re.compile(r"[ \t]*([^\W\d_]+(?:['’-][^\W\d_]+)*)")

_EXPLICIT = re.compile(r"\b(?:me llamo|mi nombre es|my name is)\s+")
_SOFT = re.compile(r"\b(?:soy|i['’]?m|i am)\s+")
_HABLA = re.compile(r"\b(?:(?P<lead>te|le|aqui|aca)\s+)?habla\s+")
_GREETING = re.compile(r"^\W*(?:hola|buenas|buenos dias|buenas tardes|buenas noches|hey|hi|hello|ey)\b")


def _take_name(original: str, folded: str, pos: int, max_words: int,
               stop: frozenset[str] = _NAME_STOP) -> tuple[list[str], int]:
    taken: list[str] = []
    while len(taken) < max_words:
        m = _NAME_WORD.match(original, pos)
        if not m or folded[m.start(1):m.end(1)] in stop:
            break
        taken.append(m.group(1))
        pos = m.end()
    return taken, pos


def _display(name_words: list[str]) -> str:
    joined = " ".join(name_words)
    if joined.islower() or joined.isupper():
        return " ".join("-".join(p[:1].upper() + p[1:].lower() for p in w.split("-")) for w in name_words)
    return joined


def _known_after(original: str, folded: str, pos: int, known_names: list[str]) -> str | None:
    raw, _ = _take_name(original, folded, pos, 3, frozenset())
    for n in range(len(raw), 0, -1):
        match = _known(" ".join(raw[:n]), known_names)
        if match:
            return match
    return None


def _known(candidate: str, known_names: list[str]) -> str | None:
    c = fold(candidate)
    for name in known_names:
        if fold(name) == c:
            return name
    first = [n for n in known_names if fold(n).split()[:1] == c.split()[:1] and len(c.split()) == 1]
    return first[0] if len(first) == 1 else None


def _negated(folded: str, pos: int) -> bool:
    before = WORD_RE.findall(folded[_clause_start(folded, pos):pos])
    return bool(set(before[-2:]) & _NEGATIONS)


def detect_identity(text: str, known_names: Iterable[str] = (), assistant_name: str = "") -> str | None:
    original = nfc(text)
    folded = fold(original)
    known = [n for n in known_names if n]
    extra = _assistant_words(assistant_name) | {"yo"}

    for m in _EXPLICIT.finditer(folded):
        if _negated(folded, m.start()):
            continue
        if folded.startswith("me llamo", m.start()):
            prefix = folded[_clause_start(folded, m.start()):m.start()]
            if "llamó" in original[m.start():m.end()].lower() or not _only_fillers(prefix, extra):
                continue
        name_words, _ = _take_name(original, folded, m.end(), 3)
        match = _known_after(original, folded, m.end(), known)
        if match or name_words:
            return match or _display(name_words)

    soft = [(m, False) for m in _SOFT.finditer(folded)] + [(m, True) for m in _HABLA.finditer(folded)]
    for m, is_habla in sorted(soft, key=lambda pair: pair[0].start()):
        if _negated(folded, m.start()):
            continue
        match = _known_after(original, folded, m.end(), known)
        if match:
            return match
        name_words, end = _take_name(original, folded, m.end(), 2)
        if not name_words:
            continue
        prefix = folded[_clause_start(folded, m.start()):m.start()]
        if not _only_fillers(prefix, extra):
            continue
        if is_habla and not m.group("lead") and not _GREETING.match(folded):
            continue
        first = fold(name_words[0])
        if len(first) < 2 or (len(first) >= 6 and first.endswith(_NOT_NAME_SUFFIXES)):
            continue
        if not _SOFT_TAIL.match(folded, end):
            continue
        return _display(name_words)
    return None


_IMPERATIVE = re.compile(
    r"\b(?P<verb>"
    r"olvid[ae](?:lo|la|los|las|me|se)?|olvidate|olvidenlo"
    r"|borr[ae](?:lo|la|los|las|me)?"
    r"|elimin[ae](?:lo|la|los|las|me)?"
    r"|no (?:me |lo |la |los |las )?(?:recuerdes|recuerde|guardes|guarde|anotes|apuntes|memorices|grabes|registres)"
    r"|deja de (?:recordar|guardar|acordarte de)(?:lo|la|me)?"
    r"|(?:quita|saca)(?:lo|la)?(?=\b.*\bmemoria\b)"
    r"|forget|delete|erase|stop remembering|don'?t (?:remember|save|store|keep)"
    r"|remove(?=\b.*\bmemory\b)"
    r")\b"
)
_REQUEST = re.compile(
    r"\b(?:puedes|podrias|podria|puede|podes|pueden|quiero que|quisiera que|necesito que|te pido que|"
    r"me gustaria que|hazme el favor de|haz el favor de|i want you to|i need you to|can you|could you|would you|please)\s+"
    r"(?P<clitics>(?:(?:lo|la|los|las|me|te|eso|esto|por favor|ya|tambien|just)\s+)*)"
    r"(?P<verb>olvidar(?:lo|la|los|las|me|te)?|olvides|olvide|borrar(?:lo|la|los|las|me)?|borres|borre|"
    r"eliminar(?:lo|la|los|las|me)?|elimines|elimine|quitar(?:lo|la)?|quites|forget|delete|erase)\b"
)
_AMBIGUOUS_E_FORMS = {"olvide": "olvidé", "borre": "borré", "elimine": "eliminé"}
_E_FORM_OBJECT = re.compile(r"\s*(?:$|[.,;:!?]|(?:eso|esto|lo|todo|toda|mi|mis|que|cuanto|de|del|ello)\b)")

_TAIL_FILLERS = re.compile(r"(?:\s+(?:por favor|porfa|porfis|de tu memoria|de tu cabeza|de tus recuerdos|para siempre|"
                           r"ya|tambien|ahora|ahora mismo|please|from your memory|for good|ok|vale))+$")
_TIME_TAIL = re.compile(r"(?:\s+(?:la otra vez|el otro dia|ayer|hoy|antes|anoche|esta manana|hace (?:un )?rato|"
                        r"la semana pasada|el mes pasado|yesterday|today|earlier))+$")
_HEAD_FILLERS = re.compile(r"^(?:(?:por favor|porfa|porfis|please|ya|tambien|ahora|just)\s+)+")

_ALL = re.compile(
    r"^(?:todo(?: eso)?|absolutamente todo|everything|all of it|me|de mi|a mi|quien soy|who i am"
    r"|todo lo que (?:sabes|sepas|recuerdas|tienes|tengas|guardaste|has guardado|aprendiste|has aprendido|"
    r"te he dicho|te dije|te he contado|te conte)(?: (?:de|sobre|acerca de) mi(?: persona)?)?"
    r"|(?:toda )?mi informacion|(?:todos )?mis datos|(?:todos )?tus recuerdos|(?:toda )?tu memoria"
    r"|everything (?:you know )?about me|everything you know|all my data)$"
)
_LAST = re.compile(
    r"^(?:|eso|esto|ello|aquello|lo|la|de eso|de esto|eso ultimo|esto ultimo|lo ultimo|lo anterior|lo de antes"
    r"|lo de recien|nada de esto|nada de eso"
    r"|lo (?:ultimo )?que (?:te )?(?:acabo de |he )?(?:dije|decir|dicho|conte|contar|contado|mencione|mencionar)"
    r"|that|this|it|what i (?:just )?said|what i (?:just )?told you|the last thing(?: i said)?)$"
)
_TOPIC_MARKERS = (
    re.compile(r"^(?:todo )?(?:eso |lo |aquello )?(?:que (?:sabes|sepas|recuerdas|tienes|guardaste|has guardado|"
               r"te he dicho|te dije|te he contado|te conte|hablamos|dije|conte)\s+)?"
               r"(?:de|del|sobre|acerca de|respecto a|about)\s+(?P<t>.+)$"),
    re.compile(r"^(?:el hecho de )?que (?P<t>.+)$"),
    re.compile(r"^(?:that|the fact that) (?P<t>.+)$"),
    re.compile(r"^(?:everything|anything)\s+(?:about|on)\s+(?P<t>.+)$"),
)
_NOUN_PHRASE = re.compile(r"^(?:a |al )?(?:mi|mis|el|la|los|las|un|una|my|the|our) ")
_VAGUE_CLAUSE = re.compile(r"^(?:todo )?(?:lo|eso|aquello) que |^what ")


@dataclass(frozen=True)
class ForgetIntent:
    scope: str
    topic: str = ""
    sure: bool = True


def _find_forget(folded: str, original: str, extra: frozenset[str]) -> tuple[int, int, bool] | None:
    hits = []
    for m in _IMPERATIVE.finditer(folded):
        start, end, verb = m.start(), m.end(), m.group("verb")
        if not _only_fillers(folded[_clause_start(folded, start):start], extra):
            continue
        if verb in _AMBIGUOUS_E_FORMS:
            if _AMBIGUOUS_E_FORMS[verb] in original[start:end].lower() or not _E_FORM_OBJECT.match(folded, end):
                continue
        hits.append((start, end, verb.endswith("me")))
        break
    for m in _REQUEST.finditer(folded):
        before = WORD_RE.findall(folded[_clause_start(folded, m.start()):m.start()])
        if set(before) & _NEGATIONS:
            continue
        addressed = m.group("verb").endswith("me") or "me" in m.group("clitics").split()
        hits.append((m.start(), m.end(), addressed))
        break
    return min(hits) if hits else None


def _clean_phrase(chunk: str) -> str:
    phrase = " ".join(re.findall(r"[a-z0-9']+", chunk))
    phrase = _HEAD_FILLERS.sub("", phrase)
    return _TAIL_FILLERS.sub("", phrase).strip()


def _remainder(folded: str, end: int, extra: frozenset[str]) -> str:
    sentence = _SENTENCE_END.split(folded[end:], 1)[0]
    for chunk in sentence.split(","):
        phrase = _clean_phrase(chunk)
        if phrase and not _only_fillers(phrase, extra):
            return phrase
    return ""


def _fronted(folded: str, start: int, extra: frozenset[str]) -> str:
    sentence_start = max(folded.rfind(c, 0, start) for c in ".;!?¡¿\n") + 1
    words = [w for w in re.findall(r"[a-z0-9']+", folded[sentence_start:start]) if w not in _FILLERS and w not in extra]
    return " ".join(words)


def _topic(phrase: str) -> tuple[str, bool] | None:
    phrase = _TIME_TAIL.sub("", phrase)
    for pattern in _TOPIC_MARKERS:
        m = pattern.match(phrase)
        if m and keywords(m.group("t")):
            return m.group("t"), True
    if keywords(phrase):
        return phrase, bool(_NOUN_PHRASE.match(phrase))
    return None


def is_forget_request(text: str, assistant_name: str = "") -> bool:
    original = nfc(text)
    return _find_forget(fold(original), original, _assistant_words(assistant_name)) is not None


def parse_forget(text: str, assistant_name: str = "") -> ForgetIntent | None:
    original = nfc(text)
    folded = fold(original)
    extra = _assistant_words(assistant_name)
    found = _find_forget(folded, original, extra)
    if found is None:
        return None
    start, end, addressed_to_me = found
    rest = _remainder(folded, end, extra)
    if (addressed_to_me and not rest) or _ALL.match(rest):
        return ForgetIntent("all")
    if _LAST.match(rest):
        fronted = _topic(_fronted(folded, start, extra))
        return ForgetIntent("topic", *fronted) if fronted else ForgetIntent("last")
    topic = _topic(rest)
    if topic and not (_VAGUE_CLAUSE.match(rest) and not topic[1]):
        return ForgetIntent("topic", *topic)
    return ForgetIntent("last", sure=False)
