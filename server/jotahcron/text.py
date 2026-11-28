from __future__ import annotations

import difflib
import re
import unicodedata

TERMINATORS = ".!?…"
CLOSERS = "\"'”’»)]"
SENTENCE_OPENERS = "¿¡\"'«“(["
ABBREVIATIONS = frozenset({
    "sr", "sra", "srta", "dr", "dra", "ud", "uds", "vd", "vds", "lic", "lcda", "ing", "prof", "profa", "arq",
    "mtro", "mtra", "núm", "num", "pág", "pag", "tel", "av", "avda", "aprox", "dpto", "depto", "cía", "ej",
    "art", "cap", "vol", "fig", "ed",
    "mr", "mrs", "ms", "st", "vs", "jr", "approx",
})

EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U00002B00-\U00002BFF"
    "\U0000FE0E\U0000FE0F\U0000200D\U000020E3\U000E0020-\U000E007F]"
)


def fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(text))


class SentenceSplitter:

    def __init__(self, *, early_flush_chars: int = 0, min_clause_chars: int = 20, max_chars: int = 240):
        self._buf = ""
        self._early_flush_chars = early_flush_chars
        self._min_clause_chars = min_clause_chars
        self._max_chars = max_chars
        self._emitted = 0

    def feed(self, text: str) -> list[str]:
        self._buf += text
        return self._drain(final=False)

    def flush(self) -> list[str]:
        out = self._drain(final=True)
        rest, self._buf = self._buf.strip(), ""
        if rest:
            out.append(rest)
        return out

    def _drain(self, final: bool) -> list[str]:
        out: list[str] = []
        while (cut := self._find_cut(final)) is not None:
            sentence, self._buf = self._buf[:cut].strip(), self._buf[cut:]
            if sentence:
                out.append(sentence)
                self._emitted += 1
        return out

    def _find_cut(self, final: bool) -> int | None:
        buf, n, i = self._buf, len(self._buf), 0
        while i < n:
            ch = buf[i]
            if ch == "\n" and buf[:i].strip():
                return i + 1
            if ch not in TERMINATORS:
                i += 1
                continue
            j = i
            while j < n and buf[j] in TERMINATORS:
                j += 1
            while j < n and buf[j] in CLOSERS:
                j += 1
            if j < n and not (buf[j].isspace() or EMOJI.match(buf[j])):
                i = j
                continue
            end, nxt = _absorb_emoji(buf, j)
            if nxt >= n:
                if final:
                    return end
                return self._fallback_cut()
            if _ends_sentence(buf, i, j, buf[nxt]):
                return end
            i = j
        return self._fallback_cut()

    def _fallback_cut(self) -> int | None:
        buf = self._buf
        if self._emitted == 0 and self._early_flush_chars and len(buf) >= self._early_flush_chars:
            cut = _last_clause_boundary(buf, self._min_clause_chars)
            if cut:
                return cut
        if len(buf) >= self._max_chars:
            return _last_clause_boundary(buf, self._min_clause_chars) or buf.rfind(" ", 0, self._max_chars) + 1 or None
        return None


def _absorb_emoji(buf: str, j: int) -> tuple[int, int]:
    end, k, n = j, j, len(buf)
    while True:
        while k < n and buf[k].isspace():
            k += 1
        if k < n and EMOJI.match(buf[k]):
            while k < n and EMOJI.match(buf[k]):
                k += 1
            end = k
            continue
        return end, k


def _ends_sentence(buf: str, i: int, j: int, nxt: str) -> bool:
    marks = buf[i:j]
    if "?" in marks or "!" in marks:
        return True
    starts_sentence = nxt.isupper() or nxt.isdigit() or nxt in SENTENCE_OPENERS
    if "…" in marks or marks.startswith(".."):
        return starts_sentence
    word = re.search(r"[\w.]+$", buf[:i])
    if word:
        token = word.group(0).lower()
        if token in ABBREVIATIONS or "." in token or (len(token) == 1 and token.isalpha()):
            return False
        if token.isdigit() and not buf[: word.start()].strip():
            return False
    return not nxt.islower()


def _last_clause_boundary(buf: str, min_chars: int) -> int:
    best = 0
    for match in re.finditer(r"[,;:—](?=\s)", buf):
        if match.end() >= min_chars:
            best = match.end()
    return best


def split_sentences(text: str) -> list[str]:
    splitter = SentenceSplitter()
    return splitter.feed(text) + splitter.flush()


NO_END_WORDS = frozenset({
    "el", "la", "los", "las", "lo", "un", "una", "unos", "unas", "al", "del",
    "a", "ante", "bajo", "con", "contra", "de", "desde", "en", "entre", "hacia", "hasta", "para", "por", "según",
    "sin", "sobre", "tras", "durante", "mediante",
    "y", "e", "o", "u", "ni", "pero", "sino", "que", "porque", "pues", "aunque", "si", "como", "cuando", "donde",
    "mientras",
    "mi", "mis", "tu", "tus", "su", "sus", "nuestro", "nuestra", "nuestros", "nuestras", "vuestro", "vuestra",
    "me", "te", "se", "nos", "os", "le", "les",
    "muy", "más", "menos", "tan", "cada", "otro", "otra", "otros", "otras", "este", "esta", "estos", "estas", "ese",
    "esa", "esos", "esas", "aquel", "aquella", "no", "ya",
    "es", "son", "era", "eran", "fue", "ser", "está", "están", "estar", "ha", "han", "he", "has", "hemos", "hay",
    "haber", "puede", "puedes", "pueden", "debes", "debe", "quiero", "quieres", "voy", "vas", "va", "vamos",
    "suele", "suelen", "tienes", "tiene",
    "the", "a", "an", "of", "to", "in", "on", "at", "for", "with", "and", "or", "but", "that", "this", "my", "your",
    "is", "are", "was", "were", "be", "has", "have", "can", "will", "would", "should", "could", "very",
})
PAUSE_WORDS = frozenset({
    "y", "e", "o", "u", "ni", "pero", "sino", "porque", "pues", "aunque", "que", "cuando", "donde", "como",
    "mientras", "si", "para", "con", "sin", "por", "hasta", "desde", "según", "entonces",
    "and", "but", "because", "so", "that", "when", "which", "who", "where", "while", "if", "with",
})
NUMBER_WORDS = frozenset({
    "uno", "una", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez", "once", "doce", "trece",
    "catorce", "quince", "dieciséis", "diecisiete", "dieciocho", "diecinueve", "veinte", "treinta", "cuarenta",
    "cincuenta", "sesenta", "setenta", "ochenta", "noventa", "cien", "ciento", "mil", "millón", "millones",
})
CLAUSE_MARKS = ",;:—"
_WORD = re.compile(r"\S+")
_PAIRS = (("¿", "?"), ("¡", "!"), ("(", ")"), ("«", "»"), ("“", "”"))


class Piece(str):

    open: bool

    def __new__(cls, text: str, open: bool = False) -> "Piece":
        piece = super().__new__(cls, text)
        piece.open = open
        return piece


class PieceSplitter(SentenceSplitter):

    def __init__(self, *, first_min_words: int = 3, first_max_words: int = 4, early_words: int = 8,
                 clause_min_words: int = 4, long_clause_words: int = 14, max_chars: int = 240):
        super().__init__(max_chars=max_chars)
        self._first_min = first_min_words
        self._first_max = first_max_words
        self._early_words = early_words
        self._clause_min = clause_min_words
        self._long_clause = long_clause_words
        self._words_out = 0
        self._final = False
        self._open_cut = False

    def feed(self, text: str) -> list[Piece]:
        return super().feed(text)

    def flush(self) -> list[Piece]:
        self._final = True
        out = self._drain(final=True)
        rest, self._buf = self._buf.strip(), ""
        if rest:
            out.append(Piece(rest))
        return out

    def _drain(self, final: bool) -> list[Piece]:
        out: list[Piece] = []
        while True:
            self._open_cut = False
            cut = self._find_cut(final)
            if cut is None:
                return out
            text, self._buf = self._buf[:cut].strip(), self._buf[cut:]
            if text:
                out.append(Piece(text, self._open_cut))
                self._emitted += 1
                self._words_out += len(text.split())

    def _fallback_cut(self) -> int | None:
        cut = None if self._final else self._piece_cut()
        if cut is None:
            cut = super()._fallback_cut()
        self._open_cut = cut is not None
        return cut

    def _piece_cut(self) -> int | None:
        buf = self._buf
        words = list(_WORD.finditer(buf))
        early = self._words_out < self._early_words
        least = self._first_min if early else self._clause_min
        fallback = beyond = None
        pause = None
        whole = [w for w in words if w.end() < len(buf)]
        for k, word in enumerate(whole):
            n = k + 1
            text = word.group()
            nxt = words[k + 1].group() if k + 1 < len(words) else None
            if not _may_end_piece(buf, word, text, nxt, first=k == 0):
                continue
            clause = text.rstrip(CLOSERS)[-1:] in CLAUSE_MARKS
            if clause and n >= least:
                return word.end()
            if nxt is None:
                continue
            pauses = _bare(nxt) in PAUSE_WORDS and k + 1 < len(whole)
            if early:
                if pauses and n >= least:
                    return word.end()
                if self._emitted == 0 and 2 <= n <= self._first_max:
                    fallback = word.end()
                elif self._emitted == 0 and n > self._first_max and beyond is None:
                    beyond = word.end()
            elif pauses and n >= self._clause_min + 1:
                pause = word.end()
        if early and len(whole) > self._first_max:
            return fallback or beyond
        if not early and len(whole) >= self._long_clause:
            return pause
        return None


def _has_digit(word: str) -> bool:
    return any(ch.isdigit() for ch in word)


def _bare(word: str) -> str:
    return word.strip(CLOSERS + CLAUSE_MARKS + TERMINATORS + SENTENCE_OPENERS + "-–").lower()


def _may_end_piece(buf: str, match: re.Match, text: str, nxt: str | None, *, first: bool) -> bool:
    end = text.rstrip(CLOSERS)
    if not end or end[-1] in TERMINATORS:
        return False
    core = _bare(text)
    if not core or core in NO_END_WORDS or "." in core or core in ABBREVIATIONS:
        return False
    if nxt is not None:
        if not (nxt[0].isalnum() or nxt[0] in SENTENCE_OPENERS):
            return False
        if _has_digit(core) and nxt[0].isdigit():
            return False
        if (core in NUMBER_WORDS or _has_digit(core)) and _bare(nxt) in {"y", "e", "o", "u", "a"}:
            return False
        if not first and text[0].isupper() and nxt[0].isupper():
            return False
        if _bare(nxt) in {"de", "del"}:
            return False
    head = buf[: match.end()]
    if any(head.count(a) > head.count(b) for a, b in _PAIRS) or head.count('"') % 2:
        return False
    return True


def open_for_speech(text: str, mark: str = ",") -> str:
    text = text.rstrip()
    if not mark or not text or text[-1] in CLAUSE_MARKS or text[-1] in TERMINATORS:
        return text
    return text + mark


COMPLETE, INCOMPLETE, UNSURE = "complete", "incomplete", "unsure"
_SHORT_WHOLE = frozenset({"hola", "gracias", "adios", "chao", "buenas", "basta", "silencio", "sigue",
                          "continua", "repite", "perdon", "genial", "perfecto", "listo", "vale", "ok", "okay",
                          "bien", "claro", "hello", "thanks", "stop"})
_DANGLING = frozenset({
    "el", "la", "los", "las", "un", "una", "unos", "unas", "al", "del",
    "a", "ante", "bajo", "con", "contra", "de", "desde", "en", "entre", "hacia", "hasta", "para", "por", "sin",
    "sobre", "tras", "durante", "y", "e", "o", "u", "ni", "pero", "sino", "que", "porque", "pues", "aunque", "si",
    "mientras", "mi", "mis", "tu", "tus", "su", "sus", "nuestro", "nuestra", "nuestros", "nuestras",
    "the", "an", "of", "to", "in", "on", "at", "for", "with", "and", "or", "but", "my", "your",
})


def utterance_end(text: str, names: frozenset[str] | set[str] = frozenset()) -> str:
    tokens = words(text)
    if not tokens:
        return UNSURE
    stripped = text.strip().rstrip(CLOSERS)
    last = _bare(_WORD.findall(stripped)[-1]) if stripped else ""
    if last in _DANGLING:
        return INCOMPLETE
    if stripped.endswith((",", "...", "…", ":", ";", "-", "—")):
        return INCOMPLETE
    if (is_stop_word(text) or parse_confirmation(text) is not None or all(t in names for t in tokens)
            or all(t in _SHORT_WHOLE for t in tokens)):
        return COMPLETE
    if len(tokens) <= 2:
        return INCOMPLETE
    return COMPLETE


_CODE_FENCE = re.compile(r"```.*?(?:```|$)", re.S)
_MD_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"\b(?:https?://)?(?:www\.)?((?:[\w-]+\.)+[a-z]{2,})(?:/(?:\S*[^\s.,;:!?…)])?)?", re.I)
_INLINE_CODE = re.compile(r"`([^`]*)`")
_TAG = re.compile(r"</?[A-Za-z][\w-]*>")
_LINE_MARKER = re.compile(r"(?m)^\s*(?:#{1,6}\s+|>\s*|[-*+•·]\s+|\d{1,3}[.)]\s+)")
_JUNK = re.compile(r"[*_#~^|<>\[\]{}=`\\]")
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([,.;:!?…])")
_SPACES = re.compile(r"\s+")


def _url_host(match: re.Match) -> str:
    whole = match.group(0)
    if "://" not in whole and not whole.lower().startswith("www.") and "/" not in whole:
        return whole
    return match.group(1)


def speakable(text: str) -> str:
    text = _CODE_FENCE.sub(" ", text)
    text = _MD_LINK.sub(r"\1", text)
    text = _URL.sub(_url_host, text)
    text = _INLINE_CODE.sub(r"\1", text)
    text = _TAG.sub(" ", text)
    text = _LINE_MARKER.sub("", text)
    text = EMOJI.sub("", text)
    text = _JUNK.sub("", text)
    text = _SPACES.sub(" ", text).strip()
    text = _SPACE_BEFORE_PUNCT.sub(r"\1", text)
    return text if any(ch.isalnum() for ch in text) else ""


_DECIMAL_POINT = re.compile(r"(?<![\w.,])(\d+)\.(\d{1,2})(?!\d)(?![.,]\d)")
_NUMBER_WORD = (r"(?:cero|un|uno|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|trece|catorce|quince"
                r"|dieci\w+|veinte|veinti\w+|treinta|cuarenta|cincuenta|sesenta|setenta|ochenta|noventa|cien|ciento"
                r"|\w*cientos|quinientos|mil)")
_SPOKEN_POINT = re.compile(rf"\b({_NUMBER_WORD}) punto (?={_NUMBER_WORD}\b)", re.I)
_POINT_AT_END = re.compile(rf"\b(?!un[ao]?\b)({_NUMBER_WORD}) punto$", re.I)
_POINT_AT_START = re.compile(rf"^punto (?={_NUMBER_WORD}\b)", re.I)
_ENDS_IN_NUMBER = re.compile(rf"(?:\b{_NUMBER_WORD}|\d)$", re.I)
_THOUSANDS = re.compile(r"(?<![\w.,])[1-9]\d{0,2}(?:\.\d{3})+(?!\w)(?!\.\d)")


def decimal_comma(text: str, before: str = "") -> str:
    text = _THOUSANDS.sub(lambda m: m.group(0).replace(".", ""), text)
    text = _DECIMAL_POINT.sub(r"\1,\2", text)
    text = _SPOKEN_POINT.sub(r"\1 coma ", text)
    text = _POINT_AT_END.sub(r"\1 coma", text)
    if _ENDS_IN_NUMBER.search(before.rstrip()) and _POINT_AT_START.match(text):
        text = "coma" + text[len("punto"):]
    return text


EMOTIONS = ("neutral", "happy", "sad", "angry", "surprised", "relaxed")

_EMOTION_CUES: dict[str, tuple[str, str]] = {
    "happy": (r"\bjaj|\bjej|genial|que bien|me alegr|encantad|\bfeliz|felicidades|enhorabuena|estupend|maravill"
              r"|fantastic|excelente|que guay|\bgreat\b|\bglad\b|\bhappy\b|\bawesome\b|\blove it\b",
              "😊😀😃😄😁🙂🥰😍🎉❤😂🤗"),
    "sad": (r"lo siento|\blament|que pena|\btrist|\bpena\b|echo de menos|\bsorry\b|\bsad\b|que lastima",
            "😢😞😔😭💔🙁"),
    "angry": (r"enfad|molest|furios|\brabia|\bodio\b|\bharto|\bharta|indign|\bangry\b|\bannoy", "😠😡🤬"),
    "surprised": (r"\bvaya\b|\bguau|\bwow\b|increible|no me digas|en serio\?|de verdad\?|sorpren|\bostras\b"
                  r"|\bno puede ser\b", "😮😲😯🤯😱"),
    "relaxed": (r"tranquil|\bcalma|relaj|descans|sin prisa|\bpaz\b|respira|\brelax|\bcalm\b|con calma", "😌🧘"),
}
_EMOTION_RE = {name: (re.compile(pattern), emoji) for name, (pattern, emoji) in _EMOTION_CUES.items()}


def guess_emotion(text: str) -> str:
    folded = fold(text)
    scores = {
        name: len(regex.findall(folded)) + sum(text.count(e) for e in emoji)
        for name, (regex, emoji) in _EMOTION_RE.items()
    }
    if "?!" in text or "!?" in text:
        scores["surprised"] += 1
    best = max(scores, key=lambda name: scores[name])
    return best if scores[best] > 0 else "neutral"


_NO_PHRASES = (("no",), ("nop",), ("nope",), ("cancela",), ("cancelar",), ("cancelalo",), ("dejalo",),
               ("espera",), ("ni", "hablar"), ("mejor", "no"), ("todavia", "no"), ("aun", "no"))
_YES_PHRASES = (("si",), ("sip",), ("claro",), ("hazlo",), ("dale",), ("adelante",), ("vale",), ("ok",),
                ("okay",), ("venga",), ("confirmo",), ("correcto",), ("exacto",), ("borralo",), ("borra",),
                ("yes",), ("sure",), ("afirmativo",), ("de", "acuerdo"), ("por", "supuesto"), ("eso", "es"))


def _has_phrase(tokens: list[str], phrases: tuple[tuple[str, ...], ...]) -> bool:
    return any(tuple(tokens[i : i + len(p)]) == p for p in phrases for i in range(len(tokens) - len(p) + 1))


def parse_confirmation(text: str) -> bool | None:
    tokens = words(text)
    if _has_phrase(tokens, _NO_PHRASES):
        return False
    if _has_phrase(tokens, _YES_PHRASES):
        return True
    return None


STOP_WORDS = frozenset({"no", "noo", "nooo", "noooo", "nop", "nope", "nov", "nou"})
STOP_MAX_WORDS = 3


def is_stop_word(text: str) -> bool:
    tokens = words(text)
    return 0 < len(tokens) <= STOP_MAX_WORDS and all(token in STOP_WORDS for token in tokens)


def stop_word_spots(text: str) -> list[float]:
    folded = fold(text)
    size = max(1, len(folded))
    return [match.start() / size for match in re.finditer(r"[a-z0-9]+", folded) if match.group() in STOP_WORDS]


def is_echo(heard: str, spoken: str, *, threshold: float = 0.6, min_words: int = 3) -> bool:
    heard_words, spoken_words = words(heard), words(spoken)
    if len(heard_words) < min_words or not spoken_words:
        return False
    matcher = difflib.SequenceMatcher(None, heard_words, spoken_words, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return matched / len(heard_words) >= threshold
