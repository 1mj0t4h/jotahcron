from __future__ import annotations

import hashlib
import shutil
import threading
from pathlib import Path
from typing import Iterable

import numpy as np

from .files import write_atomic


def unit(vector: Iterable[float]) -> np.ndarray:
    v = np.asarray(vector, dtype=np.float32)
    norm = float(np.linalg.norm(v))
    return v / norm if norm > 0 else v


class VectorCache:
    def __init__(self, folder: Path):
        self.folder = folder
        self._vectors: dict[str, np.ndarray] | None = None
        self._lock = threading.Lock()

    @staticmethod
    def key(model: str, text: str) -> str:
        return hashlib.sha256(f"{model}\n{text}".encode("utf-8")).hexdigest()[:40]

    def _loaded(self) -> dict[str, np.ndarray]:
        if self._vectors is None:
            vectors: dict[str, np.ndarray] = {}
            for path in self.folder.glob("*.f32") if self.folder.is_dir() else []:
                try:
                    vec = np.frombuffer(path.read_bytes(), dtype=np.float32)
                except OSError:
                    continue
                if vec.size:
                    vectors[path.stem] = vec
            self._vectors = vectors
        return self._vectors

    def get(self, key: str) -> np.ndarray | None:
        with self._lock:
            return self._loaded().get(key)

    def put(self, key: str, vector: np.ndarray) -> None:
        vec = np.ascontiguousarray(vector, dtype=np.float32)
        with self._lock:
            write_atomic(self.folder / f"{key}.f32", vec.tobytes(), durable=False)
            self._loaded()[key] = vec

    def retain(self, keys: set[str]) -> int:
        with self._lock:
            vectors = self._loaded()
            for k in [k for k in vectors if k not in keys]:
                del vectors[k]
            removed = 0
            for path in list(self.folder.iterdir()) if self.folder.is_dir() else []:
                if path.suffix == ".tmp" or (path.suffix == ".f32" and path.stem not in keys):
                    path.unlink(missing_ok=True)
                    removed += 1
            return removed

    def clear(self) -> None:
        with self._lock:
            shutil.rmtree(self.folder, ignore_errors=True)
            self._vectors = {}
