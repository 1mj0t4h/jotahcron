from __future__ import annotations

import asyncio
import base64
import csv
import importlib
import inspect
import io
import json
import logging
import math
import os
import re
import secrets
import stat
import struct
import threading
import time
import unicodedata
import warnings
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime, time as clock, timedelta
from pathlib import Path, PurePosixPath
from typing import Any, Awaitable, Callable, Iterable
from xml.etree import ElementTree

import numpy as np

from .config import ROOT, Config

log = logging.getLogger(__name__)

SUPPORTED = frozenset({".txt", ".md", ".pdf", ".docx", ".doc", ".xlsx", ".xlsm", ".xls", ".csv"})
IMAGES_DIR = "imagenes"
_NOT_DOCUMENTS = frozenset({"people", IMAGES_DIR})

CHUNK_CHARS = 700
OVERLAP_CHARS = 120
SPLIT_LINE_CHARS = 200
SNIPPET_CHARS = 700
EMBED_BATCH = 1
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_XML_BYTES = 64 * 1024 * 1024
MAX_DOC_CHARS = 500_000
MAX_ROWS = 10_000
MAX_FILES = 2_000
MAX_PASSES = 3
SCAN_TTL_S = 2.0
RETRY_S = 15.0
SAVE_EVERY_S = 10.0
FRESH_S = 3.0
QUERY_CACHE = 64
CACHE_VERSION = 1

DEFAULT_TOP_K = 3
DEFAULT_MIN_SCORE = 0.30
DEFAULT_WINDOW = 0.10
DEFAULT_WAIT_S = 0.8
DEFAULT_PAUSE_S = 6.0

_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ENCRYPTED_PACKAGE = "EncryptedPackage".encode("utf-16-le")
_WORD = frozenset({".docx", ".doc"})
_EXCEL = frozenset({".xlsx", ".xlsm", ".xls"})
_DOC_HINT = "ábrelo en Word y guárdalo como .docx"
_XLS_HINT = "ábrelo en Excel y guárdalo como .xlsx"
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u00ad\u200b-\u200d\u2060\ufeff]")
_SPACES = re.compile(r"[ \t\u00a0\u2000-\u200a\u202f\u205f\u3000]+")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
_NUMBER_CHARS = re.compile(r"[\s$€£¥%+\-–.,:/()\d]+")
_HYPHEN_BREAK = re.compile(r"([a-záéíóúüñ])-\n([a-záéíóúüñ])")


class Unreadable(Exception):
    pass


class MissingPackage(Unreadable):
    def __init__(self, module: str, what: str):
        super().__init__(f"para leer {what} falta el paquete {module}; vuelve a ejecutar setup.ps1")
        self.module = module


def read_document(path: Path) -> list[str]:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise Unreadable(f"pesa más de {MAX_FILE_BYTES // 2**20} MB")
        data = path.read_bytes()
    except OSError as exc:
        raise Unreadable(f"no se pudo abrir: {exc.strerror or exc}") from exc
    return extract(path.name, data)


def extract(name: str, data: bytes) -> list[str]:
    ext = os.path.splitext(name)[1].lower()
    if ext == ".pdf" or data.startswith(b"%PDF-"):
        return _read_pdf(data)
    if data.startswith(b"PK\x03\x04"):
        if ext in _EXCEL:
            return _read_xlsx(data)
        if ext in _WORD:
            return _read_docx(data)
    if data.startswith(_OLE):
        if _ENCRYPTED_PACKAGE in data:
            raise Unreadable("está protegido con contraseña; quítasela y vuelve a guardarlo")
        if ext in _EXCEL:
            return _read_xls(data)
        if ext in _WORD:
            return _read_doc(data)
    if ext == ".xls":
        return _read_xls(data)
    if ext in (".txt", ".md"):
        return [_decode(data)]
    if ext == ".csv":
        return _read_csv(data)
    if ext in _WORD:
        raise Unreadable(f"no es un documento de Word que sepa leer; {_DOC_HINT}")
    if ext in _EXCEL:
        raise Unreadable(f"no es una hoja de Excel que sepa leer; {_XLS_HINT}")
    raise Unreadable("formato no admitido")


_QUIETED: set[str] = set()


def _import(module: str, what: str) -> Any:
    try:
        mod = importlib.import_module(module)
    except ImportError as exc:
        raise MissingPackage(module, what) from exc
    if module not in _QUIETED:
        _QUIETED.add(module)
        logging.getLogger(module).setLevel(logging.ERROR)
        warnings.filterwarnings("ignore", module=module)
    return mod


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    head = data[:4096]
    if b"\x00" in head:
        if head[1::2].count(0) > len(head) // 4:
            return data.decode("utf-16-le", errors="replace")
        raise Unreadable("no parece un archivo de texto")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _read_pdf(data: bytes) -> list[str]:
    pypdf = _import("pypdf", "archivos PDF")
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise Unreadable("está protegido con contraseña")
        pages = list(reader.pages)
    except Unreadable:
        raise
    except Exception as exc:
        raise Unreadable(f"no es un PDF válido ({type(exc).__name__})") from exc
    blocks = []
    for page in pages:
        try:
            text = page.extract_text() or ""
        except Exception:
            continue
        blocks.append(_HYPHEN_BREAK.sub(r"\1\2", text))
    if not any(block.strip() for block in blocks):
        raise Unreadable("no tiene texto que se pueda copiar (¿es un escaneo?)")
    return blocks


def _read_docx(data: bytes) -> list[str]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > MAX_XML_BYTES:
                raise Unreadable("es demasiado grande")
            root = ElementTree.fromstring(archive.read(info))
    except Unreadable:
        raise
    except Exception as exc:
        raise Unreadable("no es un documento de Word válido") from exc
    ns = root.tag[: root.tag.index("}") + 1] if root.tag.startswith("{") else ""
    body = root.find(f"{ns}body")
    blocks: list[str] = []
    _docx_blocks(root if body is None else body, ns, blocks)
    return blocks


def _docx_blocks(parent: ElementTree.Element, ns: str, out: list[str]) -> None:
    for child in parent:
        if child.tag == f"{ns}p":
            out.append(_docx_paragraph(child, ns))
        elif child.tag == f"{ns}tbl":
            rows = [[_docx_cell(cell, ns) for cell in _docx_children(row, ns, "tc")]
                    for row in _docx_children(child, ns, "tr")]
            out.extend(_table_lines(rows))
        else:
            _docx_blocks(child, ns, out)


def _docx_children(element: ElementTree.Element, ns: str, name: str) -> Iterable[ElementTree.Element]:
    for child in element:
        if child.tag == f"{ns}{name}":
            yield child
        elif child.tag in (f"{ns}sdt", f"{ns}sdtContent", f"{ns}customXml"):
            yield from _docx_children(child, ns, name)


def _docx_paragraph(paragraph: ElementTree.Element, ns: str) -> str:
    parts = []
    for run in paragraph.iter(f"{ns}r"):
        for el in run:
            if el.tag == f"{ns}t":
                parts.append(el.text or "")
            elif el.tag == f"{ns}tab":
                parts.append("\t")
            elif el.tag in (f"{ns}br", f"{ns}cr"):
                parts.append("\n")
            elif el.tag == f"{ns}noBreakHyphen":
                parts.append("-")
    return "".join(parts)


def _docx_cell(cell: ElementTree.Element, ns: str) -> str:
    return " ".join(" ".join(_docx_paragraph(p, ns).split()) for p in cell.iter(f"{ns}p")).strip()


def _read_doc(data: bytes) -> list[str]:
    olefile = _import("olefile", "documentos de Word 97-2003 (.doc)")
    try:
        with olefile.OleFileIO(io.BytesIO(data)) as ole:
            if not ole.exists("WordDocument"):
                raise Unreadable(f"no es un documento de Word; {_DOC_HINT}")
            word = ole.openstream("WordDocument").read()
            ident, nfib = struct.unpack_from("<HH", word, 0)
            flags = struct.unpack_from("<H", word, 0x0A)[0]
            if ident == 0xA5DC or (ident == 0xA5EC and nfib < 0x00C0):
                raise Unreadable(f"es de Word 95 o anterior; {_DOC_HINT}")
            if ident != 0xA5EC:
                raise Unreadable(f"no es un documento de Word; {_DOC_HINT}")
            if flags & 0x0100:
                raise Unreadable(f"está protegido con contraseña; {_DOC_HINT} sin contraseña")
            table_name = "1Table" if flags & 0x0200 else "0Table"
            if not ole.exists(table_name):
                raise Unreadable(f"está incompleto; {_DOC_HINT}")
            table = ole.openstream(table_name).read()
        text = _doc_text(word, table)
    except Unreadable:
        raise
    except Exception as exc:
        raise Unreadable(f"no pude leer este Word 97-2003 ({type(exc).__name__}); {_DOC_HINT}") from exc
    return [_doc_clean(text)]


def _doc_text(word: bytes, table: bytes) -> str:
    pos = 32
    csw = struct.unpack_from("<H", word, pos)[0]
    pos += 2 + 2 * csw
    cslw = struct.unpack_from("<H", word, pos)[0]
    rg_lw = pos + 2
    pos += 2 + 4 * cslw
    pairs = struct.unpack_from("<H", word, pos)[0]
    if cslw < 4 or pairs < 34:
        raise ValueError("FIB too short")
    ccp_text = struct.unpack_from("<I", word, rg_lw + 12)[0]
    fc_clx, lcb_clx = struct.unpack_from("<II", word, pos + 2 + 33 * 8)
    clx = table[fc_clx : fc_clx + lcb_clx]
    i = 0
    while i < len(clx) and clx[i] == 0x01:
        size = struct.unpack_from("<h", clx, i + 1)[0]
        if size < 0:
            raise ValueError("bad Prc")
        i += 3 + size
    if i >= len(clx) or clx[i] != 0x02:
        raise ValueError("no piece table")
    plc = clx[i + 5 : i + 5 + struct.unpack_from("<I", clx, i + 1)[0]]
    count = (len(plc) - 4) // 12
    if count <= 0:
        return ""
    cps = struct.unpack_from(f"<{count + 1}I", plc, 0)
    main_end = ccp_text or cps[-1]
    parts = []
    for j in range(count):
        start, end = cps[j], min(cps[j + 1], main_end)
        if start >= main_end:
            break
        if end <= start:
            continue
        fc = struct.unpack_from("<I", plc, 4 * (count + 1) + 8 * j + 2)[0]
        offset = fc & 0x3FFFFFFF
        if fc & 0x40000000:
            parts.append(word[offset // 2 : offset // 2 + end - start].decode("cp1252", errors="replace"))
        else:
            parts.append(word[offset : offset + 2 * (end - start)].decode("utf-16-le", errors="replace"))
    return "".join(parts)


_DOC_CHARS = str.maketrans({"\r": "\n", "\x0b": "\n", "\x0c": "\n", "\x0e": "\n", "\x1e": "-", "\xa0": " ",
                            "\x1f": None, "\x01": None, "\x02": None, "\x03": None, "\x04": None, "\x05": None,
                            "\x08": None})


def _doc_clean(text: str) -> str:
    out = []
    fields: list[bool] = []
    for ch in text:
        if ch == "\x13":
            fields.append(True)
        elif ch == "\x14":
            if fields:
                fields[-1] = False
        elif ch == "\x15":
            if fields:
                fields.pop()
        elif not any(fields):
            out.append(ch)
    text = "".join(out).replace("\x07\x07", "\n").replace("\x07", " | ").translate(_DOC_CHARS)
    return "\n".join(line.strip(" |") for line in text.split("\n"))


def _read_xlsx(data: bytes) -> list[str]:
    openpyxl = _import("openpyxl", "hojas de Excel (.xlsx)")
    try:
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise Unreadable(f"no es una hoja de Excel válida ({type(exc).__name__})") from exc
    try:
        lines = []
        for sheet in book.worksheets:
            if not hasattr(sheet, "iter_rows"):
                continue
            if hasattr(sheet, "reset_dimensions"):
                sheet.reset_dimensions()
            rows = []
            for row in sheet.iter_rows():
                rows.append([_cell(c.value, getattr(c, "number_format", None) or "") for c in row])
                if len(rows) >= MAX_ROWS:
                    break
            lines += _table_lines(rows, sheet.title)
        return lines
    except Exception as exc:
        raise Unreadable(f"no pude leer esta hoja de Excel ({type(exc).__name__})") from exc
    finally:
        book.close()


def _read_xls(data: bytes) -> list[str]:
    xlrd = _import("xlrd", "hojas de Excel 97-2003 (.xls)")
    try:
        book = xlrd.open_workbook(file_contents=data, logfile=io.StringIO(), on_demand=True)
    except Exception as exc:
        if "encrypt" in str(exc).lower():
            raise Unreadable(f"está protegido con contraseña; {_XLS_HINT} sin contraseña") from exc
        raise Unreadable(f"no es una hoja de Excel 97-2003 válida; {_XLS_HINT}") from exc
    try:
        lines = []
        for index in range(book.nsheets):
            sheet = book.sheet_by_index(index)
            rows = [[_xls_cell(cell, book.datemode, xlrd) for cell in sheet.row(r)]
                    for r in range(min(sheet.nrows, MAX_ROWS))]
            lines += _table_lines(rows, sheet.name)
            book.unload_sheet(index)
        return lines
    except Exception as exc:
        raise Unreadable(f"no pude leer esta hoja de Excel 97-2003 ({type(exc).__name__}); {_XLS_HINT}") from exc
    finally:
        book.release_resources()


def _xls_cell(cell: Any, datemode: int, xlrd: Any) -> str:
    kind, value = cell.ctype, cell.value
    if kind == xlrd.XL_CELL_TEXT:
        return _cell(value)
    if kind == xlrd.XL_CELL_NUMBER:
        return _cell(float(value))
    if kind == xlrd.XL_CELL_DATE:
        try:
            moment = xlrd.xldate_as_datetime(value, datemode)
        except Exception:
            return _cell(float(value))
        return moment.strftime("%H:%M") if value < 1 else _cell(moment)
    if kind == xlrd.XL_CELL_BOOLEAN:
        return _cell(bool(value))
    return ""


def _read_csv(data: bytes) -> list[str]:
    text = _decode(data)
    first = next((line for line in text.splitlines() if line.strip()), "")
    delimiter = max(";,\t|", key=first.count) if any(d in first for d in ";,\t|") else ","
    rows = []
    try:
        for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter):
            rows.append([" ".join(cell.split()) for cell in row])
            if len(rows) >= MAX_ROWS:
                break
    except csv.Error as exc:
        raise Unreadable(f"no es un CSV válido ({exc})") from exc
    return _table_lines(rows)


def _cell(value: Any, number_format: str = "") -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "sí" if value else "no"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d") if value.time() == clock(0) else value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, clock):
        return value.strftime("%H:%M")
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            return ""
        return f"{_number(value * 100)}%" if "%" in number_format else _number(value)
    return " ".join(str(value).split())


def _number(value: float) -> str:
    if float(value).is_integer() and abs(value) < 1e15:
        return str(int(value))
    return f"{value:.10g}"


def _numberish(cell: str) -> bool:
    return any(ch.isdigit() for ch in cell) and _NUMBER_CHARS.fullmatch(cell) is not None


def _table_lines(rows: list[list[str]], sheet: str | None = None) -> list[str]:
    trimmed = []
    for row in rows:
        cells = [" ".join(str(c).split()) if c else "" for c in row]
        while cells and not cells[-1]:
            cells.pop()
        if any(cells):
            trimmed.append(cells)
    if not trimmed:
        return []
    first = [c for c in trimmed[0] if c]
    header = trimmed[0] if (len(trimmed) > 1 and len(first) >= 2 and not any(map(_numberish, first))
                            and any(_numberish(c) for row in trimmed[1:6] for c in row)) else None
    prefix = f"{' '.join(sheet.split())}: " if sheet else ""
    lines = []
    for row in trimmed[1:] if header else trimmed:
        if header:
            cells = [f"{header[i]}: {v}" if i < len(header) and header[i] else v for i, v in enumerate(row) if v]
        else:
            cells = [v for v in row if v]
        lines.append(prefix + " | ".join(cells))
    return lines


def _clean(line: str) -> str:
    line = _CONTROL.sub("", unicodedata.normalize("NFC", line))
    return _SPACES.sub(" ", line).strip()


def _split_line(line: str, size: int) -> list[str]:
    out = []
    for sentence in _SENTENCE_END.split(line):
        if len(sentence) <= size:
            out.append(sentence)
            continue
        piece = ""
        for word in sentence.split(" "):
            while len(word) > size:
                if piece:
                    out.append(piece)
                    piece = ""
                out.append(word[:size])
                word = word[size:]
            if piece and len(piece) + 1 + len(word) > size:
                out.append(piece)
                piece = word
            else:
                piece = f"{piece} {word}" if piece else word
        if piece:
            out.append(piece)
    return [p for p in out if p]


def _joined(units: list[tuple[str, str]]) -> str:
    return "".join((sep if i else "") + text for i, (text, sep) in enumerate(units))


def chunk_text(blocks: Iterable[str], size: int = CHUNK_CHARS, overlap: int = OVERLAP_CHARS) -> list[str]:
    units: list[tuple[str, str]] = []
    for block in blocks:
        for raw in str(block).splitlines():
            line = _clean(raw)
            if not line:
                continue
            pieces = _split_line(line, size) if len(line) > min(SPLIT_LINE_CHARS, size) else [line]
            units += [(piece, " " if i else "\n") for i, piece in enumerate(pieces)]
    chunks: list[str] = []
    current: list[tuple[str, str]] = []
    length = 0
    for unit in units:
        if current and length + 1 + len(unit[0]) > size:
            chunks.append(_joined(current))
            limit = min(overlap, size - 1 - len(unit[0]))
            tail: list[tuple[str, str]] = []
            length = 0
            for text, sep in reversed(current):
                grown = length + len(text) + (1 if tail else 0)
                if grown > limit:
                    break
                tail.insert(0, (text, sep))
                length = grown
            current = tail
        length += (1 if current else 0) + len(unit[0])
        current.append(unit)
    if current:
        chunks.append(_joined(current))
    return chunks


def _label(rel: str) -> str:
    return str(PurePosixPath(rel).with_suffix(""))


def _snippet(rel: str, text: str) -> str:
    if len(text) > SNIPPET_CHARS:
        text = text[:SNIPPET_CHARS].rsplit(" ", 1)[0] + "…"
    return f"«{_label(rel)}»: {text}"


def _unit(vector: Any) -> np.ndarray:
    v = np.asarray(vector, dtype=np.float32).ravel()
    norm = float(np.linalg.norm(v))
    return v / norm if norm > 0 else v


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        tmp.unlink(missing_ok=True)


@dataclass
class _Doc:
    size: int
    mtime_ns: int
    chunks: list[str]
    vectors: np.ndarray

    @property
    def signature(self) -> tuple[int, int]:
        return self.size, self.mtime_ns


@dataclass
class _Pending:
    signature: tuple[int, int]
    chunks: list[str]
    vectors: list[np.ndarray] = field(default_factory=list)


class _Scan:
    __slots__ = ("files", "dirs", "at", "signature")

    def __init__(self, files: dict[str, tuple[int, int]], dirs: dict[str, int]):
        self.files = files
        self.dirs = dirs
        self.at = time.monotonic()
        self.signature = frozenset(files.items())


def _hidden(entry: os.DirEntry) -> bool:
    if entry.name.startswith((".", "~")):
        return True
    try:
        attributes = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    except OSError:
        return True
    return bool(attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM))


def _dirs_changed(dirs: dict[str, int]) -> bool:
    for path, mtime in dirs.items():
        try:
            if os.stat(path).st_mtime_ns != mtime:
                return True
        except OSError:
            return True
    return False


def _reason(exc: BaseException) -> str:
    return " ".join(str(exc).split())[:200] or type(exc).__name__


def _configured_folder(cfg: Config) -> Path:
    raw = cfg.get("knowledge.dir") or cfg.get("memory.kb_dir") or "kb"
    path = Path(str(raw))
    return path if path.is_absolute() else ROOT / path


configured_folder = _configured_folder


class KnowledgeBase:

    def __init__(self, cfg: Config, *, folder: Path | str | None = None,
                 embed: Callable[[list[str]], Awaitable[list[list[float]]]] | None = None):
        self.cfg = cfg
        self.folder = Path(folder) if folder is not None else _configured_folder(cfg)
        self.cache_path = self.folder / ".cache" / "knowledge.json"
        self.last_search: dict[str, Any] = {}
        self._embed_fn = embed
        self._own_llm: Any = None
        self._scan_lock = threading.Lock()
        self._scan: _Scan | None = None
        self._docs: dict[str, _Doc] = {}
        self._pending: dict[str, _Pending] = {}
        self._skipped: dict[str, tuple[int, int]] = {}
        self._model: str | None = None
        self._cache_loaded = False
        self._unsaved = False
        self._stack: tuple[np.ndarray, list[str]] | None = None
        self._indexed: frozenset | None = None
        self._empty: frozenset | None = None
        self._task: asyncio.Task | None = None
        self._task_started = 0.0
        self._retry_at = 0.0
        self._waiting = 0
        self._quiet_until = 0.0
        self._queries: dict[tuple[str, str], np.ndarray] = {}
        self._embed_error: str | None = None
        self._missing_logged: set[str] = set()
        self._too_many_logged = False
        self._save_failed = False


    def has_documents(self) -> bool:
        scan = self._current_scan()
        return bool(scan.files) and scan.signature != self._empty

    async def search(self, query: str, k: int | None = None) -> list[str]:
        started = time.monotonic()
        text = " ".join(str(query or "").split())
        top_k = self._setting("knowledge.top_k", DEFAULT_TOP_K, int)
        try:
            limit = top_k if k is None else int(k)
        except (TypeError, ValueError):
            limit = top_k
        if not text or limit <= 0 or not self.has_documents():
            return []
        pause = self._setting("knowledge.index_pause_s", DEFAULT_PAUSE_S, float)
        self._quiet_until = started + pause
        hits: list[str] = []
        best: float | None = None
        try:
            await self._ensure_index()
            vector = await self._query_vector(text)
            if vector is not None:
                hits, best = self._rank(vector, limit)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("falló la búsqueda en los documentos de kb/")
        finally:
            self._quiet_until = time.monotonic() + pause
        self.last_search = {"ms": round((time.monotonic() - started) * 1000), "hits": len(hits),
                            "best": None if best is None else round(best, 3)}
        return hits

    async def refresh(self) -> dict:
        task = self._task if self._task is not None and not self._task.done() else self._start_refresh()
        await asyncio.shield(task)
        return self.status()

    def status(self) -> dict:
        scan = self._current_scan()
        docs = list(self._docs.values())
        return {
            "folder": str(self.folder),
            "documents": len(scan.files),
            "indexed": sum(1 for doc in docs if doc.chunks),
            "chunks": sum(len(doc.chunks) for doc in docs),
            "indexing": self._task is not None and not self._task.done(),
            "skipped": sorted(self._skipped),
            "error": self._embed_error,
        }

    async def aclose(self) -> None:
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            await asyncio.wait({task})
        if self._own_llm is not None:
            await self._own_llm.aclose()
            self._own_llm = None


    def _setting(self, key: str, default: Any, cast: Callable[[Any], Any]) -> Any:
        try:
            return cast(self.cfg.get(key, default))
        except (TypeError, ValueError):
            return default

    def _embed_model(self) -> str:
        return str(self.cfg.get("llm.embed_model") or "embeddinggemma")

    def _current_scan(self) -> _Scan:
        with self._scan_lock:
            scan = self._scan
            if scan is None or time.monotonic() - scan.at > SCAN_TTL_S or _dirs_changed(scan.dirs):
                scan = self._scan = self._walk()
            return scan

    def _rescan(self) -> _Scan:
        with self._scan_lock:
            self._scan = self._walk()
            return self._scan

    def _walk(self) -> _Scan:
        files: dict[str, tuple[int, int]] = {}
        dirs: dict[str, int] = {}
        todo = [(self.folder, "")]
        while todo:
            folder, prefix = todo.pop()
            try:
                dirs[str(folder)] = os.stat(folder).st_mtime_ns
                entries = list(os.scandir(folder))
            except OSError:
                continue
            for entry in entries:
                if _hidden(entry):
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False):
                        junction = getattr(entry, "is_junction", None)
                        top_skip = not prefix and entry.name.lower() in _NOT_DOCUMENTS
                        if (junction is None or not junction()) and not top_skip:
                            todo.append((Path(entry.path), f"{prefix}{entry.name}/"))
                        continue
                    if not entry.is_file():
                        continue
                    if os.path.splitext(entry.name)[1].lower() not in SUPPORTED:
                        continue
                    if not prefix and entry.name.lower() == "readme.md":
                        continue
                    st = entry.stat()
                except OSError:
                    continue
                files[prefix + entry.name] = (st.st_size, st.st_mtime_ns)
                if len(files) >= MAX_FILES:
                    if not self._too_many_logged:
                        self._too_many_logged = True
                        log.warning("kb/ tiene más de %d documentos: solo uso los primeros", MAX_FILES)
                    return _Scan(files, dirs)
        return _Scan(files, dirs)


    def _start_refresh(self) -> asyncio.Task:
        self._task = asyncio.get_running_loop().create_task(self._run_refresh())
        self._task_started = time.monotonic()
        return self._task

    async def _ensure_index(self) -> None:
        scan = await asyncio.to_thread(self._rescan)
        self._drop_stale(scan)
        running = self._task is not None and not self._task.done()
        if not running:
            if scan.signature == self._indexed and self._model == self._embed_model():
                return
            if time.monotonic() < self._retry_at:
                return
            self._start_refresh()
        task = self._task
        remaining = self._task_started + self._setting("knowledge.wait_s", DEFAULT_WAIT_S, float) - time.monotonic()
        if task is None or remaining <= 0:
            return
        self._waiting += 1
        try:
            await asyncio.wait({task}, timeout=remaining)
        finally:
            self._waiting -= 1

    async def _run_refresh(self) -> None:
        try:
            scan = await asyncio.to_thread(self._rescan)
            for _ in range(MAX_PASSES):
                if not await self._index(scan):
                    return
                fresh = await asyncio.to_thread(self._rescan)
                if fresh.signature == scan.signature:
                    return
                scan = fresh
        except asyncio.CancelledError:
            raise
        except Exception:
            self._retry_at = time.monotonic() + RETRY_S
            log.exception("no pude actualizar el índice de los documentos de kb/")

    def _drop_stale(self, scan: _Scan) -> None:
        stale = [rel for rel, doc in self._docs.items() if scan.files.get(rel) != doc.signature]
        for rel in stale:
            del self._docs[rel]
        if stale:
            self._stack = None
            self._unsaved = True

    async def _index(self, scan: _Scan) -> bool:
        model = self._embed_model()
        if not self._cache_loaded:
            cached = await asyncio.to_thread(self._load_cache, model)
            self._cache_loaded = True
            self._docs.update(cached)
            self._model = model
            self._stack = None
        if self._model != model:
            self._docs.clear()
            self._pending.clear()
            self._queries.clear()
            self._model = model
            self._stack = None
            self._unsaved = True
        self._drop_stale(scan)
        for gone in [rel for rel in [*self._pending, *self._skipped] if rel not in scan.files]:
            self._pending.pop(gone, None)
            self._skipped.pop(gone, None)
        complete = True
        saved_at = time.monotonic()
        todo = sorted((rel for rel, signature in scan.files.items()
                       if rel not in self._docs and self._skipped.get(rel) != signature),
                      key=lambda rel: scan.files[rel][0])
        for rel in todo:
            entry = self._pending.get(rel)
            if entry is None or entry.signature != scan.files[rel]:
                await self._yield_to_conversation()
                signature, chunks = await asyncio.to_thread(self._parse, rel)
                if signature is None:
                    complete = False
                    continue
                if chunks is None:
                    self._skipped[rel] = signature
                    continue
                entry = self._pending[rel] = _Pending(signature, chunks)
            vectors = await self._embed_pending(rel, entry)
            if vectors is None or self._embed_model() != model:
                complete = False
                break
            del self._pending[rel]
            self._docs[rel] = _Doc(entry.signature[0], entry.signature[1], entry.chunks, vectors)
            self._stack = None
            self._unsaved = True
            if entry.chunks:
                log.info("«%s» de kb/ ya está disponible para los personajes (%d fragmentos)", rel, len(entry.chunks))
            if time.monotonic() - saved_at > SAVE_EVERY_S:
                await self._save(model)
                saved_at = time.monotonic()
        if self._unsaved or not self._docs:
            await self._save(model)
        self._indexed = scan.signature if complete else None
        self._empty = scan.signature if complete and not any(doc.chunks for doc in self._docs.values()) else None
        return complete

    def _parse(self, rel: str) -> tuple[tuple[int, int] | None, list[str] | None]:
        path = self.folder / rel
        try:
            st = path.stat()
        except OSError:
            return None, None
        signature = (st.st_size, st.st_mtime_ns)
        try:
            blocks = read_document(path)
        except Exception as exc:
            if time.time() - st.st_mtime < FRESH_S:
                return None, None
            if isinstance(exc, MissingPackage):
                if exc.module not in self._missing_logged:
                    self._missing_logged.add(exc.module)
                    log.warning("kb/: %s; mientras tanto salto «%s» y los de su tipo", exc, rel)
            else:
                reason = exc if isinstance(exc, Unreadable) else f"error inesperado ({type(exc).__name__})"
                log.warning("no pude leer «%s» de kb/: %s. Lo salto hasta que cambie", rel, reason)
                log.debug("error al leer «%s»", rel, exc_info=exc)
            return signature, None
        total, kept = 0, []
        for block in blocks:
            if total + len(block) > MAX_DOC_CHARS:
                kept.append(block[: MAX_DOC_CHARS - total])
                log.info("«%s» de kb/ es muy largo: solo uso sus primeros %d caracteres", rel, MAX_DOC_CHARS)
                break
            kept.append(block)
            total += len(block)
        chunks = chunk_text(kept)
        if not chunks:
            log.info("«%s» de kb/ no tiene texto que pueda leer", rel)
        return signature, chunks

    async def _yield_to_conversation(self) -> None:
        while not self._waiting:
            delay = self._quiet_until - time.monotonic()
            if delay <= 0:
                return
            await asyncio.sleep(min(delay, 0.25))

    async def _embed_pending(self, rel: str, entry: _Pending) -> np.ndarray | None:
        texts = [_snippet(rel, chunk) for chunk in entry.chunks]
        while len(entry.vectors) < len(texts):
            await self._yield_to_conversation()
            start = len(entry.vectors)
            vectors = await self._embed(texts[start : start + EMBED_BATCH])
            if vectors is None:
                return None
            if entry.vectors and vectors[0].shape != entry.vectors[0].shape:
                entry.vectors.clear()
                return None
            entry.vectors.extend(vectors)
        if not entry.vectors:
            return np.zeros((0, 0), dtype=np.float32)
        return np.vstack(entry.vectors).astype(np.float32, copy=False)

    async def _embed(self, texts: list[str]) -> list[np.ndarray] | None:
        try:
            embed = self._embed_fn or self._default_embed()
            result = embed(texts)
            if inspect.isawaitable(result):
                result = await result
            vectors = [_unit(v) for v in result]
            if len(vectors) != len(texts) or len({v.shape for v in vectors}) != 1 or not vectors[0].size:
                raise ValueError("el modelo devolvió embeddings inesperados")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if self._embed_error is None:
                log.warning("no pude usar Ollama para los documentos de kb/ (%s); los personajes responden sin ellos "
                            "hasta que vuelva", _reason(exc))
            self._embed_error = _reason(exc)
            self._retry_at = time.monotonic() + RETRY_S
            return None
        if self._embed_error is not None:
            self._embed_error = None
            log.info("Ollama responde otra vez: los personajes vuelven a usar los documentos de kb/")
        return vectors

    def _default_embed(self) -> Callable[[list[str]], Awaitable[list[list[float]]]]:
        if self._own_llm is None:
            from .llm import OllamaClient
            self._own_llm = OllamaClient(self.cfg)
        return self._own_llm.embed


    async def _query_vector(self, text: str) -> np.ndarray | None:
        key = (self._embed_model(), text)
        vector = self._queries.get(key)
        if vector is None:
            vectors = await self._embed([text])
            if vectors is None:
                return None
            vector = self._queries[key] = vectors[0]
            while len(self._queries) > QUERY_CACHE:
                self._queries.pop(next(iter(self._queries)))
        return vector

    def _stacked(self) -> tuple[np.ndarray, list[str]] | None:
        if self._stack is None:
            matrices, snippets = [], []
            for rel in sorted(self._docs):
                doc = self._docs[rel]
                if doc.chunks and doc.vectors.size:
                    matrices.append(doc.vectors)
                    snippets += [_snippet(rel, chunk) for chunk in doc.chunks]
            if not matrices or len({m.shape[1] for m in matrices}) != 1:
                return None
            self._stack = (np.vstack(matrices), snippets)
        return self._stack

    def _rank(self, vector: np.ndarray, limit: int) -> tuple[list[str], float | None]:
        stack = self._stacked()
        if stack is None:
            return [], None
        matrix, snippets = stack
        if matrix.shape[1] != vector.shape[0]:
            self._indexed = None
            return [], None
        scores = matrix @ vector
        order = np.argsort(-scores, kind="stable")
        best = float(scores[order[0]])
        floor = max(self._setting("knowledge.min_score", DEFAULT_MIN_SCORE, float),
                    best - self._setting("knowledge.window", DEFAULT_WINDOW, float))
        hits: list[str] = []
        for i in order:
            if len(hits) >= limit or float(scores[i]) < floor:
                break
            if snippets[i] not in hits:
                hits.append(snippets[i])
        return hits, best


    async def _save(self, model: str) -> None:
        self._unsaved = False
        try:
            await asyncio.to_thread(self._write_cache, dict(self._docs), model)
        except OSError as exc:
            self._unsaved = True
            if not self._save_failed:
                log.warning("no pude guardar la caché de kb/ (%s): tras reiniciar se vuelven a leer los documentos",
                            _reason(exc))
            self._save_failed = True
        else:
            self._save_failed = False

    def _write_cache(self, docs: dict[str, _Doc], model: str) -> None:
        if not docs:
            self.cache_path.unlink(missing_ok=True)
            return
        files = {
            rel: {
                "size": doc.size,
                "mtime_ns": doc.mtime_ns,
                "dims": int(doc.vectors.shape[1]) if doc.vectors.size else 0,
                "chunks": doc.chunks,
                "vectors": base64.b64encode(np.ascontiguousarray(doc.vectors, dtype="<f4").tobytes()).decode("ascii"),
            }
            for rel, doc in sorted(docs.items())
        }
        payload = {"version": CACHE_VERSION, "model": model, "chunking": [CHUNK_CHARS, OVERLAP_CHARS], "files": files}
        _write_atomic(self.cache_path, json.dumps(payload, ensure_ascii=False))

    def _load_cache(self, model: str) -> dict[str, _Doc]:
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            log.warning("ignoro la caché dañada de kb/ (%s); se rehace sola", type(exc).__name__)
            return {}
        if (not isinstance(data, dict) or data.get("version") != CACHE_VERSION or data.get("model") != model
                or data.get("chunking") != [CHUNK_CHARS, OVERLAP_CHARS] or not isinstance(data.get("files"), dict)):
            return {}
        docs: dict[str, _Doc] = {}
        for rel, entry in data["files"].items():
            try:
                chunks = [str(chunk) for chunk in entry["chunks"]]
                if chunks:
                    raw = base64.b64decode(entry["vectors"], validate=True)
                    vectors = np.frombuffer(raw, dtype="<f4").reshape(len(chunks), int(entry["dims"]))
                else:
                    vectors = np.zeros((0, 0), dtype=np.float32)
                docs[str(rel)] = _Doc(int(entry["size"]), int(entry["mtime_ns"]), chunks, vectors)
            except (KeyError, TypeError, ValueError):
                continue
        return docs
