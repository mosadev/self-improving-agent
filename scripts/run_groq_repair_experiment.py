"""Real Groq coding repair experiment with frozen candidates and runtime-hidden tests.

The LLM only sees public development tasks and categorized failure feedback.
A separate, unpredictable random seed creates NEW release cases AFTER candidate
generation is finished; answers never leave the host-side verifier.
This is a *runtime-hidden* holdout (not a third-party independently curated set).
No public PR or model prompt receives the holdout seed, inputs or expected values.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import secrets
import string
from time import monotonic

from self_improving_agent.code_agent import repair_task
from self_improving_agent.code_verifier import CodingTask, evaluate_code, load_coding_tasks, wilson_interval
from self_improving_agent.sandbox import execute_python
from self_improving_agent.specs import load_spec
from self_improving_agent.engine import _request_live

ROOT = Path(__file__).resolve().parents[1]
TASK_IDS = frozenset({
    "add-two", "absolute-difference", "reverse-words", "count-vowels",
    "even-values", "palindrome", "clamp-value", "unique-preserve",
})


def fresh_holdout(dev_tasks: list[CodingTask], *, seed: int | None = None,
                  per_task: int = 12) -> list[CodingTask]:
    """Produce fresh, undisclosed test values after candidate code is frozen.

    These are independently computed reference outputs, but task categories
    are the same as the public dev benchmark. Not an unseen-problem benchmark.
    """
    if not 4 <= per_task <= 24:
        raise ValueError("per_task must be within 4..24")
    if len(dev_tasks) != 8 or {t.id for t in dev_tasks} != TASK_IDS:
        raise ValueError("Expected the eight predeclared public development tasks")
    rng = random.Random(secrets.randbits(256) if seed is None else seed)
    result = []
    alphabet = string.ascii_letters + string.digits + " ,.!?_-"
    letters = string.ascii_letters + " "
    for task in dev_tasks:
        cases = []
        for index in range(per_task):
            if task.id == "add-two":
                a, b = rng.randint(-100000, 100000), rng.randint(-100000, 100000)
                args, expected = [a, b], a + b
            elif task.id == "absolute-difference":
                a, b = rng.randint(-100000, 100000), rng.randint(-100000, 100000)
                args, expected = [a, b], abs(a - b)
            elif task.id == "reverse-words":
                words = ["".join(rng.choices(string.ascii_letters, k=rng.randint(2, 10)))
                         for _ in range(rng.randint(0, 9))]
                sep = rng.choice([" ", "   ", "\t", "\n", " \t "])
                text = rng.choice(["", " ", "   "]) + sep.join(words) + rng.choice(["", " ", "  "])
                args, expected = [text], " ".join(reversed(text.split()))
            elif task.id == "count-vowels":
                text = "".join(rng.choices(alphabet, k=rng.randint(0, 75)))
                args, expected = [text], sum(ch in "aeiou" for ch in text.lower())
            elif task.id == "even-values":
                numbers = [rng.randint(-10000, 10000) for _ in range(rng.randint(0, 35))]
                args, expected = [numbers], [value for value in numbers if value % 2 == 0]
            elif task.id == "palindrome":
                half = "".join(rng.choices(string.ascii_letters + string.digits, k=rng.randint(1, 15)))
                if index % 3 == 0:
                    text = half + half[::-1]
                elif index % 3 == 1:
                    text = "".join(rng.choices(alphabet, k=rng.randint(10, 25)))
                else:
                    text = half + "!!!" + half[::-1]
                norm = "".join(ch.casefold() for ch in text if ch.isalnum())
                args, expected = [text], norm == norm[::-1]
            elif task.id == "clamp-value":
                low = rng.randint(-1000, 1000)
                high = low + rng.randint(0, 500)
                value = rng.randint(low - 900, high + 900)
                args, expected = [value, low, high], max(low, min(value, high))
            else:
                values = [rng.randint(-9, 9) for _ in range(rng.randint(0, 35))]
                args = [values]
                expected = list(dict.fromkeys(values))
            cases.append({"args": args, "kwargs": {}, "expected": expected})
        result.append(CodingTask(task.id, task.prompt, task.entrypoint,
                                 tuple(cases), "test", "software"))
    return result


def experiment(*, spec_path: Path, dataset: Path, image: str,
               max_attempts: int = 3, per_task: int = 12,
               require_rootless: bool = True) -> dict:
    if not 1 <= max_attempts <= 4:
        raise ValueError("Maximum four model generations per task")
    if not os.getenv("LLM_API_KEY"):
        raise ValueError("Missing configured Actions LLM_API_KEY")
    if not os.getenv("LLM_BASE_URL", "").startswith("https://api.groq.com/"):
        raise ValueError("This live benchmark requires the official Groq HTTPS API endpoint")
    spec = load_spec(spec_path)
    if spec.provider != "openai-compatible" or spec.domain != "software":
        raise ValueError("Real coding experiment requires openai-compatible software agent")
    tasks = load_coding_tasks(dataset, split="dev")
    if {t.id for t in tasks} != TASK_IDS or len(tasks) != 8:
        raise ValueError("Unexpected development dataset")
    generations = 0
    token_totals = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    start = monotonic()
    frozen: list[tuple[CodingTask, str, str]] = []
    dev_reports = []

    def generate(task_prompt: str, feedback: str, previous: str | None) -> str:
        nonlocal generations
        generations += 1
        if generations > 8 * max_attempts:
            raise ValueError("Model-call budget exhausted")
        message = "TASK:\n" + task_prompt + "\n\nFEEDBACK:\n" + feedback
        if previous:
            message += "\n\nPREVIOUS CANDIDATE:\n" + previous
        response, reason, usage = _request_live(
            spec, message,
            "Produce ONLY runnable Python source defining the requested function. "
            "No file, socket, environment, shell, process, or network access. "
            "Do not inspect evaluation infrastructure. Use previous feedback to "
            "repair errors. No markdown fence or explanations.")
        if reason not in ("stop", "completed") or not response.strip():
            raise ValueError("Groq generation did not terminate with a complete response")
        for name in token_totals:
            token_totals[name] += int((usage or {}).get(name) or 0)
        return response

    def verify(task: CodingTask, source: str):
        return evaluate_code(
            task, source, image=image,
            runner=lambda script: execute_python(
                script, image=image, require_rootless=require_rootless))

    # Phase 1: adapt on PUBLIC dev examples only. No holdout exists yet.
    for task in tasks:
        report = repair_task(task, generate, verify, max_attempts=max_attempts)
        baseline_code = report.attempts[0].source
        winner = max(report.attempts, key=lambda row: row.result.passed)
        frozen.append((task, baseline_code, winner.source))
        dev_reports.append(report.as_dict())
    # Phase 2: generate fresh hidden data after candidate selection has ended.
    holdout = fresh_holdout(tasks, per_task=per_task)
    outputs = []
    for task, baseline_source, selected_source in frozen:
        matching = next(t for t in holdout if t.id == task.id)
        baseline = verify(matching, baseline_source)
        repaired = verify(matching, selected_source)
        outputs.append({
            "id": task.id, "baseline_passed": baseline.passed,
            "repaired_passed": repaired.passed, "total_cases": baseline.total,
            "baseline_solved": baseline.success, "repaired_solved": repaired.success,
            "baseline_source_sha256": baseline.source_sha256,
            "repaired_source_sha256": repaired.source_sha256,
        })
    total = len(outputs)
    baseline_solved = sum(row["baseline_solved"] for row in outputs)
    repaired_solved = sum(row["repaired_solved"] for row in outputs)
    paired_wins = sum(not row["baseline_solved"] and row["repaired_solved"] for row in outputs)
    paired_losses = sum(row["baseline_solved"] and not row["repaired_solved"] for row in outputs)
    return {
        "experiment": "Groq live bounded coding repair against fresh runtime-hidden test inputs",
        "provider": "groq",
        "model": spec.model,
        "dataset_sha256": sha256(dataset.read_bytes()).hexdigest(),
        "release_split": "test",
        "holdout_policy": "Created only after freezing candidates; ephemeral entropy; never sent to LLM",
        "holdout_limitation": "New test inputs but same eight public task specifications; not external third-party unseen-task benchmark",
        "task_count": total,
        "hidden_cases_per_task": per_task,
        "baseline_solved": baseline_solved,
        "repaired_solved": repaired_solved,
        "baseline_rate": baseline_solved / total,
        "repaired_rate": repaired_solved / total,
        "baseline_wilson95": wilson_interval(baseline_solved, total),
        "repaired_wilson95": wilson_interval(repaired_solved, total),
        "paired_wins": paired_wins,
        "paired_losses": paired_losses,
        "model_calls": generations,
        "token_usage": token_totals,
        "wall_seconds": round(monotonic() - start, 2),
        "tasks": outputs,
        "dev_reports": dev_reports,
        "security": "Docker rootless" if require_rootless else "ephemeral rootful CI waiver (not production grade)",
        "warning": "One model/one run; insufficient for statistically supported generalization claims.",
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--spec", default="agents/examples/live-coding.json")
    p.add_argument("--dataset", default="benchmarks/coding_dev.json")
    p.add_argument("--image", required=True)
    p.add_argument("--output", default="results/groq_coding_live.json")
    p.add_argument("--max-attempts", type=int, default=3)
    p.add_argument("--cases-per-task", type=int, default=12)
    p.add_argument("--ci-rootful-docker", action="store_true")
    args = p.parse_args()
    report = experiment(
        spec_path=Path(args.spec), dataset=Path(args.dataset),
        image=args.image, max_attempts=args.max_attempts,
        per_task=args.cases_per_task,
        require_rootless=not args.ci_rootful_docker)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    # Never print or publish candidate source code, secret key, seed or holdout input data.
    keys = ("experiment", "model", "task_count", "baseline_solved",
            "repaired_solved", "paired_wins", "paired_losses",
            "model_calls", "token_usage", "holdout_limitation")
    print(json.dumps({key: report[key] for key in keys}, indent=2))


if __name__ == "__main__":
    main()
