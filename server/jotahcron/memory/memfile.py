from __future__ import annotations

import re
import secrets

from ..interfaces import Memory
from .textutil import clean_sentence, fold

CATEGORIES = ("identidad", "gustos", "familia", "trabajo", "salud", "planes", "ideas", "rutina", "otros")

_HELP = ("<!-- Un recuerdo por línea, agrupados por categoría (## Identidad, ## Gustos, ## Familia, ## Trabajo, "
         "## Salud, ## Planes, ## Ideas, ## Rutina, ## Otros). Puedes editar, mover o borrar líneas a mano. El "
         "comentario del final de cada línea lo usa jotahcron: si lo borras, se crea uno nuevo. -->")
_HEADING = re.compile(r"^#{2,6}\s*(.*?)\s*#*$")
_BULLET = re.compile(r"^(?:[-*+•]|\d+[.)])\s*")
_META = re.compile(r"<!--(.*?)-->\s*$")


def new_memory_id() -> str:
    return "m" + secrets.token_hex(4)


def normalise_category(value: str) -> str:
    folded = fold(value or "").strip()
    return folded if folded in CATEGORIES else "otros"


def memory_text(text: str) -> str:
    return clean_sentence(text.replace("<!--", " ").replace("-->", " "))


def _parse_meta(body: str) -> dict[str, str]:
    meta = {}
    for token in body.split():
        key, sep, value = token.partition("=")
        if sep and value:
            meta[key] = value
    return meta


def parse(text: str, fallback_time: str) -> tuple[list[Memory], bool]:
    memories: list[Memory] = []
    seen: set[str] = set()
    dirty = False
    category = "otros"
    in_comment = False
    for raw in text.splitlines():
        line = raw.strip()
        if in_comment:
            in_comment = "-->" not in line
            continue
        if not line:
            continue
        if line.startswith("<!--"):
            in_comment = "-->" not in line
            continue
        if line.startswith("#"):
            heading = _HEADING.match(line)
            if heading:
                category = normalise_category(heading.group(1))
            continue
        body = _BULLET.sub("", line, count=1)
        meta: dict[str, str] = {}
        found = _META.search(body)
        if found:
            meta, body = _parse_meta(found.group(1)), body[: found.start()]
        sentence = memory_text(body)
        if not sentence:
            continue
        memory_id = meta.get("id", "")
        if not memory_id or memory_id in seen or "created" not in meta:
            dirty = True
            if not memory_id or memory_id in seen:
                memory_id = new_memory_id()
        seen.add(memory_id)
        created = meta.get("created") or fallback_time
        memories.append(Memory(
            id=memory_id,
            text=sentence,
            category=category,
            created_at=created,
            updated_at=meta.get("updated") or created,
            source_turns=[t for t in meta.get("turns", "").split(",") if t],
        ))
    return memories, dirty


def render(memories: list[Memory], title: str) -> str:
    lines = [f"# {title}", "", _HELP, ""]
    for category in CATEGORIES:
        group = [m for m in memories if m.category == category]
        if not group:
            continue
        lines += [f"## {category.capitalize()}", ""]
        for m in group:
            meta = f"id={m.id} created={m.created_at} updated={m.updated_at}"
            if m.source_turns:
                meta += " turns=" + ",".join(m.source_turns)
            lines.append(f"- {m.text} <!-- {meta} -->")
        lines.append("")
    return "\n".join(lines)
