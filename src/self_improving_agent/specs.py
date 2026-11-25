"""Strict, JSON-backed AgentSpec v1 contract (JSON is valid YAML 1.2).

Phase 0 validates configuration only; it never executes tools or calls an LLM.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
from typing import Any

_DOMAINS = frozenset({"engineering", "software", "research", "business", "productivity"})
_PROVIDERS = frozenset({"mock", "openai-compatible", "local-transformers"})
_TOOLS = frozenset({"calculator", "source_search", "code_review", "none"})
_ID = re.compile(r"^[a-z][a-z0-9-]{2,63}$")
_ALLOWED = frozenset({
    "spec_version", "id", "domain", "objective", "provider",
    "model", "adapter_path", "tools", "max_steps", "max_calls", "verification",
})


class SpecError(ValueError):
    """Invalid or unsafe declarative agent specification."""


@dataclass(frozen=True)
class AgentSpec:
    spec_version: int
    id: str
    domain: str
    objective: str
    provider: str
    model: str
    tools: tuple[str, ...]
    max_steps: int
    max_calls: int
    verification: str
    adapter_path: str | None = None

    @classmethod
    def from_dict(cls, obj: Any) -> AgentSpec:
        if not isinstance(obj, dict):
            raise SpecError("Agent spec must be a JSON object")
        extra = set(obj) - _ALLOWED
        missing = (_ALLOWED - {"adapter_path"}) - set(obj)
        if missing or extra:
            raise SpecError(f"Unexpected or missing spec fields: missing={sorted(missing)}, extra={sorted(extra)}")
        if type(obj["spec_version"]) is not int or obj["spec_version"] != 1:
            raise SpecError("spec_version must be 1")
        if not isinstance(obj["id"], str) or not _ID.fullmatch(obj["id"]):
            raise SpecError("id must be a lowercase slug (3-64 chars)")
        if not isinstance(obj["domain"], str) or obj["domain"] not in _DOMAINS:
            raise SpecError("Unsupported domain")
        if not isinstance(obj["objective"], str) or not (10 <= len(obj["objective"].strip()) <= 1000):
            raise SpecError("objective must be 10-1000 characters")
        if not isinstance(obj["provider"], str) or obj["provider"] not in _PROVIDERS:
            raise SpecError("Unsupported provider")
        if not isinstance(obj["model"], str) or not obj["model"].strip() or len(obj["model"]) > 128:
            raise SpecError("model must be a nonempty model identifier")
        if not isinstance(obj["tools"], list) or any(
            not isinstance(t, str) or t not in _TOOLS for t in obj["tools"]
        ) or len(set(obj["tools"])) != len(obj["tools"]):
            raise SpecError("tools must be a unique allowlisted list")
        if "none" in obj["tools"] and len(obj["tools"]) > 1:
            raise SpecError("none cannot be combined with other tools")
        adapter = obj.get("adapter_path")
        if adapter is not None:
            if not isinstance(adapter, str) or not adapter.strip() or len(adapter) > 512:
                raise SpecError("adapter_path must be a local directory path")
            if obj["provider"] != "local-transformers":
                raise SpecError("adapter_path requires local-transformers provider")
        for field in ("max_steps", "max_calls"):

            if type(obj[field]) is not int or not 1 <= obj[field] <= 100:
                raise SpecError(f"{field} must be an integer between 1 and 100")
        if obj["max_calls"] > obj["max_steps"]:
            raise SpecError("max_calls cannot exceed max_steps")
        if not isinstance(obj["verification"], str) or obj["verification"] not in ("numeric", "deterministic", "lexical"):
            raise SpecError("Unsupported verifier")
        if obj["domain"] == "engineering" and obj["verification"] == "lexical":
            raise SpecError("Engineering agents require numeric or deterministic verification")
        return cls(
            spec_version=1, id=obj["id"], domain=obj["domain"],
            objective=obj["objective"].strip(), provider=obj["provider"],
            model=obj["model"].strip(), tools=tuple(obj["tools"]),
            max_steps=obj["max_steps"], max_calls=obj["max_calls"],
            verification=obj["verification"], adapter_path=adapter,
        )

    def manifest(self) -> dict[str, Any]:
        """Public, credential-free configuration manifest."""
        manifest = {
            "spec_version": self.spec_version, "id": self.id,
            "domain": self.domain, "objective": self.objective,
            "provider": self.provider, "model": self.model,
            "tools": list(self.tools), "max_steps": self.max_steps,
            "max_calls": self.max_calls, "verification": self.verification,
        }
        if self.adapter_path is not None:
            manifest["adapter_path"] = self.adapter_path
        return manifest


def load_spec(path: str | Path) -> AgentSpec:
    p = Path(path)
    if p.suffix.lower() != ".json":
        raise SpecError("Agent specs currently use .json; general YAML is not supported")
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SpecError(f"Cannot load JSON agent spec: {type(exc).__name__}") from None
    return AgentSpec.from_dict(raw)
