from __future__ import annotations

import importlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any, Callable

from ..config import ROOT, Config
from ..knowledge import configured_folder
from ..text import fold, words
from .spoken import NORMAL, mode_request

log = logging.getLogger(__name__)

NORMAL_MODE = {"id": NORMAL, "name": "Normal", "summary": "Jota y los personajes, como siempre."}
DEFINITION_FILE = "vertical.json"
_ID = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_TRACK = re.compile(r"^[A-Z]$")
MAX_FILE_BYTES = 1024 * 1024
HANDOFF_MIN_WORDS = 4


@dataclass
class Definition:
    id: str
    name: str
    summary: str
    host: str
    tracks: dict[str, dict]
    scenes: list[dict]
    folder: Path
    example: Path
    own: PurePosixPath | None
    module: ModuleType | None
    raw: dict = field(repr=False, default_factory=dict)
    more: list[Path] = field(default_factory=list)

    def mode(self) -> dict:
        return {"id": self.id, "name": self.name, "summary": self.summary}

    def track_of(self, persona_id: str) -> str | None:
        return next((key for key, track in self.tracks.items() if track.get("persona") == persona_id), None)


def _inside(base: Path, relative: str) -> Path | None:
    rel = PurePosixPath(str(relative).replace("\\", "/"))
    if not str(relative).strip() or rel.is_absolute() or ".." in rel.parts or ":" in str(relative):
        return None
    path = (base / Path(*rel.parts)).resolve()
    try:
        path.relative_to(base.resolve())
    except ValueError:
        return None
    return path


def _read_json(path: Path) -> Any:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"{path.name} pesa más de 1 MB")
    return json.loads(path.read_text(encoding="utf-8-sig"))


_ENCODING_PROBLEM = "no está guardado como UTF-8 (en el Bloc de notas: Guardar como, Codificación: UTF-8)"


def _json_problem(exc: json.JSONDecodeError) -> str:
    doc, pos = exc.doc or "", exc.pos
    if not doc.strip():
        return "el archivo está vacío"
    line_start = doc.rfind("\n", 0, pos) + 1
    line_end = doc.find("\n", pos)
    line = doc[line_start: line_end if line_end >= 0 else len(doc)]
    col = pos - line_start
    near = line[max(0, col - 24): col + 6].strip()
    nxt = doc[pos: pos + 1]
    msg = exc.msg
    if msg.startswith("Illegal trailing comma"):
        hint = "sobra una coma antes de «]»" if msg.endswith("array") else "sobra una coma antes de «}»"
    elif msg.startswith("Expecting property name"):
        number = re.search(r"(\d+),(\d+)", near)
        point = f"{number.group(1)}.{number.group(2)}" if number else "86.7"
        hint = ("sobra una coma antes de «}»" if nxt == "}" else
                f"un número tiene coma decimal (va con punto: {point}) o un nombre no tiene comillas")
    elif msg.startswith("Expecting value"):
        hint = ("sobra una coma antes de «]»" if nxt == "]" else
                "un texto va entre comillas, como \"maíz\"" if nxt.isalpha() else "falta un valor")
    elif msg.startswith("Expecting ',' delimiter"):
        hint = "falta una coma entre dos valores"
    elif msg.startswith("Expecting ':' delimiter"):
        hint = "falta «:» después de un nombre"
    elif msg.startswith("Unterminated string"):
        hint = "unas comillas no se cierran"
    elif msg.startswith("Invalid control character"):
        hint = "faltan las comillas que cierran un texto"
    elif msg.startswith("Extra data"):
        hint = "sobra algo después de la última «}»"
    else:
        hint = "algo está mal escrito"
    where = f"en la línea {exc.lineno}" + (f", cerca de «{near}»" if near else "")
    return f"no es JSON válido {where}: {hint}"


def _module(vertical_id: str) -> ModuleType | None:
    try:
        return importlib.import_module(f"{__package__}.{vertical_id.replace('-', '_')}")
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.endswith(vertical_id.replace("-", "_")):
            return None
        raise


def load_definition(folder: Path) -> Definition:
    raw = _read_json(folder / DEFINITION_FILE)
    if not isinstance(raw, dict):
        raise ValueError("vertical.json no es un objeto")
    vertical_id = str(raw.get("id") or "")
    if not _ID.match(vertical_id) or vertical_id == NORMAL:
        raise ValueError(f"id no válido: {vertical_id!r}")
    if vertical_id != folder.name:
        raise ValueError(f"el id {vertical_id!r} no coincide con la carpeta {folder.name!r}")
    name, summary = raw.get("name"), raw.get("summary")
    if not isinstance(name, str) or not name.strip() or not isinstance(summary, str):
        raise ValueError("faltan name o summary")
    tracks = raw.get("tracks") or {}
    if not isinstance(tracks, dict) or not all(_TRACK.match(str(k)) and isinstance(v, dict) and
                                               isinstance(v.get("persona", ""), str) for k, v in tracks.items()):
        raise ValueError("tracks no válidos")
    scenes = raw.get("scenes") or []
    if not isinstance(scenes, list) or not all(isinstance(s, dict) and _ID.match(str(s.get("id") or "")) and
                                               _ID.match(str(s.get("type") or "")) for s in scenes):
        raise ValueError("scenes no válidas")
    files = raw.get("data") or {}
    example = _inside(folder, str(files.get("example") or "")) if isinstance(files, dict) else None
    if example is None or not example.is_file():
        raise ValueError("falta el archivo de ejemplo (data.example)")
    own = None
    if isinstance(files, dict) and files.get("own"):
        rel = PurePosixPath(str(files["own"]).replace("\\", "/"))
        if rel.is_absolute() or ".." in rel.parts or ":" in str(files["own"]):
            raise ValueError("data.own tiene que ser una ruta dentro de la carpeta de documentos")
        own = rel
    more = []
    extra = files.get("more") if isinstance(files, dict) else None
    if extra is not None:
        if not isinstance(extra, list):
            raise ValueError("data.more tiene que ser una lista de archivos")
        for item in extra:
            path = _inside(folder, str(item or ""))
            if path is None or not path.is_file():
                raise ValueError(f"falta el archivo {item!r} de data.more")
            more.append(path)
    return Definition(id=vertical_id, name=name.strip(), summary=summary.strip(), host=str(raw.get("host") or "jota"),
                      tracks=tracks, scenes=scenes, folder=folder, example=example, own=own,
                      module=_module(vertical_id), raw=raw, more=more)


def load_definitions(folder: Path) -> dict[str, Definition]:
    found: dict[str, Definition] = {}
    try:
        entries = sorted(p for p in folder.iterdir() if p.is_dir() and not p.name.startswith((".", "_")))
    except OSError:
        return found
    for entry in entries:
        if not (entry / DEFINITION_FILE).is_file():
            continue
        try:
            definition = load_definition(entry)
            for path in (definition.example, *definition.more):
                _build(definition, _read_json(path), date.today())
        except Exception as exc:
            log.warning("vertical %s skipped: %s", entry.name, exc)
            continue
        found[definition.id] = definition
    return found


def _build(definition: Definition, source: Any, today: date) -> dict:
    module = definition.module
    if module is None:
        data = json.loads(json.dumps(source))
        if isinstance(data, dict):
            data.pop("_ayuda", None)
        return data
    return module.build(source, today)


def _signature(path: Path | None) -> tuple[int, int] | None:
    try:
        st = path.stat() if path is not None else None
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size) if st is not None else None


@dataclass
class _Computed:
    key: tuple
    data: dict
    example: bool
    problem: str | None
    own: bool = False
    blocks: dict[str, str | None] = field(default_factory=dict)
    marks: dict[tuple[str, str], list[re.Pattern]] = field(default_factory=dict)
    lots: list[dict] = field(default_factory=list)
    focus: int | None = None


_ALL_LOTS = re.compile(r" (?:mis|tus|los|todos (?:mis |los )?|que|cuales|cuantos|ver|muestrame|mostrame) "
                       r"(?:lotes|campos) ")
_ONE_LOT = re.compile(r" (?:lote|campo) ")
_EVERYTHING = re.compile(r" (?:todo|resumen|resumi\w*|resume\w*) ")
_LISTING_WORDS = frozenset("muestrame mostrame muestra mostra dibujame dibuja ver quiero mis tus los las lotes campos que "
                           "cuales cuantos tengo tenemos todos son hay dime decime me a de sobre hablame y por favor "
                           "jota hola oye cuales".split())
_NOT_A_LOT = frozenset("a gran puerto hasta hacia desde ciudad".split())
_PICK_WORDS = frozenset("el la los de del lote campo en por favor y ese este quiero ver muestrame mostrame pasame "
                        "hablame habla sobre a ok bueno dale si".split())

EXAMPLE_TAIL = "Es un dato de ejemplo."
ESTIMATE_TAIL = "Es una fecha estimada."
FIGURES_ARE_EXAMPLES = "Mis cifras son de ejemplo."


def _mark_pattern(mark: str) -> re.Pattern:
    folded = re.escape(fold(mark))
    if mark[:1].isdigit():
        return re.compile(rf"(?<![\d.,]){folded}(?![\d]|[.,]\d)")
    return re.compile(rf"\b{folded}\b")


def _question_tracks(scenes: list[dict], tokens: list[str]) -> set:
    joined = " " + " ".join(tokens) + " "
    forms = set(tokens) | {t[:-2] for t in tokens if t.endswith("es")} | {t[:-1] for t in tokens if t.endswith("s")}
    owners: dict[str, set] = {}
    for scene in scenes:
        if scene.get("general") is True:
            continue
        found = [str(word) for word in scene.get("words") or () if str(word) in forms]
        phrases = (" ".join(words(str(phrase))) for phrase in scene.get("phrases") or ())
        found += [key for key in phrases if key and f" {key} " in joined]
        for key in found:
            owners.setdefault(key, set()).add(scene.get("track"))
    return {next(iter(tracks)) for tracks in owners.values() if len(tracks) == 1}


class VerticalState:

    def __init__(self, cfg: Config, *, names: Callable[[str], str | None] | None = None,
                 today: Callable[[], date] = date.today):
        self.cfg = cfg
        self.names = names or (lambda persona_id: persona_id.capitalize())
        self.today = today
        folder = cfg.get("vertical.dir") or "vertical"
        self.folder = Path(str(folder)) if Path(str(folder)).is_absolute() else ROOT / str(folder)
        self.definitions = load_definitions(self.folder)
        self._computed: _Computed | None = None
        self._sent: str | None = None
        self._focus: str | None = None
        log.info("verticals in %s: %s", self.folder, ", ".join(self.definitions) or "none")


    def configured(self) -> str:
        return str(self.cfg.get("vertical.active") or NORMAL).strip().lower() or NORMAL

    def active_id(self) -> str:
        wanted = self.configured()
        return wanted if wanted in self.definitions else NORMAL

    def current(self) -> Definition | None:
        return self.definitions.get(self.active_id())

    def is_known(self, mode_id: Any) -> bool:
        return isinstance(mode_id, str) and (mode_id.strip().lower() == NORMAL or mode_id.strip().lower()
                                             in self.definitions)

    def modes(self) -> list[dict]:
        return [dict(NORMAL_MODE), *(d.mode() for d in self.definitions.values())]

    def spoken_request(self, text: str, names: set[str] | frozenset[str] = frozenset()) -> str | None:
        if self.cfg.get("vertical.voice_switch", True) is False:
            return None
        return mode_request(text, {d.id: d.name for d in self.definitions.values()}, names)

    def switch_line(self, mode_id: str) -> str:
        definition = self.definitions.get(mode_id)
        return f"Modo {definition.name}." if definition is not None else "Modo normal."


    def _own_path(self, definition: Definition) -> Path | None:
        if definition.own is None:
            return None
        return _inside(configured_folder(self.cfg), str(definition.own))

    def _compute(self) -> _Computed | None:
        definition = self.current()
        if definition is None:
            return None
        own = self._own_path(definition)
        today = self.today()
        key = (definition.id, _signature(definition.example), own, _signature(own), today,
               tuple(_signature(path) for path in definition.more), self._focus)
        if self._computed is not None and self._computed.key == key:
            return self._computed
        problem = None
        refused = None
        data = None
        if key[3] is not None:
            where = f"{configured_folder(self.cfg).name}/{definition.own}"
            try:
                source = _read_json(own)
                validate = getattr(definition.module, "validate", None)
                if validate is not None:
                    validate(source)
                data = _build(definition, source, today)
            except Exception as exc:
                reason = str(exc) if exc.__class__.__name__ == "Invalid" else (
                    _json_problem(exc) if isinstance(exc, json.JSONDecodeError) else
                    _ENCODING_PROBLEM if isinstance(exc, UnicodeDecodeError) else str(exc) or type(exc).__name__)
                refused = f"No uso tu archivo {where}: {reason}."
                log.warning("own data of %s not used: %s", definition.id, reason)
                data = None
            if data is not None and isinstance(data, dict) and data.get("ejemplo") is True:
                problem = (f"Uso tu archivo {where}, pero dice \"ejemplo\": true, así que los personajes lo presentan "
                           "como datos de ejemplo: si son tus datos, cámbialo a \"ejemplo\": false.")
        own_used = data is not None
        if data is None:
            try:
                data = _build(definition, _read_json(definition.example), today)
            except Exception as exc:
                log.warning("example data of %s unusable: %s", definition.id, exc)
                problem = f"No pude leer los datos de ejemplo de {definition.name}."
                data = {}
        example = bool(data.get("ejemplo")) if isinstance(data, dict) else True
        if refused and problem is None:
            source = data.get("fuente") if isinstance(data, dict) else None
            name = source.get("nombre") if isinstance(source, dict) else None
            meanwhile = "los datos de ejemplo" if example else f"el lote de {name}" if name else "el lote del modo"
            problem = f"{refused} Mientras tanto, uso {meanwhile}."
        lots = [data]
        for path in definition.more:
            try:
                lots.append(_build(definition, _read_json(path), today))
            except Exception as exc:
                log.warning("lot %s of %s unusable: %s", path.name, definition.id, exc)
        named = getattr(definition.module, "lot_name", None)
        focus = None
        if callable(named) and self._focus is not None:
            focus = next((i for i, lot in enumerate(lots) if isinstance(lot, dict) and lot.get("lote")
                          and fold(named(lot)) == self._focus), None)
        if focus is not None:
            data = lots[focus]
            example = bool(data.get("ejemplo"))
        self._computed = _Computed(key=key, data=data, example=example, problem=problem, own=own_used, lots=lots,
                                   focus=focus)
        return self._computed

    def _lot_tools(self) -> tuple[Definition, _Computed, ModuleType] | None:
        definition, computed = self.current(), self._compute()
        module = definition.module if definition is not None else None
        if (definition is None or computed is None or module is None or len(computed.lots) < 2
                or not callable(getattr(module, "lot_keys", None))):
            return None
        return definition, computed, module

    def _named_lots(self, text: str, computed: _Computed, module: ModuleType) -> list[int]:
        tokens = words(text)
        joined = " " + " ".join(tokens) + " "
        found = []
        for index, lot in enumerate(computed.lots):
            for key in module.lot_keys(lot):
                parts = words(key)
                if not parts:
                    continue
                if len(parts) > 1:
                    hit = f" {' '.join(parts)} " in joined
                else:
                    hit = any(t == parts[0] and (i == 0 or tokens[i - 1] not in _NOT_A_LOT)
                              for i, t in enumerate(tokens))
                if hit:
                    found.append(index)
                    break
        return found

    def notice(self, text: str) -> bool:
        tools = self._lot_tools()
        if tools is None:
            return False
        _, computed, module = tools
        named = self._named_lots(text, computed, module)
        if len(named) != 1:
            return False
        wanted = fold(module.lot_name(computed.lots[named[0]]))
        if wanted == self._focus:
            return False
        self._focus = wanted
        log.info("lot in focus: %s", wanted)
        return True

    def focus(self) -> str | None:
        return self._focus

    def lots_reply(self, text: str) -> str | None:
        tools = self._lot_tools()
        if tools is None:
            return None
        _, computed, module = tools
        tokens = words(text)
        if not tokens:
            return None
        joined = " " + " ".join(tokens) + " "
        named = self._named_lots(text, computed, module)
        lots = computed.lots
        if not named and _ALL_LOTS.search(joined) and set(tokens) <= _LISTING_WORDS:
            return module.overview(lots)
        if _EVERYTHING.search(joined) and (named or _ONE_LOT.search(joined)):
            if len(named) == 1:
                return module.summary(lots[named[0]])
            if not named and computed.focus is not None:
                return module.summary(lots[computed.focus])
            return module.which(lots)
        if len(named) == 1 and len(tokens) <= 6:
            keys = {w for key in module.lot_keys(lots[named[0]]) for w in words(key)}
            rest = [t for t in tokens if t not in keys and t not in _PICK_WORDS]
            if not rest:
                return module.intro(lots[named[0]])
        return None

    def problem(self) -> str | None:
        problems = []
        wanted = self.configured()
        if wanted != NORMAL and wanted not in self.definitions:
            problems.append(f"No conozco el modo «{wanted}»: sigo en modo normal.")
        computed = self._compute()
        if computed is not None and computed.problem:
            problems.append(computed.problem)
        return " ".join(problems) or None

    def view(self) -> dict:
        definition, computed = self.current(), self._compute()
        current = None
        if definition is not None and computed is not None:
            data = computed.data
            named = getattr(definition.module, "lot_name", None)
            if len(computed.lots) > 1 and callable(named) and isinstance(data, dict):
                data = {**data, "lotes": [{"nombre": named(lot), "data": lot} for lot in computed.lots
                                          if isinstance(lot, dict) and lot.get("lote")],
                        "foco": named(computed.lots[computed.focus]) if computed.focus is not None else None}
            current = {**definition.mode(), "host": definition.host, "tracks": definition.tracks,
                       "scenes": definition.scenes, "example": computed.example, "own": computed.own,
                       "data": data}
        return {"active": self.active_id(), "modes": self.modes(), "current": current, "problem": self.problem()}

    def message(self) -> dict:
        return {"type": "vertical", **self.view()}

    def check(self) -> dict | None:
        message = self.message()
        text = json.dumps(message, ensure_ascii=False, sort_keys=True)
        if text == self._sent:
            return None
        self._sent = text
        return message

    def sent(self) -> None:
        self._sent = json.dumps(self.message(), ensure_ascii=False, sort_keys=True)


    def track_of(self, persona_id: str) -> str | None:
        definition = self.current()
        return definition.track_of(persona_id) if definition is not None else None

    def handoff_target(self, text: str, active_id: str) -> str | None:
        definition = self.current()
        if definition is None or self.cfg.get("vertical.handoff", False) is not True:
            return None
        tokens = words(text)
        if len(tokens) < HANDOFF_MIN_WORDS:
            return None
        tracks = _question_tracks(definition.scenes, tokens)
        if len(tracks) != 1:
            return None
        spec = definition.tracks.get(tracks.pop())
        target = spec.get("persona") if isinstance(spec, dict) else None
        return target if target and target != active_id else None

    def greeting(self, persona_id: str) -> str | None:
        definition = self.current()
        if definition is None:
            return None
        name = self.names(persona_id) or persona_id
        track = definition.track_of(persona_id)
        focus = getattr(definition.module, "FOCUS", {}) if definition.module is not None else {}
        if track is not None:
            title = str(definition.tracks[track].get("title") or "")
            about = focus.get(track)
            line = f"Hola, soy {name}. {title}: {about}." if about else f"Hola, soy {name}. {title}."
            computed = self._compute()
            if computed is not None and self._kind(definition, computed, track) == "cifras":
                line += f" {FIGURES_ARE_EXAMPLES}"
            return line
        host = getattr(definition.module, "HOST_FOCUS", None) if definition.module is not None else None
        return f"Hola, soy {name}. {definition.name}: {host}." if host else f"Hola, soy {name}. {definition.name}."

    def _kind(self, definition: Definition, computed: _Computed, track: str | None) -> str:
        kind = getattr(definition.module, "kind", None) if definition.module is not None else None
        if callable(kind) and computed.data:
            try:
                return str(kind(computed.data, track))
            except Exception:
                log.exception("could not tell what the ficha of %s holds", definition.id)
        return "ejemplo" if computed.example else "propio"

    def example_tail(self, persona_id: str, text: str, said: list[str]) -> str:
        return self._tail(persona_id, text, said, "example_marks", "ejemplo", EXAMPLE_TAIL)

    def estimate_tail(self, persona_id: str, text: str, said: list[str]) -> str:
        return self._tail(persona_id, text, said, "estimate_marks", "estimad", ESTIMATE_TAIL)

    def _tail(self, persona_id: str, text: str, said: list[str], source: str, word: str, tail: str) -> str:
        definition, computed = self.current(), self._compute()
        if definition is None or computed is None or not computed.data:
            return ""
        key = (source, persona_id)
        if key not in computed.marks:
            marks = getattr(definition.module, source, None) if definition.module is not None else None
            try:
                found = list(marks(computed.data, definition.track_of(persona_id))) if callable(marks) else []
            except Exception:
                log.exception("could not list the %s of %s for %s", source, definition.id, persona_id)
                found = []
            computed.marks[key] = [_mark_pattern(mark) for mark in found]
        spoken = fold(" ".join([*said, text]))
        if not computed.marks[key] or word in spoken:
            return ""
        return f" {tail}" if any(mark.search(spoken) for mark in computed.marks[key]) else ""

    def prompt_block(self, persona_id: str) -> str | None:
        computed = self._compute()
        definition = self.current()
        if computed is None or definition is None:
            return None
        if persona_id not in computed.blocks:
            computed.blocks[persona_id] = self._block(definition, computed, persona_id)
        return computed.blocks[persona_id]

    def _block(self, definition: Definition, computed: _Computed, persona_id: str) -> str | None:
        module = definition.module
        facts = getattr(module, "facts", None) if module is not None else None
        focus = getattr(module, "FOCUS", {}) if module is not None else {}
        covers = getattr(module, "COVERS", {}) if module is not None else {}
        track = definition.track_of(persona_id)
        if track is not None:
            about = focus.get(track) or str(definition.tracks[track].get("title") or "").lower()
            lines = [f"Modo {definition.name}, track {track}: {about}."]
        else:
            lines = [f"Modo {definition.name}: presentas el lote."]
        several = len(computed.lots) > 1 and callable(getattr(module, "lot_name", None))
        if several:
            names = [module.lot_name(lot) for lot in computed.lots]
            listed = ", ".join(names[:-1]) + " y " + names[-1]
            lines[0] = lines[0].replace("presentas el lote.", f"presentas los lotes de la persona: {listed}.")
            if computed.focus is None:
                lines.append(f"Todavía no eligió lote: si pregunta por «mi lote» o «el lote» sin decir cuál, "
                             f"pregúntale cuál ({listed.replace(' y ', ' o ')}). Lo de abajo es de {names[0]}.")
            else:
                lines.append(f"Lote elegido: {names[computed.focus]}. Lo de abajo es de ese lote; si pregunta por otro, "
                             "que lo nombre.")
        unassigned = [key for key, spec in definition.tracks.items() if not spec.get("persona")]
        try:
            ficha = list(facts(computed.data, track)) if facts is not None and computed.data else []
            if track is None and facts is not None and computed.data:
                for key in unassigned:
                    ficha += [line for line in facts(computed.data, key) if line not in ficha]
        except Exception:
            log.exception("could not write the ficha of %s for %s", definition.id, persona_id)
            ficha = []
        what = self._kind(definition, computed, track)
        if ficha:
            lines.append({"ejemplo": "Datos de ejemplo:", "cifras": "Datos de ejemplo:",
                          "mixto": "Datos del lote:"}.get(what, "Datos de la persona:"))
            lines.extend(ficha)
        others = [(key, spec) for key, spec in definition.tracks.items() if key != track and spec.get("persona")]
        if others:
            parts = [f"{self.names(str(spec.get('persona'))) or spec.get('persona')} ve "
                     f"{covers.get(key) or focus.get(key) or str(spec.get('title') or '').lower()}"
                     for key, spec in others]
            lines.append("Otros temas: " + "; ".join(parts) + ".")
        if several and callable(getattr(module, "compare", None)):
            try:
                lines.append(module.compare(computed.lots))
            except Exception:
                log.exception("could not compare the lots of %s", definition.id)
        rule = ("Del campo di solo estos datos, con sus cifras en números, tal cual; si es de otro tema, di quién lo ve; "
                "si falta un dato, di que no lo tienes.")
        source = computed.data.get("fuente") if isinstance(computed.data, dict) else None
        name = source.get("nombre") if isinstance(source, dict) else None
        rule += {
            "ejemplo": " Son de ejemplo, no reales: dilo si preguntan.",
            "cifras": " El lote es real; estas cifras son de ejemplo: dilo si preguntan.",
            "mixto": (f" Son datos reales de satélite{', de ' + str(name) if name else ''}; un dato «de ejemplo» o "
                      "«estimado» dilo siempre con esas palabras."),
        }.get(what, " Los cargó la persona.")
        if track is None and what == "mixto":
            titles = [str(definition.tracks[key].get("title") or key).lower() for key in unassigned
                      if self._kind(definition, computed, key) in ("cifras", "ejemplo")]
            if titles:
                rule += f" Las cifras de {' y '.join(titles)} son de ejemplo: dilo si preguntan."
        lines.append(rule)
        return chr(10).join(lines)
