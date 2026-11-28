from __future__ import annotations

from typing import Any

from ..config import Config
from ..interfaces import MemoryStore
from .store import GUEST_ID, KnowledgeBase

__all__ = ["build_memory", "GUEST_ID", "KnowledgeBase"]


def build_memory(cfg: Config, llm: Any) -> MemoryStore:
    return KnowledgeBase(cfg, llm)
