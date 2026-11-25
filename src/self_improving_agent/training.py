"""Offline verified-feedback export for future SFT/preference experiments.

This module does NOT train or modify LLM model weights, and never includes test data.
"""
from __future__ import annotations
import json
from pathlib import Path

class TrainingError(ValueError):
    pass

def export_verified_dev(report: dict, dataset: list[dict], target: str | Path,
                        *, approved: bool = False) -> dict:
    if not approved:
        raise TrainingError("Export of model answers requires explicit approval")
    if report.get("split") != "dev" or report.get("provider") in (None, "mock"):
        raise TrainingError("Only real-model, dev-only reports may be exported")
    source = {t["id"]: t for t in dataset if t.get("split") == "dev"}
    lines = []
    for row in report.get("cases", []):
        task = source.get(row.get("id"))
        if task is None:
            raise TrainingError("Report contains a task outside development data")
        if row.get("score") != 1 or row.get("finish_reason") != "stop":
            continue
        if not isinstance(row.get("answer"), str) or not row["answer"]:
            continue
        # Prompts and responses may contain proprietary content: opt-in only.
        lines.append(json.dumps({
            "task_id": row["id"], "instruction": task["input"],\n            "split": "dev", "verified": True,
            "verified_response": row["answer"], "source": "verified_dev",
            "provider": report["provider"],
        }, ensure_ascii=False))
    p = Path(target)
    p.parent.mkdir(parents=True, exist_ok=True)
    # Owner-readable only. Never create test data in a training export.
    import os
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(p, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + ("\n" if lines else ""))
    return {"verified_examples": len(lines), "path": str(p),
            "warning": "Offline dataset only; no training, RL or model-weight updates occurred"}
