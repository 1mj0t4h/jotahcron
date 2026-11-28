from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote

from .interfaces import Relation
from .text import fold, words

HURT_HALF_LIFE = timedelta(minutes=45)
RECENT_LEFT_WINDOW = timedelta(hours=1)
DESCRIBE_WINDOW = timedelta(days=1)
EVENTS_KEPT = 20
FUZZY_RATIO = 0.8

BUCKETS = ("none", "mild", "hurt", "very_hurt")
_FAREWELL_KEYS = {"none": "calm", "mild": "calm", "hurt": "hurt", "very_hurt": "very_hurt"}
DEFAULT_FAREWELL = "Te paso con {other}."
PITCH_RANGE = (-6.0, 6.0)
SPEED_RANGE = (0.7, 1.3)
PORTRAIT_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")
CHARACTERS_URL = "/characters/"
ORB = "orb"
GENDERS = ("f", "m", "n")

_MALE = frozenset("m male man h hombre masculino".split())
_NEUTRAL = frozenset("n neutral neutro neutra x ninguno none".split())


def parse_gender(value: Any) -> str:
    text = fold(str(value or "").strip())
    if text in _MALE or text.startswith("masc"):
        return "m"
    if text in _NEUTRAL or text.startswith("neut"):
        return "n"
    return "f"


def default_voice(gender: str) -> str:
    return "auto:m" if gender == "m" else "auto:f"


def find_portrait(folder: Path | None) -> Path | None:
    if folder is None:
        return None
    try:
        files = [f for f in folder.iterdir() if f.suffix.lower() in PORTRAIT_SUFFIXES and f.is_file()]
    except OSError:
        return None
    return min(files, key=lambda f: (f.name.lower(), f.name), default=None)


def portrait_url(folder_name: str, file_name: str) -> str:
    return CHARACTERS_URL + quote(folder_name) + "/" + quote(file_name)


def portrait_spec(avatar: str) -> str:
    parts = avatar.split("/")
    if len(parts) == 2 and all(parts) and Path(parts[1]).suffix.lower() in PORTRAIT_SUFFIXES:
        return portrait_url(parts[0], parts[1])
    return avatar


def _slug(value: Any) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", fold(str(value or ""))).strip("-")


def _key(value: str) -> str:
    return "".join(words(value))


def _clamp(value: Any, low: float = 0.0, high: float = 1.0, default: float = 0.5) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return min(high, max(low, number))


@dataclass(frozen=True, eq=False)
class Persona:
    id: str
    name: str
    gender: str = "f"
    aliases: tuple[str, ...] = ()
    role: str = ""
    description: str = ""
    temperament: str = ""
    sensitivity: float = 0.5
    voice: str | None = None
    pitch: float = 0.0
    speed: float = 1.0
    avatar: str = "auto"
    tint: str | None = None
    farewells: dict[str, tuple[str, ...]] = field(default_factory=dict)

    @classmethod
    def from_config(cls, entry: Any) -> Persona | None:
        if not isinstance(entry, dict):
            return None
        persona_id = _slug(entry.get("id") or entry.get("name"))
        if not persona_id:
            return None
        gender = parse_gender(entry.get("gender"))
        aliases = entry.get("aliases") if isinstance(entry.get("aliases"), list) else []
        farewells = entry.get("farewells") if isinstance(entry.get("farewells"), dict) else {}
        tint = entry.get("tint")
        return cls(
            id=persona_id,
            name=str(entry.get("name") or persona_id.capitalize()).strip() or persona_id.capitalize(),
            gender=gender,
            aliases=tuple(str(a).strip() for a in aliases if str(a).strip()),
            role=" ".join(str(entry.get("role") or "").split()),
            description=str(entry.get("description") or "").strip(),
            temperament=str(entry.get("temperament") or "").strip(),
            sensitivity=_clamp(entry.get("sensitivity")),
            voice=str(entry.get("voice") or default_voice(gender)),
            pitch=_clamp(entry.get("pitch"), *PITCH_RANGE, default=0.0),
            speed=_clamp(entry.get("speed"), *SPEED_RANGE, default=1.0),
            avatar=portrait_spec(str(entry.get("avatar") or "auto")),
            tint=str(tint) if isinstance(tint, str) and tint.strip() else None,
            farewells={str(k): tuple(str(line) for line in v if str(line).strip())
                       for k, v in farewells.items() if isinstance(v, list)},
        )

    def with_voice(self, voice: Any = None, pitch: Any = None, speed: Any = None) -> Persona:
        return replace(self, voice=str(voice).strip() or self.voice if voice is not None else self.voice,
                       pitch=self.pitch if pitch is None else _clamp(pitch, *PITCH_RANGE, default=self.pitch),
                       speed=self.speed if speed is None else _clamp(speed, *SPEED_RANGE, default=self.speed))

    @property
    def keys(self) -> tuple[str, frozenset[str]]:
        return _key(self.name), frozenset(k for k in (_key(a) for a in self.aliases) if k)


FALLBACK = Persona(id="jota", name="Jota", gender="n", aliases=("yota", "hota", "iota", "j"), voice="auto:f",
                   pitch=-2.5, avatar=ORB)


class Registry:

    def __init__(self, section: Any, avatars_dir: Path | None = None, characters_dir: Path | None = None):
        section = section if isinstance(section, dict) else {}
        entries = section.get("list") if isinstance(section.get("list"), list) else []
        items: dict[str, Persona] = {}
        for entry in entries:
            persona = Persona.from_config(entry)
            if persona is not None and persona.id not in items:
                items[persona.id] = persona
        self.items: list[Persona] = list(items.values()) or [FALLBACK]
        self.avatars_dir = avatars_dir
        self.characters_dir = characters_dir
        wanted = _slug(section.get("active"))
        self.active_id: str = wanted if wanted in items else self.items[0].id

    def __len__(self) -> int:
        return len(self.items)

    def __iter__(self):
        return iter(self.items)

    def get(self, persona_id: str | None) -> Persona | None:
        return next((p for p in self.items if p.id == persona_id), None)

    @property
    def active(self) -> Persona:
        return self.get(self.active_id) or self.items[0]

    def others(self, persona_id: str) -> list[Persona]:
        return [p for p in self.items if p.id != persona_id]

    def name_of(self, persona_id: str | None) -> str:
        persona = self.get(persona_id)
        return persona.name if persona else str(persona_id or "").capitalize()

    def portrait(self, persona: Persona) -> str | None:
        if self.characters_dir is None:
            return None
        found = find_portrait(self.characters_dir / persona.id)
        return portrait_url(persona.id, found.name) if found is not None else None

    def avatar(self, persona: Persona) -> str:
        if persona.avatar != "auto":
            return persona.avatar
        portrait = self.portrait(persona)
        if portrait is not None:
            return portrait
        if self.avatars_dir is not None and (self.avatars_dir / f"{persona.id}.vrm").is_file():
            return f"/avatars/{persona.id}.vrm"
        return ORB if persona.gender == "n" else f"procedural-{persona.gender}"

    def public(self, persona: Persona | None = None) -> dict:
        persona = persona or self.active
        return {"id": persona.id, "name": persona.name, "gender": persona.gender, "role": persona.role,
                "voice": persona.voice, "pitch": persona.pitch, "speed": persona.speed, "avatar": self.avatar(persona),
                "tint": persona.tint}


def _as_personas(personas: Iterable[Any]) -> list[Persona]:
    out = []
    for p in personas:
        persona = p if isinstance(p, Persona) else Persona.from_config(p)
        if persona is not None:
            out.append(persona)
    return out


def _iso(now: datetime) -> str:
    return now.isoformat(timespec="seconds")


def _parse(ts: Any) -> datetime | None:
    if not isinstance(ts, str) or not ts:
        return None
    try:
        parsed = datetime.fromisoformat(ts)
    except ValueError:
        return None
    return parsed.replace(tzinfo=None) if parsed.tzinfo else parsed


def _left_since(rel: Relation, since: datetime) -> int:
    return sum(1 for e in rel.events if isinstance(e, dict) and e.get("type") == "left"
               and (_parse(e.get("ts")) or datetime.min) >= since)


def decay(rel: Relation, now: datetime) -> Relation:
    since = _parse(rel.updated_at)
    hurt = rel.hurt
    if since is not None and hurt > 0:
        elapsed = max(0.0, (now - since).total_seconds())
        hurt *= 0.5 ** (elapsed / HURT_HALF_LIFE.total_seconds())
    return replace(rel, hurt=round(hurt, 4), updated_at=_iso(now))


def on_left(rel: Relation, other_id: str, now: datetime, sensitivity: float) -> Relation:
    rel = decay(rel, now)
    s = _clamp(sensitivity)
    recent = _left_since(rel, now - RECENT_LEFT_WINDOW)
    hurt = min(1.0, rel.hurt + 0.35 * s * (1 + 0.25 * min(recent, 4)))
    ts = _iso(now)
    events = [*rel.events, {"ts": ts, "type": "left", "other": other_id}][-EVENTS_KEPT:]
    return replace(rel, hurt=round(hurt, 4), affinity=round(_clamp(rel.affinity - 0.03 * s), 4),
                   switched_away=rel.switched_away + 1, last_left_at=ts, last_left_for=other_id, updated_at=ts,
                   events=events)


def on_exchange(rel: Relation, now: datetime) -> Relation:
    rel = decay(rel, now)
    return replace(rel, hurt=round(rel.hurt * 0.85, 4), affinity=round(_clamp(rel.affinity + 0.01), 4),
                   last_active_at=_iso(now))


def forget_since(rel: Relation, since: datetime, now: datetime, sensitivity: float) -> Relation:
    kept = [e for e in rel.events if (_parse(e.get("ts")) or datetime.min) < since]
    if len(kept) == len(rel.events):
        return rel
    replay = Relation(persona_id=rel.persona_id)
    for event in kept:
        moment = _parse(event.get("ts"))
        if event.get("type") == "left" and moment is not None:
            replay = on_left(replay, str(event.get("other") or ""), moment, sensitivity)
    hurt = min(decay(rel, now).hurt, decay(replay, now).hurt)
    left = [e for e in kept if e.get("type") == "left"]
    dropped = sum(1 for e in rel.events if e.get("type") == "left") - len(left)
    last = left[-1] if left else {}
    return replace(rel, hurt=round(hurt, 4), switched_away=max(0, rel.switched_away - dropped),
                   last_left_at=last.get("ts"), last_left_for=last.get("other"), updated_at=_iso(now), events=kept)


def bucket(rel: Relation) -> str:
    if rel.hurt < 0.15:
        return "none"
    if rel.hurt < 0.4:
        return "mild"
    if rel.hurt < 0.7:
        return "hurt"
    return "very_hurt"


def mood_emotion(rel: Relation) -> str | None:
    return {"hurt": "sad", "very_hurt": "angry"}.get(bucket(rel))


def farewell_emotion(rel: Relation) -> str:
    return {"none": "relaxed", "mild": "neutral", "hurt": "sad", "very_hurt": "angry"}[bucket(rel)]


def _elapsed(delta: timedelta, now: datetime, then: datetime) -> str:
    seconds = delta.total_seconds()
    if seconds < 3 * 60:
        return "Hace un momento"
    if seconds < 45 * 60:
        return "Hace unos minutos"
    if seconds < 90 * 60:
        return "Hace una hora"
    if then.date() == now.date():
        return "Hace unas horas"
    if then.date() == (now - timedelta(days=1)).date():
        return "Ayer"
    return "Hace unos días"


def _feeling(level: str, gender: str) -> str:
    o = "o" if gender == "m" else "a"
    return {
        "none": "No le das importancia: habla con normalidad.",
        "mild": "Te dolió un poco, pero apenas se nota: como mucho, algún comentario suelto y con humor.",
        "hurt": f"Ahora te sientes dolid{o} y algo celos{o}. Que se note con sutileza en tu tono, sin reproches "
                "largos y sin repetirlo en cada frase.",
        "very_hurt": f"Ahora te sientes muy dolid{o} y celos{o}: estás más sec{o} y distante. Que se note en tu "
                     "tono, sin insultos ni reproches largos; si te tratan con cariño, se te va pasando.",
    }[level]


def describe(rel: Relation, persona: Persona, person_name: str | None, other_name: str | None,
             now: datetime) -> str | None:
    level = bucket(decay(rel, now))
    left_at = _parse(rel.last_left_at)
    recent = left_at is not None and now - left_at <= DESCRIBE_WINDOW
    if level == "none" and not recent:
        return None
    parts = []
    if left_at is not None:
        who = person_name or "la persona con la que hablas"
        sentence = (f"{_elapsed(now - left_at, now, left_at)} {who} te dejó para hablar con "
                    f"{other_name or 'otro personaje'}")
        times = _left_since(rel, now - DESCRIBE_WINDOW)
        if times >= 2:
            sentence += f"; ya van {times} veces"
        parts.append(sentence + ".")
    parts.append(_feeling(level, persona.gender))
    return " ".join(parts)


def farewell(persona: Persona, rel: Relation, other_name: str, person_name: str = "") -> str:
    key = _FAREWELL_KEYS[bucket(rel)]
    lines = persona.farewells.get(key) or persona.farewells.get("calm") or (DEFAULT_FAREWELL,)
    line = lines[max(0, rel.switched_away - 1) % len(lines)]
    values = {"other": other_name, "person": person_name or "", "name": persona.name}
    try:
        return line.format_map(values).strip()
    except (KeyError, ValueError, IndexError):
        return line.strip()


def relation_summary(rel: Relation, now: datetime) -> dict:
    current = decay(rel, now)
    return {"bucket": bucket(current), "hurt": round(current.hurt, 3), "affinity": round(current.affinity, 3),
            "switched_away": rel.switched_away, "last_left_for": rel.last_left_for}


_GREETINGS = frozenset("hola ola holi tola oye ore oiga hey ey eh ei buenas buenos buen dia dias tardes noches hi "
                       "hello".split())
_ARTICLES = frozenset("a al el la con".split())

_TRIGGERS = [re.compile(p) for p in (
    r"\b(?:quiero|quisiera|necesito|dejame|puedo|podria|me gustaria|prefiero)\s+(?:volver\s+a\s+)?hablar"
    r"(?:\s+\w+){0,2}?\s+con\s+",
    r"\b[ph]asame\s+(?:a|con)\s+",
    r"\bponme\s+(?:a\s+|con\s+)",
    r"(?<!\bse )\bpone\s+con\s+",
    r"\bllama\s+a\s+",
    r"\btrae(?:me)?\s+a\s+",
    r"\bque\s+venga\s+",
    r"\bcambia(?:me|r)?\s+(?:a|con)\s+",
    r"\bmejor\s+con\s+",
    r"\b(?:let me|can i|could i|i want to|i'd like to|i would like to)\s+(?:talk|speak)\s+(?:to|with)\s+",
    r"\bswitch\s+(?:me\s+)?(?:to|over to)\s+",
)]
_NEGATED = re.compile(r"\b(?:no|nunca|tampoco|ni|don't|dont|do not)\s+(?:[\w']+\s+){0,2}$")


def _fuzzy(token: str, key: str) -> bool:
    return (abs(len(token) - len(key)) <= 1 and len(key) >= 4
            and difflib.SequenceMatcher(None, token, key).ratio() >= FUZZY_RATIO)


def _match(token: str, persona: Persona, *, fuzzy: bool = True) -> bool:
    name, aliases = persona.keys
    return bool(token) and (token == name or token in aliases or (fuzzy and _fuzzy(token, name)))


def _named_at(tokens: list[str], i: int, personas: list[Persona]) -> tuple[Persona, int] | None:
    if i >= len(tokens):
        return None
    if i + 1 < len(tokens):
        joined = tokens[i] + tokens[i + 1]
        for persona in personas:
            if _match(joined, persona, fuzzy=False):
                return persona, 2
    for persona in personas:
        if _match(tokens[i], persona):
            return persona, 1
    return None


def mentions(text: str, personas: Iterable[Any]) -> list[str]:
    cast, tokens, found = _as_personas(personas), words(text), []
    i = 0
    while i < len(tokens):
        hit = _named_at(tokens, i, cast)
        if hit is None:
            i += 1
            continue
        if hit[0].id not in found:
            found.append(hit[0].id)
        i += hit[1]
    return found


def _greeting_only(tokens: list[str], cast: list[Persona]) -> Persona | None:
    if not 1 <= len(tokens) <= 3:
        return None
    for i in range(len(tokens)):
        hit = _named_at(tokens, i, cast)
        if hit is None:
            continue
        rest = tokens[:i] + tokens[i + hit[1]:]
        if all(t in _GREETINGS for t in rest):
            return hit[0]
    return None


def detect_switch(text: str, personas: Iterable[Any], active_id: str | None) -> str | None:
    cast = _as_personas(personas)
    if len(cast) < 2 or not text.strip():
        return None
    folded = fold(text)
    for trigger in _TRIGGERS:
        for match in trigger.finditer(folded):
            if _NEGATED.search(folded[: match.start()]):
                continue
            tokens = words(folded[match.end():])[:3]
            while tokens and tokens[0] in _ARTICLES:
                tokens.pop(0)
            hit = _named_at(tokens, 0, cast)
            if hit is not None and hit[0].id != active_id:
                return hit[0].id
    greeted = _greeting_only(words(folded), cast)
    if greeted is not None and greeted.id != active_id:
        return greeted.id
    return None


_REQUEST_ONLY = _GREETINGS | _ARTICLES | frozenset(
    "quiero quisiera queria necesito dejame deja puedo podria podrias puedes me te gustaria prefiero volver vuelve "
    "hablar habla pasame hasame pasa pasas ponme pone pon llama llamame llamar trae traeme traer que venga vengas "
    "venir cambia cambiame cambiar mejor ahora ya otra vez un una momento rato poco por favor porfa porfis porfavor "
    "gracias ok vale bueno y let talk speak to can i could want would like switch over please now again".split())


def carries_request(text: str, personas: Iterable[Any]) -> bool:
    cast, tokens = _as_personas(personas), words(text)
    i = 0
    while i < len(tokens):
        hit = _named_at(tokens, i, cast)
        if hit is not None:
            i += hit[1]
        elif tokens[i] in _REQUEST_ONLY:
            i += 1
        else:
            return True
    return False


_TRIO = re.compile(r"\bjuicio\s+de\s+(?:los|las)\s+(?:3|tres)\b"
                   r"|\b(?:quiero|quisiera|queremos|hagan|hagamos|empiecen|empecemos)\s+(?:el|un)\s+juicio\b"
                   r"|\b(?:ver|hablar\s+con|escuchar|oir)\s+(?:a\s+)?(?:(?:los|las)\s+(?:3|tres)|todos|todas)\b")
_TRIO_SHORT = re.compile(r"\b(?:los|las)\s+(?:3|tres)\b|\bel\s+juicio\b")
_TRIO_WORDS = frozenset("quiero quisiera ver el la juicio de los las 3 tres a todos todas hablar con escuchar oir "
                        "por favor ahora otra vez volver vuelvan venid vengan".split())
_ADDRESS_NEXT = frozenset("quiero quisiera necesito dime dame que como crees opinas piensas tu puedes podrias sabes "
                          "ayudame explicame cuentame escucha mira tengo te dinos cual cuando donde por "
                          "vale".split())
_QUIET_WORDS = frozenset("callense callaos callate calla callad silencio basta ya esta para paren parad alto stop "
                         "por favor chicos ok vale porfa bueno".split())
_QUIET_CORE = frozenset("callense callaos callate calla callad silencio basta ya paren parad alto stop".split())
_QUICK = re.compile(r"\b(?:rapido|rapida|resumen|resume|resumid|resuman|al grano|en corto|en una frase)\b")


def detect_trio(text: str) -> bool:
    folded = fold(text)
    return bool(_TRIO.search(folded) or (len(words(folded)) <= 5 and _TRIO_SHORT.search(folded)))


def trio_question(text: str) -> bool:
    if "?" in text:
        return True
    return sum(1 for t in words(text) if t not in _TRIO_WORDS) >= 4


def addressed(text: str, personas: Iterable[Any]) -> str | None:
    cast = _as_personas(personas)
    folded = fold(text)
    spans = list(re.finditer(r"[^\W_]+", folded))
    tokens = [m.group(0) for m in spans]
    start = 0
    while start < len(tokens) and tokens[start] in _GREETINGS:
        start += 1
    hit = _named_at(tokens, start, cast)
    if hit is None:
        return None
    end = start + hit[1]
    if end >= len(tokens):
        return hit[0].id
    between = folded[spans[end - 1].end():spans[end].start()]
    if re.search(r"[,:;.!?¿¡]", between) or tokens[end] in _ADDRESS_NEXT:
        return hit[0].id
    return None


def detect_command(text: str) -> str | None:
    tokens = words(text)
    if not tokens:
        return None
    if len(tokens) <= 4 and all(t in _QUIET_WORDS for t in tokens) and any(t in _QUIET_CORE for t in tokens):
        return "quiet"
    if _QUICK.search(fold(text)):
        return "quick"
    return None


def wake_check(text: str, personas: Iterable[Any], active_id: str | None) -> tuple[bool, str | None]:
    cast = _as_personas(personas)
    named = mentions(text, cast)
    if not named:
        return False, None
    target = detect_switch(text, cast, active_id)
    if target is not None or active_id in named or len(cast) < 2:
        return True, target
    tokens = words(text)
    start = 0
    while start < len(tokens) and tokens[start] in _GREETINGS:
        start += 1
    first = _named_at(tokens, start, cast)
    if first is not None and first[0].id != active_id:
        return True, first[0].id
    tail = re.search(r",\s*([^\W\d_]+(?:\s+[^\W\d_]+)?)\s*[?!.¿¡]*\s*$", fold(text))
    if tail is not None:
        last = _named_at(words(tail.group(1)), 0, cast)
        if last is not None and last[0].id != active_id:
            return True, last[0].id
    return True, None
