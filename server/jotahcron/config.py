from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATH = ROOT / "config.default.json"


def _user_path() -> Path:
    return Path(os.environ.get("JOTAHCRON_CONFIG") or (ROOT / "config.json"))


def deep_merge(base: dict, patch: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


class Config:
    def __init__(self, defaults: dict, overrides: dict | None = None, user_path: Path | None = None):
        self._defaults = defaults
        self._overrides = overrides or {}
        self._user_path = user_path
        self._lock = threading.Lock()
        self._data = deep_merge(defaults, self._overrides)

    @property
    def data(self) -> dict:
        return self._data

    def section(self, name: str) -> dict:
        return self._data.get(name, {})

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self._data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def path(self, dotted: str) -> Path:
        p = Path(str(self.get(dotted)))
        return p if p.is_absolute() else ROOT / p

    def patch(self, patch: dict) -> dict:
        with self._lock:
            self._overrides = deep_merge(self._overrides, patch)
            self._data = deep_merge(self._defaults, self._overrides)
            if self._user_path is not None:
                tmp = self._user_path.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(self._overrides, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(tmp, self._user_path)
            return self._data


def upgrade_personas(defaults: dict, overrides: dict) -> dict:
    section = overrides.get("personas")
    saved = section.get("list") if isinstance(section, dict) else None
    shipped = (defaults.get("personas") or {}).get("list")
    if not isinstance(saved, list) or not isinstance(shipped, list):
        return overrides
    by_id = {p.get("id"): p for p in shipped if isinstance(p, dict)}
    merged: list = []
    for entry in saved:
        base = by_id.get(entry.get("id")) if isinstance(entry, dict) else None
        if base is None:
            merged.append(copy.deepcopy(entry))
            continue
        out = copy.deepcopy(base)
        for key, value in entry.items():
            out[key] = copy.deepcopy(value)
        merged.append(out)
    have = {e.get("id") for e in merged if isinstance(e, dict)}
    for index, persona in enumerate(shipped):
        if isinstance(persona, dict) and persona.get("id") not in have:
            merged.insert(min(index, len(merged)), copy.deepcopy(persona))
    upgraded = copy.deepcopy(overrides)
    upgraded["personas"]["list"] = merged
    return upgraded


def load_config(user_path: Path | None = None, *, persist: bool = True) -> Config:
    defaults = json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))
    path = user_path or _user_path()
    overrides: dict = {}
    if path.exists():
        try:
            overrides = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"config.json no es JSON válido ({path}): {exc}") from exc
    return Config(defaults, upgrade_personas(defaults, overrides), path if persist else None)
