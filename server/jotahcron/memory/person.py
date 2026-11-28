from __future__ import annotations

import json
import shutil
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from ..interfaces import Memory, Turn
from . import memfile
from .files import append_line, read_json, read_jsonl, read_text, stamp, write_atomic, write_json


def _turn(row: dict) -> Turn | None:
    values = [row.get(k) for k in ("id", "ts", "role", "text")]
    if not all(isinstance(v, str) for v in values) or row["role"] not in ("user", "assistant"):
        return None
    persona = row.get("persona")
    return Turn(*values, persona=persona if isinstance(persona, str) and persona else None)


def _row(turn: Turn) -> dict:
    row = turn.to_dict()
    if row.get("persona") is None:
        row.pop("persona", None)
    return row


def _jsonl(turns: list[Turn]) -> str:
    return "".join(json.dumps(_row(t), ensure_ascii=False) + "\n" for t in turns)


class PersonFiles:
    def __init__(self, root: Path):
        self.root = root
        self.profile_path = root / "profile.json"
        self.memories_path = root / "memories.md"
        self.state_path = root / "state.json"
        self.turns_dir = root / "turns"
        self.personas_dir = root / "personas"
        self.forget_log = root / "forget.log"
        self._memories: list[Memory] = []
        self._memories_stamp: tuple[int, int] | None = None
        self._turn_files: dict[str, tuple[tuple[int, int] | None, list[Turn]]] = {}
        self.reloads = 0


    def profile(self) -> dict | None:
        data = read_json(self.profile_path)
        return data if isinstance(data, dict) and data.get("id") else None

    def save_profile(self, data: dict) -> None:
        write_json(self.profile_path, data)

    def state(self) -> dict:
        data = read_json(self.state_path, {})
        return data if isinstance(data, dict) else {}

    def save_state(self, data: dict) -> None:
        write_json(self.state_path, data)


    def memories(self) -> list[Memory]:
        current = stamp(self.memories_path)
        if current != self._memories_stamp:
            self.reloads += 1
            if current is None:
                self._memories = []
            else:
                text = read_text(self.memories_path)
                mtime = datetime.fromtimestamp(current[0] / 1e9).isoformat(timespec="seconds")
                parsed, dirty = memfile.parse(text, mtime)
                if dirty:
                    self.save_memories(parsed)
                    return list(self._memories)
                self._memories = parsed
            self._memories_stamp = current
        return list(self._memories)

    def save_memories(self, memories: list[Memory]) -> None:
        name = (self.profile() or {}).get("name") or self.root.name
        write_atomic(self.memories_path, memfile.render(memories, f"Recuerdos de {name}"))
        self._memories = list(memories)
        self._memories_stamp = stamp(self.memories_path)


    def _day_files(self) -> list[Path]:
        return sorted(self.turns_dir.glob("*.jsonl")) if self.turns_dir.is_dir() else []

    def turns(self) -> list[Turn]:
        live: dict[str, tuple[tuple[int, int] | None, list[Turn]]] = {}
        out: list[Turn] = []
        for path in self._day_files():
            current = stamp(path)
            cached = self._turn_files.get(path.name)
            if cached is None or cached[0] != current:
                cached = (current, [t for t in map(_turn, read_jsonl(path)) if t])
            live[path.name] = cached
            out.extend(cached[1])
        self._turn_files = live
        out.sort(key=lambda t: t.id)
        return out

    def append_turn(self, turn: Turn) -> None:
        path = self.turns_dir / f"{turn.ts[:10]}.jsonl"
        before = stamp(path)
        append_line(path, json.dumps(_row(turn), ensure_ascii=False))
        cached = self._turn_files.get(path.name)
        if cached is not None and cached[0] == before:
            self._turn_files[path.name] = (stamp(path), cached[1] + [turn])

    def remove_turns(self, ids: set[str]) -> list[str]:
        removed: list[str] = []
        for path in self._day_files():
            turns = [t for t in map(_turn, read_jsonl(path)) if t]
            keep = [t for t in turns if t.id not in ids]
            if len(keep) == len(turns):
                continue
            removed += [t.id for t in turns if t.id in ids]
            if keep:
                write_atomic(path, _jsonl(keep))
            else:
                path.unlink()
        return removed

    def add_turns(self, turns: list[Turn]) -> None:
        by_day: dict[str, list[Turn]] = defaultdict(list)
        for t in turns:
            by_day[t.ts[:10]].append(t)
        for day, new in by_day.items():
            path = self.turns_dir / f"{day}.jsonl"
            merged = {t.id: t for t in [*filter(None, map(_turn, read_jsonl(path))), *new]}
            write_atomic(path, _jsonl(sorted(merged.values(), key=lambda t: t.id)))

    def clear_turns(self) -> None:
        shutil.rmtree(self.turns_dir, ignore_errors=True)
        self._turn_files = {}


    def relation(self, persona_id: str) -> dict | None:
        try:
            data = read_json(self.personas_dir / f"{persona_id}.json")
        except OSError:
            return None
        return data if isinstance(data, dict) else None

    def save_relation(self, persona_id: str, data: dict) -> None:
        write_json(self.personas_dir / f"{persona_id}.json", data)

    def relation_ids(self) -> list[str]:
        return sorted(p.stem for p in self.personas_dir.glob("*.json")) if self.personas_dir.is_dir() else []

    def remove_relation(self, persona_id: str) -> None:
        path = self.personas_dir / f"{persona_id}.json"
        if path.is_file():
            path.unlink()

    def clear_relations(self) -> None:
        shutil.rmtree(self.personas_dir, ignore_errors=True)


    def audit(self, line: str) -> None:
        append_line(self.forget_log, line)

    def remove_all(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)
        self._memories, self._memories_stamp, self._turn_files = [], None, {}
