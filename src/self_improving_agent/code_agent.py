"""P1/P2: execution-feedback coding agent with explicit, bounded repair attempts.

The model/proposer sees only the task statement, prior candidate source and
failure summaries; independent test inputs/answers never enter its prompt.
All candidate execution is delegated to P0's restricted verifier.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
import re
from typing import Callable

from .code_verifier import CodingTask, CodeResult, VerificationError, evaluate_code, wilson_interval

Generator = Callable[[str, str, str | None], str]
Verifier = Callable[[CodingTask, str], CodeResult]


@dataclass(frozen=True)
class RepairAttempt:
    number: int
    source: str
    result: CodeResult

    def summary(self) -> dict:
        return {"attempt": self.number, "source_sha256": self.result.source_sha256,
                "passed": self.result.passed, "total": self.result.total,
                "success": self.result.success, "failure_type": self.result.failure_type}


@dataclass(frozen=True)
class RepairReport:
    task_id: str
    baseline_passed: int
    best_passed: int
    total: int
    solved: bool
    improvement: int
    attempts: tuple[RepairAttempt, ...]

    def as_dict(self, *, include_code: bool = False) -> dict:
        rows = [a.summary() for a in self.attempts]
        if include_code:
            for row, attempt in zip(rows, self.attempts):
                row["source"] = attempt.source
        return {"task_id": self.task_id, "baseline_passed": self.baseline_passed,
                "best_passed": self.best_passed, "total": self.total, "solved": self.solved,
                "improvement": self.improvement, "attempts": rows}


def _extract_python(response: str) -> str:
    if not isinstance(response, str):
        raise VerificationError("Generator response must be text")
    value = response.strip()
    fenced = re.fullmatch(r"```(?:python)?\s*\n(.*?)\n```", value, flags=re.S | re.I)
    if fenced:
        value = fenced.group(1)
    if not value or len(value.encode("utf-8")) > 12000:
        raise VerificationError("Candidate code empty or oversized")
    return value + "\n"


def _feedback(result: CodeResult) -> str:
    failures: dict[str, int] = {}
    for row in result.cases:
        if not row["passed"]:
            kind = row["error"] or "wrong_result"
            failures[kind] = failures.get(kind, 0) + 1
    return (f"Independent tests: {result.passed}/{result.total} passed. "
            f"Failure type: {result.failure_type}. "
            f"Failure categories: {failures}. "
            "Revise the implementation, keeping the required function name. "
            "Expected answers and hidden test inputs are not available.")


def repair_task(
    task: CodingTask,
    generate: Generator,
    verify: Verifier,
    *,
    max_attempts: int = 3,
) -> RepairReport:
    if task.split != "dev":
        raise VerificationError("Adaptive repair is development-only; freeze before protected testing")
    if not 1 <= max_attempts <= 8:
        raise VerificationError("max_attempts must be 1–8")
    seen: set[str] = set()
    attempts: list[RepairAttempt] = []
    previous: str | None = None
    feedback = "First attempt. Return only runnable Python source code."
    for index in range(1, max_attempts + 1):
        source = _extract_python(generate(task.prompt, feedback, previous))
        if source in seen:
            break
        seen.add(source)
        result = verify(task, source)
        if result.task_id != task.id or result.total != len(task.cases):
            raise VerificationError("Verifier returned mismatched task or case count")
        attempts.append(RepairAttempt(index, source, result))
        if result.success:
            break
        feedback = _feedback(result)
        previous = source
    if not attempts:
        raise VerificationError("No candidate generated")
    baseline = attempts[0].result.passed
    best = max(attempts, key=lambda attempt: attempt.result.passed)
    return RepairReport(task.id, baseline, best.result.passed,
                        len(task.cases), best.result.success,
                        best.result.passed - baseline, tuple(attempts))


def evaluate_repair_suite(
    tasks: list[CodingTask],
    generate: Generator,
    verify: Verifier,
    *,
    max_attempts: int = 3,
    max_tasks: int = 40,
    on_best: Callable[[CodingTask, RepairAttempt], None] | None = None,
) -> dict:
    if not 1 <= len(tasks) <= max_tasks <= 200:
        raise VerificationError("Suite count or task budget invalid")
    if any(t.split != "dev" for t in tasks):
        raise VerificationError("Do not use test tasks for adaptive repair")
    reports = []
    for task in tasks:
        report = repair_task(task, generate, verify, max_attempts=max_attempts)
        reports.append(report)
        if on_best is not None:
            best = max(report.attempts, key=lambda attempt: attempt.result.passed)
            on_best(task, best)
    baseline = sum(report.baseline_passed == report.total for report in reports)
    improved = sum(report.solved for report in reports)
    return {
        "split": "dev", "task_count": len(reports),
        "baseline_solved": baseline, "repaired_solved": improved,
        "baseline_rate": baseline/len(reports), "repaired_rate": improved/len(reports),
        "baseline_wilson95": wilson_interval(baseline, len(reports)),
        "repaired_wilson95": wilson_interval(improved, len(reports)),
        "paired_wins": sum(r.baseline_passed != r.total and r.solved for r in reports),
        "paired_losses": 0,  # Best candidate retains baseline, never forces a regression.
        "attempts": sum(len(r.attempts) for r in reports),
        "reports": [r.as_dict() for r in reports],
        "warning": "This development-only comparison does not establish unseen generalization.",
    }


def real_code_generator(spec, *, allow_live: bool) -> Generator:
    """Real opt-in model generation; return code only, with no verifier inputs."""
    if not allow_live or spec.provider != "openai-compatible":
        raise VerificationError("Coding agent requires explicit live OpenAI-compatible model")
    from .engine import _request_live

    def generate(task_prompt: str, feedback: str, previous: str | None) -> str:
        user = ("TASK:\n" + task_prompt + "\n\nEXECUTION FEEDBACK:\n" + feedback)
        if previous:
            user += "\n\nPREVIOUS CODE:\n" + previous
        response, reason, usage = _request_live(
            spec, user,
            "You are a Python coding agent. Return only complete Python code. "
            "Implement the requested function without network calls, file access, "
            "side effects, shells or test manipulation. Use feedback to repair errors.")
        if reason not in ("stop", "completed") or not response.strip():
            raise VerificationError(f"Model generation failed: finish_reason={reason}")
        return response
    return generate
