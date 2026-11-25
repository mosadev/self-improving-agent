"""Long-horizon plan/act/observe executor with bounded retries, replanning and checkpoints.

Tools are injected; the planner does not create arbitrary process or network access.
"""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from time import monotonic
from typing import Any, Callable


class PlanError(ValueError):
    pass


@dataclass(frozen=True)
class PlanStep:
    id: str
    tool: str
    arguments: dict
    requires: tuple[str, ...] = ()
    retries: int = 0


@dataclass
class PlanReport:
    status: str
    observations: dict[str, Any] = field(default_factory=dict)
    events: list[dict] = field(default_factory=list)
    executed: int = 0
    replans: int = 0

    def as_dict(self) -> dict:
        return asdict(self)


def _validate(steps: list[PlanStep], allowed: set[str], limit: int) -> None:
    if not isinstance(steps, list) or len(steps) > limit:
        raise PlanError("Plan exceeds max steps")
    ids = set()
    for step in steps:
        if not isinstance(step, PlanStep) or not step.id or not step.id.replace("-", "").isalnum():
            raise PlanError("Malformed plan step")
        if step.id in ids:
            raise PlanError("Duplicate plan step")
        if not isinstance(step.arguments, dict):
            raise PlanError("Tool arguments must be objects")
        if step.tool not in allowed:
            raise PlanError("Plan requests a disallowed tool")
        if not 0 <= step.retries <= 3:
            raise PlanError("Retries out of range")
        ids.add(step.id)
    # Require chronological dependencies: avoids cycles and undefined references.
    seen: set[str] = set()
    for step in steps:
        if any(dep not in seen for dep in step.requires):
            raise PlanError("Dependencies must reference earlier steps")
        seen.add(step.id)


def execute_plan(
    steps: list[PlanStep],
    tools: dict[str, Callable[[dict, dict], Any]],
    *,
    verify: Callable[[PlanStep, Any], bool] | None = None,
    replan: Callable[[PlanStep, str, dict], list[PlanStep] | None] | None = None,
    max_steps: int = 20,
    max_actions: int = 50,
    max_replans: int = 2,
    timeout_seconds: float = 60,
) -> PlanReport:
    if not 1 <= max_steps <= 100 or not 1 <= max_actions <= 300:
        raise PlanError("Invalid resource budget")
    if not 0 <= max_replans <= 5 or not 0 < timeout_seconds <= 300:
        raise PlanError("Invalid replanning or time budget")
    allowed = set(tools)
    _validate(steps, allowed, max_steps)
    queued = list(steps)
    observations: dict[str, Any] = {}
    events: list[dict] = []
    executed, replans = 0, 0
    start = monotonic()
    index = 0
    while index < len(queued):
        if monotonic() - start > timeout_seconds:
            return PlanReport("timeout", observations, events, executed, replans)
        step = queued[index]
        if any(dep not in observations for dep in step.requires):
            raise PlanError("Missing prerequisite observation")
        successful = False
        failure = ""
        for attempt in range(step.retries + 1):
            if executed >= max_actions:
                return PlanReport("budget_exhausted", observations, events, executed, replans)
            executed += 1
            try:
                # Tools receive previous observations but cannot overwrite those records.
                output = tools[step.tool](dict(step.arguments), dict(observations))
                if verify is not None and not verify(step, output):
                    raise PlanError("Observation failed verifier")
                observations[step.id] = output
                events.append({"step": step.id, "tool": step.tool,
                               "status": "verified", "attempt": attempt + 1})
                successful = True
                break
            except Exception as exc:
                # Never leak untrusted tool exception strings into potentially public reports.
                failure = type(exc).__name__
                events.append({"step": step.id, "tool": step.tool,
                               "status": "failed", "error_type": failure,
                               "attempt": attempt + 1})
        if successful:
            index += 1
            continue
        if replan is None or replans >= max_replans:
            return PlanReport("failed", observations, events, executed, replans)
        replacement = replan(step, failure, dict(observations))
        if not replacement:
            return PlanReport("failed", observations, events, executed, replans)
        remaining = queued[:index] + replacement + queued[index + 1:]
        if len(remaining) > max_steps:
            return PlanReport("budget_exhausted", observations, events, executed, replans)
        _validate(remaining, allowed, max_steps)
        queued = remaining
        replans += 1
        events.append({"step": step.id, "status": "replanned", "replacement": [s.id for s in replacement]})
    return PlanReport("completed", observations, events, executed, replans)
