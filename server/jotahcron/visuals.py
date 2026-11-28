from __future__ import annotations

import os
from pathlib import Path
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
