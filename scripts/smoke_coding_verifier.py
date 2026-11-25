"""Actual Docker-based coding verifier smoke; no host candidate execution.

CI rootful Docker waiver is ONLY used on ephemeral GitHub test runners.
Production verifier defaults to refusing a non-rootless daemon.
"""
from __future__ import annotations

import argparse
import json
from self_improving_agent.code_verifier import CodingTask, evaluate_code
from self_improving_agent.code_agent import repair_task
from self_improving_agent.sandbox import execute_python


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--image", required=True)
    p.add_argument("--ci-rootful-docker", action="store_true")
    args = p.parse_args()
    task = CodingTask.parse({
        "id": "smoke-add", "prompt": "Implement add_two(a,b) to add two integers.",
        "entrypoint": "add_two", "split": "dev", "category": "software",
        "cases": [{"args": [2,3], "kwargs": {}, "expected": 5},
                  {"args": [-1,1], "kwargs": {}, "expected": 0},
                  {"args": [0,0], "kwargs": {}, "expected": 0}],
    })
    def sandbox(script):
        return execute_python(script, image=args.image,
                              require_rootless=not args.ci_rootful_docker)
    broken = evaluate_code(task, "def add_two(a,b):\n    return a - b",
                           image=args.image, runner=sandbox)
    fixed = evaluate_code(task, "def add_two(a,b):\n    return a + b",
                          image=args.image, runner=sandbox)
    assert not broken.success and broken.passed < broken.total, broken
    assert fixed.success and fixed.passed == fixed.total, fixed
    generated = []
    def repair_generator(prompt, feedback, previous):
        generated.append({"feedback": feedback, "previous": previous is not None})
        return ("def add_two(a,b):\\n    return a - b" if previous is None
                else "def add_two(a,b):\\n    return a + b")
    outcome = repair_task(
        task, repair_generator,
        lambda t,source: evaluate_code(t, source, image=args.image, runner=sandbox),
        max_attempts=3)
    assert outcome.baseline_passed == 1 and outcome.best_passed == 3, outcome
    assert len(outcome.attempts) == 2 and generated[1]["previous"], generated
    print(json.dumps({"image": args.image, "baseline_passed": broken.passed,
                      "repaired_passed": fixed.passed, "total": fixed.total, "repair_attempts": len(outcome.attempts),
                      "repair_loop_baseline_passed": outcome.baseline_passed,
                      "repair_loop_best_passed": outcome.best_passed,
                      "runner": "Docker rootful CI exception" if args.ci_rootful_docker else "Docker rootless",
                      "warning": "Fixed example is scripted; not AI learning evidence."}, indent=2))


if __name__ == "__main__":
    main()
