"""P0–P2 CLI: opt-in development repair and frozen release-check evaluation."""
from __future__ import annotations

from hashlib import sha256
import json
import os
import tempfile
from pathlib import Path

from .code_agent import evaluate_repair_suite, real_code_generator
from .code_verifier import VerificationError, evaluate_code, load_coding_tasks, wilson_interval
from .specs import AgentSpec


def add_parsers(commands) -> None:
    repair = commands.add_parser("repair-code", help="P1/P2: execution-feedback repair on dev coding tasks")
    repair.add_argument("agent_id", help="Existing OpenAI-compatible software agent")
    repair.add_argument("--dataset", default="benchmarks/coding_dev.json")
    repair.add_argument("--image", required=True, help="Previously pulled, sha256-digest-pinned Docker image")
    repair.add_argument("--max-attempts", type=int, default=3)
    repair.add_argument("--max-tasks", type=int, default=10)
    repair.add_argument("--allow-live", action="store_true", help="Explicit opt-in to model API charges")
    repair.add_argument("--approve-execution", action="store_true",
                        help="Explicitly approve running model-generated code in a rootless sandbox")
    release = commands.add_parser("evaluate-code", help="P0: evaluate frozen source on private test tasks")
    release.add_argument("--dataset", required=True, help="External benchmark JSON; not a training input")
    release.add_argument("--source", required=True, help="Frozen candidate Python file")
    release.add_argument("--image", required=True)
    release.add_argument("--split", choices=("dev", "test", "adversarial", "safety"), default="test")
    release.add_argument("--release-check", action="store_true")
    release.add_argument("--approve-execution", action="store_true")


def dispatch(args, store) -> dict:
    if not args.approve_execution:
        raise VerificationError("Executing model-generated code requires --approve-execution")
    if args.command == "repair-code":
        if not args.allow_live:
            raise VerificationError("Real coding agent requires --allow-live")
        manifest = store.get(args.agent_id)
        spec = AgentSpec.from_dict(manifest["spec"])
        if spec.domain != "software":
            raise VerificationError("Coding agent must have domain=software")
        if not 1 <= args.max_tasks <= 40:
            raise VerificationError("Invalid task budget")
        tasks = load_coding_tasks(args.dataset, split="dev")
        if not 1 <= len(tasks) <= args.max_tasks:
            raise VerificationError("No dev tasks or dev task count exceeds max-tasks")
        generate = real_code_generator(spec, allow_live=True)
        verified = lambda task, source: evaluate_code(task, source, image=args.image)
        candidates = []
        def save_best(task, attempt):
            # Candidate sources are kept in the local private agent registry,
            # never committed or promoted automatically.
            directory = store._agent(spec.id) / "coding_candidates"
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / (task.id + "-" + attempt.result.source_sha256[:12] + ".py")
            with tempfile.NamedTemporaryFile("w", dir=directory,
                                             encoding="utf-8", delete=False) as file:
                file.write(attempt.source)
                temp = file.name
            os.chmod(temp, 0o600)
            os.replace(temp, path)
            candidates.append({"task": task.id, "source": str(path),
                               "success": attempt.result.success,
                               "source_sha256": attempt.result.source_sha256})
        report = evaluate_repair_suite(tasks, generate, verified,
                                       max_attempts=args.max_attempts,
                                       max_tasks=args.max_tasks,
                                       on_best=save_best)
        report["candidate_files"] = candidates
        report["model"] = spec.model
        report["agent_id"] = spec.id
        report["provider"] = spec.provider
        report["image"] = args.image
        report["dataset_sha256"] = sha256(Path(args.dataset).read_bytes()).hexdigest()
        report["note"] = "Development-only repair; no automatic promotion or code push"
        path = store.save_report(spec.id, "coding-repair-dev", report)
        return {"report": str(path), "baseline_rate": report["baseline_rate"],
                "repaired_rate": report["repaired_rate"],
                "attempts": report["attempts"], "warning": report["warning"]}
    if args.command == "evaluate-code":
        if args.split == "test" and not args.release_check:
            raise VerificationError("Protected release evaluation requires --release-check")
        tasks = load_coding_tasks(args.dataset, split=args.split)
        if not tasks:
            raise VerificationError("No tasks for requested split")
        source = Path(args.source).read_text(encoding="utf-8")
        results = [evaluate_code(task, source, image=args.image) for task in tasks]
        solved = sum(result.success for result in results)
        return {"split": args.split, "count": len(results), "solved": solved,
                "rate": solved/len(results),
                "wilson95": wilson_interval(solved, len(results)),
                "source_sha256": sha256(source.encode()).hexdigest(),
                "dataset_sha256": sha256(Path(args.dataset).read_bytes()).hexdigest(),
                "results": [r.as_dict() for r in results],
                "warning": "Frozen source only; this does not improve on the release set"}
    raise VerificationError("Unknown coding command")
