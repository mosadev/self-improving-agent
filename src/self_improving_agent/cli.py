"""CLI for the reviewed agent factory prototype."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

from .engine import EngineError, evaluate, execute, load_tasks, search_candidates
from .registry import AgentStore, StoreError
from .specs import AgentSpec, SpecError, load_spec
from .memory import EpisodicMemory

def _emit(obj):
    print(json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False))

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agent-factory")
    parser.add_argument("--state-dir", default=".agent-factory", help="Local agent state directory")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("validate", "inspect", "create"):
        sub = commands.add_parser(command)
        sub.add_argument("spec", help="Path to a v1 JSON AgentSpec, or ID for inspect")
    run = commands.add_parser("run")
    run.add_argument("agent_id")
    task_source = run.add_mutually_exclusive_group(required=True)
    task_source.add_argument("--input", help="Task text")
    task_source.add_argument("--task-file", help="JSON task with optional allowlisted tool request")
    run.add_argument("--expression", help="Optional calculator expression")
    run.add_argument("--unit", default="1", help="Calculator result unit")
    run.add_argument("--allow-live", action="store_true")
    run.add_argument("--remember-dev", action="store_true",
                     help="Only use existing verified dev memory, never write new entries")
    act = commands.add_parser("act")
    act.add_argument("agent_id")
    act.add_argument("--task-file", required=True)
    act.add_argument("--allow-live", action="store_true")
    for name in ("evaluate", "improve"):
        sub = commands.add_parser(name)
        sub.add_argument("agent_id")
        sub.add_argument("--dataset", default="data/tasks.json")
        sub.add_argument("--allow-live", action="store_true")
        sub.add_argument("--agent-loop", action="store_true",
                         help="Use bounded model-selected tools; requires --allow-live")
        if name == "evaluate":
            sub.add_argument("--split", choices=("dev", "test", "adversarial", "safety"), default="dev")
            sub.add_argument("--release-check", action="store_true",
                             help="Explicit acknowledgement for protected test evaluation")
            sub.add_argument("--max-cases", type=int, default=100)
            sub.add_argument("--revision", help="Evaluate an immutable candidate before promoting")
        else:
            sub.add_argument("--max-candidates", type=int, choices=(2, 3), default=3)
    training = commands.add_parser("export-feedback")
    training.add_argument("agent_id")
    training.add_argument("--report-file", required=True)
    training.add_argument("--dataset", required=True)
    training.add_argument("--output", required=True)
    training.add_argument("--approve", action="store_true")
    promote = commands.add_parser("promote")
    promote.add_argument("agent_id")
    promote.add_argument("revision")
    promote.add_argument("--approve", action="store_true")
    promote.add_argument("--reviewed-report", help="Human-reviewed candidate test report")
    rollback = commands.add_parser("rollback")
    rollback.add_argument("agent_id")
    rollback.add_argument("--approve", action="store_true")
    history = commands.add_parser("history")
    history.add_argument("agent_id")
    remember = commands.add_parser("remember")
    remember.add_argument("agent_id")
    remember.add_argument("--task-file", required=True)
    remember.add_argument("--answer", required=True)
    remember.add_argument("--approve", action="store_true")
    memory = commands.add_parser("memory-clear")
    memory.add_argument("agent_id")
    memory.add_argument("--approve", action="store_true")
    from .advanced_cli import add_parsers, dispatch
    add_parsers(commands)
    from .coding_cli import add_parsers as add_coding_parsers, dispatch as dispatch_coding
    add_coding_parsers(commands)
    from .dev_team_cli import add_parsers as add_dev_team_parsers, dispatch as dispatch_dev_team
    add_dev_team_parsers(commands)
    args = parser.parse_args(argv)
    store = AgentStore(args.state_dir)
    try:
        if args.command in ("dev-plan", "dev-implement", "dev-review", "dev-revise"):
            _emit(dispatch_dev_team(args))
            return 0
        if args.command in ("repair-code", "evaluate-code"):
            _emit(dispatch_coding(args, store))
            return 0
        if args.command in ("train-model", "sandbox-python", "serve", "search", "execute-plan"):
            outcome = dispatch(args, store)
            if outcome is not None:
                _emit(outcome)
            return 0
        if args.command in ("validate", "create") or (args.command == "inspect" and Path(args.spec).is_file()):
            spec = load_spec(args.spec)
            if args.command == "validate":
                print(f"VALID {spec.id} (AgentSpec v{spec.spec_version})")
            elif args.command == "create":
                revision = store.create(spec)
                _emit({"agent_id": spec.id, "active_revision": revision})
            else:
                _emit(spec.manifest())
            return 0
        if args.command == "inspect":
            _emit(store.get(args.spec))
            return 0
        if args.command == "export-feedback":
            from .training import export_verified_dev
            report = json.loads(Path(args.report_file).read_text())
            tasks = json.loads(Path(args.dataset).read_text())
            from .training import TrainingError
            try:
                _emit(export_verified_dev(report, tasks, args.output, approved=args.approve))
            except TrainingError as exc:
                raise EngineError(str(exc)) from None
            return 0
        if args.command == "promote":
            if not args.approve or not args.reviewed_report:
                raise StoreError("Promotion requires --approve and --reviewed-report")
            reviewed = json.loads(Path(args.reviewed_report).read_text())
            if (reviewed.get("split") != "test" or reviewed.get("revision") != args.revision
                    or reviewed.get("domain") != store.get(args.agent_id, args.revision)["spec"]["domain"]
                    or reviewed.get("count", 0) < 1):
                raise StoreError("Reviewed test report does not match candidate revision")
            # Human review is still essential: passing one test alone is not a safety proof.
            store.promote(args.agent_id, args.revision, approved=True)
            _emit(store.state(args.agent_id))
            return 0
        if args.command == "rollback":
            revision = store.rollback(args.agent_id, approved=args.approve)
            _emit({"active_revision": revision})
            return 0
        if args.command == "history":
            _emit(store.state(args.agent_id))
            return 0
        if args.command == "remember":
            from .engine import grade
            if not args.approve:
                raise StoreError("Memory writes require explicit --approve")
            task = json.loads(Path(args.task_file).read_text())
            if task.get("split") != "dev":
                raise EngineError("Only development tasks may be remembered")
            if task.get("domain") != AgentSpec.from_dict(store.get(args.agent_id)["spec"]).domain:
                raise EngineError("Task domain mismatch")
            verified = grade(args.answer, task) == 1.0
            if not verified:
                raise EngineError("Answer did not pass independent verification")
            EpisodicMemory(store._agent(args.agent_id) / "memory.json").remember(
                task["input"], args.answer, split="dev", verified=True)
            _emit({"remembered": task["id"], "verified": True})
            return 0
        if args.command == "memory-clear":
            if not args.approve:
                raise StoreError("Deleting memory requires explicit --approve")
            EpisodicMemory(store._agent(args.agent_id) / "memory.json").clear()
            _emit({"memory_cleared": args.agent_id})
            return 0
        requested_revision = args.revision if args.command == "evaluate" else None
        manifest = store.get(args.agent_id, requested_revision)
        spec = AgentSpec.from_dict(manifest["spec"])
        prompt = manifest["prompt"]
        if args.command == "act":
            from .agent_loop import act as run_loop
            task = json.loads(Path(args.task_file).read_text())
            _emit(run_loop(spec, task, prompt=prompt, allow_live=args.allow_live))
            return 0
        if args.command == "run":
            task = json.loads(Path(args.task_file).read_text()) if args.task_file else {"input": args.input}
            if args.expression is not None:
                task.update(calculator_expression=args.expression, expected_unit=args.unit)
            memory = EpisodicMemory(store._agent(args.agent_id) / "memory.json") if args.remember_dev else None
            result = execute(spec, task, prompt=prompt, allow_live=args.allow_live, memory=memory,
                             split="dev" if args.remember_dev else "run")
            _emit(result.as_dict())
            return 0
        if args.command == "evaluate":
            if args.split == "test" and not args.release_check:
                raise EngineError("Protected test evaluation requires --release-check")
            tasks = load_tasks(args.dataset, split=args.split, domain=spec.domain)
            report = evaluate(spec, tasks, prompt=prompt, split=args.split,
                              allow_live=args.allow_live, max_cases=args.max_cases,
                              agent_loop=args.agent_loop)
            report["revision"] = manifest["revision"]
            path = store.save_report(args.agent_id, "evaluate-" + args.split + "-" + manifest["revision"], report)
            _emit({"score": report["score"], "passed": report["passed"],
                   "count": report["count"], "report": str(path),
                   "warning": report["warning"]})
            return 0
        if args.command == "improve":
            tasks = load_tasks(args.dataset, split="dev", domain=spec.domain)
            result = search_candidates(spec, tasks, baseline_prompt=prompt,
                                       allow_live=args.allow_live,
                                       max_candidates=args.max_candidates,
                                       agent_loop=args.agent_loop)
            if result["proposal"] is not None:
                revision = store.propose(args.agent_id, result["proposal"]["prompt"],
                                         source="dev-only-search")
                result["proposed_revision"] = revision
            path = store.save_report(args.agent_id, "improvement-proposal", result)
            result["report"] = str(path)
            _emit(result)
            return 0
        raise EngineError("Unsupported command")
    except (SpecError, StoreError, EngineError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"agent-factory error: {exc}", file=sys.stderr)
        return 2

if __name__ == "__main__":
    raise SystemExit(main())
