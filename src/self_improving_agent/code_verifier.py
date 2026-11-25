"""P0: independent executable verification of function-level Python tasks.

Candidate generators receive only task.prompt and summarized failure feedback.
Tests are loaded separately and executed only via the restricted Docker runner.
This harness is NOT a defense against malicious grader-tampering code: use an
isolated, independently reviewed judge for adversarial benchmarks.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from hashlib import sha256
from math import sqrt
import json
from pathlib import Path
import re
import secrets
from typing import Callable

from .sandbox import SandboxResult, execute_python, SandboxError


class VerificationError(ValueError):
    pass


_ID = re.compile(r"^[a-z][a-z0-9_-]{2,63}$")
_FUNCTION = re.compile(r"^[a-zA-Z_][a-zA-Z_0-9]{0,63}$")


@dataclass(frozen=True)
class CodingTask:
    id: str
    prompt: str
    entrypoint: str
    cases: tuple[dict, ...]
    split: str = "dev"
    category: str = "software"

    @classmethod
    def parse(cls, obj: dict) -> "CodingTask":
        if not isinstance(obj, dict) or set(obj) != {"id", "prompt", "entrypoint", "cases", "split", "category"}:
            raise VerificationError("Unexpected or missing code task fields")
        if not isinstance(obj["id"], str) or not _ID.fullmatch(obj["id"]):
            raise VerificationError("Invalid task identifier")
        if not isinstance(obj["entrypoint"], str) or not _FUNCTION.fullmatch(obj["entrypoint"]):
            raise VerificationError("Invalid function name")
        if not isinstance(obj["prompt"], str) or not 10 <= len(obj["prompt"]) <= 4000:
            raise VerificationError("Task prompt must be 10-4000 characters")
        if obj["split"] not in ("train", "dev", "test", "adversarial", "safety"):
            raise VerificationError("Invalid split")
        if obj["category"] != "software":
            raise VerificationError("Only software coding tasks supported")
        cases = obj["cases"]
        if not isinstance(cases, list) or not 1 <= len(cases) <= 30:
            raise VerificationError("Each coding task needs 1-30 independent test cases")
        normalized = []
        for case in cases:
            if not isinstance(case, dict) or set(case) != {"args", "kwargs", "expected"}:
                raise VerificationError("Case requires args, kwargs, expected")
            if not isinstance(case["args"], list) or not isinstance(case["kwargs"], dict):
                raise VerificationError("Invalid test arguments")
            if not all(isinstance(k, str) and _FUNCTION.fullmatch(k) for k in case["kwargs"]):
                raise VerificationError("Invalid keyword arguments")
            normalized.append(case)
        # JSON roundtrip enforces serializable, bounded test data.
        if len(json.dumps(normalized)) > 12000:
            raise VerificationError("Too many test bytes")
        return cls(obj["id"], obj["prompt"], obj["entrypoint"], tuple(normalized),
                   obj["split"], obj["category"])


def load_coding_tasks(path: str | Path, *, split: str) -> list[CodingTask]:
    if split not in ("train", "dev", "test", "adversarial", "safety"):
        raise VerificationError("Unknown requested split")
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, list) or len(raw) > 200:
        raise VerificationError("Dataset must be a list of at most 200 coding tasks")
    tasks = [CodingTask.parse(obj) for obj in raw]
    ids = [task.id for task in tasks]
    if len(ids) != len(set(ids)):
        raise VerificationError("Duplicate task ID")
    return [task for task in tasks if task.split == split]


@dataclass(frozen=True)
class CodeResult:
    task_id: str
    passed: int
    total: int
    success: bool
    failure_type: str
    cases: tuple[dict, ...]
    source_sha256: str

    def as_dict(self) -> dict:
        return asdict(self)


def _harness(source: str, task: CodingTask, nonce: str) -> str:
    """Build a sandbox script from candidate code and test *inputs*.

    The generator receives no tests; candidate runtime may inspect test inputs
    in the script, but expected answers never enter the sandbox. This is not
    an adversarially tamper-proof grader.
    """
    # Only test inputs cross the sandbox boundary; expected outputs stay outside.
    data = json.dumps([{"args": c["args"], "kwargs": c["kwargs"]}
                       for c in task.cases], ensure_ascii=True)
    return (source + "\n\n"
            + "import json as _verify_json\n"
            + "_verify_cases = _verify_json.loads(" + repr(data) + ")\n"
            + "_verify_results = []\n"
            + "for _verify_case in _verify_cases:\n"
            + "    try:\n"
            + "        _verify_actual = " + task.entrypoint
            + "(*_verify_case['args'], **_verify_case['kwargs'])\n"
            + "        _verify_results.append({'value': _verify_actual, 'error': None})\n"
            + "    except Exception as _verify_exc:\n"
            + "        _verify_results.append({'value': None, 'error': type(_verify_exc).__name__})\n"
            + "print(" + repr("__CODE_VERIFIER_" + nonce + "__")
            + " + _verify_json.dumps(_verify_results, separators=(',', ':')))\n")


def evaluate_code(
    task: CodingTask, source: str, *, image: str,
    timeout: int = 10, runner: Callable | None = None,
    require_rootless: bool = True,
) -> CodeResult:
    if not isinstance(source, str) or not source.strip() or len(source.encode("utf-8")) > 12000:
        raise VerificationError("Candidate code must contain 1–12000 UTF-8 bytes")
    digest = sha256(source.encode()).hexdigest()
    nonce = secrets.token_hex(16)
    harness = _harness(source, task, nonce)
    try:
        if runner is None:
            result = execute_python(harness, image=image, timeout=timeout,
                                    require_rootless=require_rootless)
        else:
            result = runner(harness)
    except SandboxError:
        # Never pretend missing isolation is a test failure or success.
        raise VerificationError("Sandbox unavailable; refusing untrusted code") from None
    if not isinstance(result, SandboxResult):
        raise VerificationError("Runner must return SandboxResult")
    marker = "__CODE_VERIFIER_" + nonce + "__"
    summaries = [line[len(marker):] for line in result.stdout.splitlines()
                 if line.startswith(marker)]
    if result.exit_code != 0 or result.timed_out or len(summaries) != 1:
        status = "timeout" if result.timed_out else "execution_error"
        return CodeResult(task.id, 0, len(task.cases), False, status, (), digest)
    try:
        rows = json.loads(summaries[0])
        if not isinstance(rows, list) or len(rows) != len(task.cases):
            raise ValueError()
        if any(not isinstance(x, dict) or set(x) != {"value", "error"}
               or (x["error"] is not None and
                   (not isinstance(x["error"], str) or len(x["error"]) > 80))
               for x in rows):
            raise ValueError()
    except (ValueError, TypeError):
        return CodeResult(task.id, 0, len(task.cases), False, "malformed_verifier_output", (), digest)
    checked = []
    for row, case in zip(rows, task.cases):
        ok = (row["error"] is None and
              type(row["value"]) is type(case["expected"]) and
              row["value"] == case["expected"])
        checked.append({"passed": bool(ok), "error": row["error"]})
    passed = sum(row["passed"] for row in checked)
    return CodeResult(task.id, passed, len(checked), passed == len(checked),
                      "none" if passed == len(checked) else "assertion_or_exception",
                      tuple(checked), digest)


def wilson_interval(successes: int, trials: int, *, z: float = 1.96) -> tuple[float, float]:
    if not isinstance(trials, int) or not isinstance(successes, int) or not 0 <= successes <= trials:
        raise VerificationError("Invalid success counts")
    if trials == 0:
        return (0.0, 1.0)
    p = successes / trials
    denom = 1 + z*z/trials
    center = (p + z*z/(2*trials)) / denom
    radius = z * sqrt(p*(1-p)/trials + z*z/(4*trials*trials)) / denom
    return (max(0., center-radius), min(1., center+radius))
