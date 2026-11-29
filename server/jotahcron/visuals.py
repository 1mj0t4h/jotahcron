from __future__ import annotations

import itertools
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from .config import Config
from .knowledge import IMAGES_DIR, configured_folder

IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
               ".svg": "image/svg+xml"}
MAX_IMAGES = 500
MAX_BYTES = 8 * 1024 * 1024
SVG_POLICY = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"


def images_folder(cfg: Config) -> Path:
    return configured_folder(cfg) / IMAGES_DIR


def list_images(folder: Path) -> list[dict]:
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
    except OSError:
        return []
    out = []
    for entry in entries:
        suffix = os.path.splitext(entry.name)[1].lower()
        if entry.name.startswith((".", "~")) or suffix not in IMAGE_TYPES:
            continue
        try:
            if not entry.is_file(follow_symlinks=False) or entry.stat().st_size > MAX_BYTES:
                continue
        except OSError:
            continue
        stem = entry.name[: -len(suffix)]
        out.append({"name": " ".join(stem.replace("_", " ").replace("-", " ").split()), "file": entry.name,
                    "url": "/visuals/" + quote(entry.name, safe="")})
        if len(out) >= MAX_IMAGES:
            break
    return out


def find_image(folder: Path, file: str) -> Path | None:
    for image in list_images(folder):
        if image["file"] == file:
            return folder / image["file"]
    return None


_REQUEST_VERBS = frozenset("""
  muestrame mostrame muestra mostra muestranos mostranos muestres mostres ensename ensenanos ensena ensenes
  mostrarme ensenarme dibujame dibuja dibujanos dibujes dibujas dibujar dibujarme dibujo dibujito haceme hazme
""".split())
_SEE_LEADS = frozenset("quiero quisiera queremos puedo podemos dejame deja podria podrias puedes podes gustaria".split())
_COLOUR = frozenset(("color", "colores", "tono"))
_REQUEST_REACH = 6
_MAX_WORDS = 4


def _fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


def _singulars(word: str) -> list[str]:
    out = [word]
    if len(word) > 3 and word.endswith("ces"):
        out.append(word[:-3] + "z")
    if len(word) > 3 and word.endswith("es"):
        out.append(word[:-2])
    if len(word) > 2 and word.endswith("s"):
        out.append(word[:-1])
    return out


class DrawingRequests:

    def __init__(self, index_path: Path, images: Callable[[], Path]) -> None:
        self._index_path = index_path
        self._images = images
        self._words: frozenset[str] | None = None

    def _keys(self) -> set[str]:
        if self._words is None:
            try:
                data = json.loads(self._index_path.read_text(encoding="utf-8"))
                self._words = frozenset(k for k, v in (data.get("words") or {}).items() if v)
            except (OSError, ValueError):
                self._words = frozenset()
        own = {" ".join(re.findall(r"\w+", _fold(i["name"]))) for i in list_images(self._images())}
        return set(self._words) | own

    def find(self, text: str) -> str | None:
        words = [_fold(w) for w in re.findall(r"[^\W_]+", text or "")]
        start = -1
        for i, w in enumerate(words):
            if w in _REQUEST_VERBS:
                start = i + 1
            elif w in ("ver", "verla", "verlo") and i and words[i - 1] in _SEE_LEADS:
                start = i + 1
            if start >= 0:
                break
        if start < 0:
            return None
        keys = self._keys()
        for i in range(start, min(len(words), start + _REQUEST_REACH)):
            if words[i] in _COLOUR or words[i - 1] in _COLOUR or (i > 1 and words[i - 2] in _COLOUR):
                continue
            for n in range(min(_MAX_WORDS, len(words) - i), 0, -1):
                for combo in itertools.product(*(_singulars(w) for w in words[i:i + n])):
                    if " ".join(combo) in keys:
                        return " ".join(combo)
        return None
