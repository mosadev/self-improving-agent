"""Filesystem agent registry, immutable revisions, and approval-only promotion."""
from __future__ import annotations
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any
from .specs import AgentSpec

_ID = re.compile(r"^[a-z][a-z0-9-]{2,63}$")
_REV = re.compile(r"^[a-f0-9]{12}$")

class StoreError(ValueError):
    pass

def _atomic_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(obj, indent=2, sort_keys=True) + "\n"
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
        tmp.write(raw)
        name = tmp.name
    os.chmod(name, 0o600)
    os.replace(name, path)

class AgentStore:
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()

    def _agent(self, agent_id: str) -> Path:
        if not _ID.fullmatch(agent_id):
            raise StoreError("Invalid agent identifier")
        return self.root / agent_id

    def _manifest(self, agent_id: str, revision: str) -> Path:
        if not _REV.fullmatch(revision):
            raise StoreError("Invalid revision")
        return self._agent(agent_id) / "revisions" / (revision + ".json")

    def _revision(self, spec: AgentSpec, prompt: str) -> str:
        payload = json.dumps({"spec": spec.manifest(), "prompt": prompt},
                             sort_keys=True).encode()
        return sha256(payload).hexdigest()[:12]

    def create(self, spec: AgentSpec, *, prompt: str = "Answer accurately and concisely.") -> str:
        base = self._agent(spec.id)
        if base.exists():
            raise StoreError("Agent already exists")
        revision = self._revision(spec, prompt)
        manifest = {"revision": revision, "spec": spec.manifest(), "prompt": prompt,
                    "parent": None, "source": "creation"}
        self._manifest(spec.id, revision).parent.mkdir(parents=True, exist_ok=True)
        _atomic_json(self._manifest(spec.id, revision), manifest)
        _atomic_json(base / "state.json", {"active": revision, "history": [revision]})
        return revision

    def state(self, agent_id: str) -> dict:
        p = self._agent(agent_id) / "state.json"
        if not p.exists():
            raise StoreError("Unknown agent")
        return json.loads(p.read_text())

    def get(self, agent_id: str, revision: str | None = None) -> dict:
        active = revision or self.state(agent_id)["active"]
        path = self._manifest(agent_id, active)
        if not path.is_file():
            raise StoreError("Unknown revision")
        return json.loads(path.read_text())

    def propose(self, agent_id: str, prompt: str, *, source: str) -> str:
        parent = self.get(agent_id)
        spec = AgentSpec.from_dict(parent["spec"])
        if not isinstance(prompt, str) or len(prompt) > 2000 or len(prompt) < 10:
            raise StoreError("Invalid candidate prompt")
        revision = self._revision(spec, prompt)
        path = self._manifest(agent_id, revision)
        if not path.exists():
            _atomic_json(path, {"revision": revision, "spec": spec.manifest(),
                                "prompt": prompt, "parent": parent["revision"],
                                "source": source})
        return revision

    def promote(self, agent_id: str, revision: str, *, approved: bool = False) -> None:
        if not approved:
            raise StoreError("Promotion requires explicit approval")
        self.get(agent_id, revision)
        state = self.state(agent_id)
        if revision == state["active"]:
            return
        state["active"] = revision
        state["history"].append(revision)
        _atomic_json(self._agent(agent_id) / "state.json", state)

    def rollback(self, agent_id: str, *, approved: bool = False) -> str:
        if not approved:
            raise StoreError("Rollback requires explicit approval")
        state = self.state(agent_id)
        if len(state["history"]) < 2:
            raise StoreError("No previous promoted revision")
        state["history"].pop()
        state["active"] = state["history"][-1]
        _atomic_json(self._agent(agent_id) / "state.json", state)
        return state["active"]

    def save_report(self, agent_id: str, name: str, obj: dict) -> Path:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", name):
            raise StoreError("Invalid report name")
        path = self._agent(agent_id) / "reports" / (name + ".json")
        _atomic_json(path, obj)
        return path
