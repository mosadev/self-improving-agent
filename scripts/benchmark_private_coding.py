"""Externally curated, immutable private coding benchmark with sealed release tests.

Task statements are given to Groq because the model must solve them. Development
oracle feedback contains only counts/categories; release oracle cases and expected
outputs are never sent to the model or uploaded in artifacts.

The same independent task specification appears in both external files, but the
development and release input/output cases MUST be disjoint.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from time import monotonic

from self_improving_agent.code_agent import repair_task
from self_improving_agent.code_verifier import (
    CodingTask, VerificationError, evaluate_code, load_coding_tasks, wilson_interval,
)
from self_improving_agent.engine import _request_live
from self_improving_agent.sandbox import execute_python
from self_improving_agent.specs import load_spec


def _hash(path: Path) -> str:
    if path.stat().st_size > 512_000:
        raise VerificationError("Private dataset file exceeds 512 KB")
    return sha256(path.read_bytes()).hexdigest()


def verify_manifest(manifest: Path, dev: Path, holdout: Path) -> dict:
    """Check immutable curator-provided provenance and byte-level dataset pins."""
    obj = json.loads(manifest.read_text(encoding="utf-8"))
    required = {"schema_version", "dataset_id", "curator", "curation_method",
                "license", "dev_sha256", "holdout_sha256"}
    if not isinstance(obj, dict) or not required.issubset(obj):
        raise VerificationError("Private curator manifest missing required fields")
    if obj["schema_version"] != 1:
        raise VerificationError("Unsupported external benchmark schema")
    for field in ("dataset_id", "curator", "curation_method", "license"):
        value = obj[field]
        if not isinstance(value, str) or not 3 <= len(value) <= 160:
            raise VerificationError("Missing private benchmark curator provenance")
    if not obj["curator"].strip() or not obj["license"].strip():
        raise VerificationError("Empty curator/license")
    if _hash(dev) != obj["dev_sha256"] or _hash(holdout) != obj["holdout_sha256"]:
        raise VerificationError("Curator-provided dataset SHA-256 mismatch")
    if dev.resolve() == holdout.resolve():
        raise VerificationError("Dev and holdout files must differ")
    return obj


def _case_key(case: dict) -> str:
    return json.dumps({"args": case["args"], "kwargs": case["kwargs"]},
                      sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def validate_suites(dev: list[CodingTask], heldout: list[CodingTask],
                    *, min_tasks: int = 12, max_tasks: int = 40) -> None:
    if not min_tasks <= len(dev) <= max_tasks or len(dev) != len(heldout):
        raise VerificationError("Private benchmark requires 12–40 paired tasks")
    public_path = Path(__file__).resolve().parents[1] / "benchmarks" / "coding_dev.json"
    if public_path.is_file():
        public = load_coding_tasks(public_path, split="dev")
        known = {" ".join(t.prompt.casefold().split()) for t in public}
        if any(" ".join(t.prompt.casefold().split()) in known for t in dev):
            raise VerificationError("Private suite repeats a public development task prompt")
    by_id = {task.id: task for task in heldout}
    if len(by_id) != len(heldout) or {t.id for t in dev} != set(by_id):
        raise VerificationError("Dev and release tasks must have identical unique IDs")
    prompts = set()
    for task in dev:
        test = by_id[task.id]
        if task.split != "dev" or test.split != "test":
            raise VerificationError("Private task splits must be dev/test")
        if (task.prompt, task.entrypoint, task.category) != (
            test.prompt, test.entrypoint, test.category
        ):
            raise VerificationError("Frozen release task must match the dev task specification")
        if task.prompt in prompts:
            raise VerificationError("Duplicate private problem statements")
        prompts.add(task.prompt)
        if len(task.cases) < 2 or len(test.cases) < 5:
            raise VerificationError("Require >=2 dev and >=5 release examples per task")
        dev_inputs = {_case_key(c) for c in task.cases}
        test_inputs = {_case_key(c) for c in test.cases}
        if len(dev_inputs) != len(task.cases) or len(test_inputs) != len(test.cases):
            raise VerificationError("Repeated inputs within a coding task")
        if dev_inputs.intersection(test_inputs):
            raise VerificationError("Release and dev examples overlap")


def validate_private_files(manifest: Path, dev: Path, holdout: Path,
                           *, minimum_tasks: int = 12) -> dict:
    provenance = verify_manifest(manifest, dev, holdout)
    development = load_coding_tasks(dev, split="dev")
    release = load_coding_tasks(holdout, split="test")
    validate_suites(development, release, min_tasks=minimum_tasks)
    return {"validated": True, "task_count": len(development),
            "release_case_count": sum(len(t.cases) for t in release),
            "dataset_id": provenance["dataset_id"],
            "manifest_sha256": _hash(manifest)}


def _safe_score_count(task_results: list[dict], field: str) -> int:
    return sum(bool(t[field]) for t in task_results)


def run_benchmark(*, dev_path: Path, holdout_path: Path, manifest_path: Path,
                  spec_path: Path, image: str, max_attempts: int = 3,
                  require_rootless: bool = True,
                  provider_call=None, sandbox_call=None,
                  minimum_tasks: int = 12) -> dict:
    if not 1 <= max_attempts <= 4:
        raise VerificationError("Maximum four attempts per task")
    if not 12 <= minimum_tasks <= 40:
        raise VerificationError("Minimum tasks must be 12–40")
    provenance = verify_manifest(manifest_path, dev_path, holdout_path)
    # Load development only initially. Release file bytes are checksum-checked
    # but never loaded as task objects until all candidates are frozen.
    dev_tasks = load_coding_tasks(dev_path, split="dev")
    if not minimum_tasks <= len(dev_tasks) <= 40:
        raise VerificationError("Unexpected number of privately curated tasks")
    spec = load_spec(spec_path)
    if spec.domain != "software" or spec.provider != "openai-compatible":
        raise VerificationError("Private benchmark requires approved live software agent")
    if provider_call is None:
        if not os.getenv("LLM_API_KEY"):
            raise VerificationError("LLM_API_KEY is required for live experiment")
        if os.getenv("LLM_BASE_URL", "").rstrip("/") != "https://api.groq.com/openai/v1":
            raise VerificationError("Use the official Groq HTTPS API")
        provider_call = _request_live
    if sandbox_call is None:
        sandbox_call = lambda script: execute_python(
            script, image=image, require_rootless=require_rootless)

    start = monotonic()
    calls = 0
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    frozen = []

    def generate(prompt: str, feedback: str, previous: str | None) -> str:
        nonlocal calls
        calls += 1
        if calls > len(dev_tasks) * max_attempts:
            raise VerificationError("Model call budget exhausted")
        message = "TASK:\n" + prompt + "\n\nEXECUTION FEEDBACK:\n" + feedback
        if previous is not None:
            message += "\n\nPREVIOUS CODE:\n" + previous
        answer, finish, tokens = provider_call(
            spec, message,
            "Write ONLY complete runnable Python code defining the named function. "
            "No markdown. No file access, process/network/shell calls, or test introspection. "
            "Use the execution feedback to improve your solution.")
        if finish not in ("stop", "completed") or not isinstance(answer, str) or not answer.strip():
            raise VerificationError("Provider produced incomplete coding response")
        for k in usage:
            usage[k] += int((tokens or {}).get(k) or 0)
        if usage["total_tokens"] > 200_000:
            raise VerificationError("Token budget exceeded")
        return answer

    def verify(task: CodingTask, source: str):
        return evaluate_code(task, source, image=image, runner=sandbox_call)

    # Task-specific public-to-agent prompts and dev feedback are allowed;
    # release cases cannot influence generation, retry or candidate selection.
    for dev_task in dev_tasks:
        report = repair_task(dev_task, generate, verify, max_attempts=max_attempts)
        initial = report.attempts[0].source
        winner = max(report.attempts, key=lambda r: r.result.passed)
        frozen.append((dev_task, initial, winner.source, len(report.attempts)))

    # The release oracle is loaded only AFTER all generation/candidate freezing.
    holdout_tasks = load_coding_tasks(holdout_path, split="test")
    validate_suites(dev_tasks, holdout_tasks, min_tasks=minimum_tasks)
    release_by_id = {t.id: t for t in holdout_tasks}
    results = []
    for dev_task, initial, selected, attempts in frozen:
        release_task = release_by_id[dev_task.id]
        baseline = verify(release_task, initial)
        revised = verify(release_task, selected)
        results.append({
            "task_hash": sha256(dev_task.id.encode()).hexdigest()[:12],
            "release_cases": release_task.cases.__len__(),
            "baseline_cases_passed": baseline.passed,
            "repaired_cases_passed": revised.passed,
            "baseline_solved": baseline.success,
            "repaired_solved": revised.success,
            "attempts": attempts,
            "baseline_source_sha256": baseline.source_sha256,
            "repaired_source_sha256": revised.source_sha256,
        })

    n = len(results)
    before = _safe_score_count(results, "baseline_solved")
    after = _safe_score_count(results, "repaired_solved")
    return {
        "experiment": "independently curated private coding suite (external source)",
        "curation": {"dataset_id": provenance["dataset_id"],
                     "curator": provenance["curator"],
                     "curation_method": provenance["curation_method"],
                     "license": provenance["license"]},
        "provenance_is_self_attested": True,
        "manifest_sha256": _hash(manifest_path),
        "dev_sha256": _hash(dev_path),
        "holdout_sha256": _hash(holdout_path),
        "provider": "groq" if provider_call is _request_live else "test-double",
        "model": spec.model,
        "tasks": n,
        "release_cases": sum(x["release_cases"] for x in results),
        "baseline_solved": before,
        "repaired_solved": after,
        "baseline_rate": before / n,
        "repaired_rate": after / n,
        "paired_wins": sum(not x["baseline_solved"] and x["repaired_solved"] for x in results),
        "paired_losses": sum(x["baseline_solved"] and not x["repaired_solved"] for x in results),
        "baseline_wilson95": wilson_interval(before, n),
        "repaired_wilson95": wilson_interval(after, n),
        "model_calls": calls,
        "token_usage": usage,
        "seconds": round(monotonic() - start, 2),
        "results": results,
        "runner": "production rootless" if require_rootless else "ephemeral rootful CI exception",
        "caveats": [
            "The external curator supplies provenance; CI does not independently audit curator independence.",
            "Task statements and failure summaries are shared with the model provider; release oracle cases are not.",
            "A single run does not establish robust generalization. Use multiple independent samples and seeds.",
            "CI rootful Docker exception is not an independent sandbox security audit.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", required=True)
    parser.add_argument("--holdout", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--spec", default="agents/examples/live-coding.json")
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--output", default="results/private-coding-summary.json")
    parser.add_argument("--ci-rootful-docker", action="store_true")
    args = parser.parse_args()
    if args.validate_only:
        print(json.dumps(validate_private_files(Path(args.manifest), Path(args.dev),
                                                Path(args.holdout)), indent=2))
        return
    report = run_benchmark(
        dev_path=Path(args.dev), holdout_path=Path(args.holdout),
        manifest_path=Path(args.manifest), spec_path=Path(args.spec),
        image=args.image, max_attempts=args.attempts,
        require_rootless=not args.ci_rootful_docker)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                      encoding="utf-8")
    os.chmod(output, 0o600)
    # Only summary metrics, no task text, hidden inputs, oracle outputs or source.
    print(json.dumps({k: report[k] for k in (
        "experiment", "tasks", "release_cases", "baseline_solved", "repaired_solved",
        "paired_wins", "paired_losses", "model_calls", "token_usage")}, indent=2))


if __name__ == "__main__":
    main()
