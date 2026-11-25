"""Optional local episodic memory with explicit dev-only write controls."""
from __future__ import annotations
from hashlib import sha256
import json
from pathlib import Path
from .registry import _atomic_json

class MemoryError(ValueError):
    pass

class EpisodicMemory:
    def __init__(self, path: str | Path, *, capacity: int = 100):
        self.path = Path(path)
        if not 1 <= capacity <= 1000:
            raise MemoryError("Memory capacity out of range")
        self.capacity = capacity

    def _load(self) -> list[dict]:
        if not self.path.exists():
            return []
        data = json.loads(self.path.read_text())
        if not isinstance(data, list):
            raise MemoryError("Corrupt memory")
        return data

    @staticmethod
    def _key(task: str) -> str:
        return sha256(task.encode()).hexdigest()

    def lookup(self, task: str, *, split: str) -> str | None:
        if split != "dev":
            return None
        matches = [row["answer"] for row in self._load() if row["task_hash"] == self._key(task)]
        return matches[-1] if matches else None

    def remember(self, task: str, answer: str, *, split: str, verified: bool) -> None:
        if split != "dev" or not verified:
            raise MemoryError("Only independently verified dev results may enter memory")
        if len(answer) > 4000:
            raise MemoryError("Answer is too long for memory")
        rows = [row for row in self._load() if row["task_hash"] != self._key(task)]
        rows.append({"task_hash": self._key(task), "answer": answer})
        _atomic_json(self.path, rows[-self.capacity:])

    def clear(self) -> None:
        _atomic_json(self.path, [])
