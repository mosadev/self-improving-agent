"""Advanced CLI commands; imports training dependencies only with explicit approval."""
from __future__ import annotations

import json
from pathlib import Path


def add_parsers(commands) -> None:
    train = commands.add_parser("train-model", help="Locally train a LoRA adapter (SFT or group-relative RL)")
    train.add_argument("--method", choices=("sft", "grpo"), required=True)
    train.add_argument("--model-path", required=True)
    train.add_argument("--dataset", required=True)
    train.add_argument("--output", required=True)
    train.add_argument("--steps", type=int, default=20)
    train.add_argument("--learning-rate", type=float, default=0.0001)
    train.add_argument("--group-size", type=int, default=4)
    train.add_argument("--reward-mode", choices=("exact", "token_overlap"), default="exact")
    train.add_argument("--approve", action="store_true")
    code = commands.add_parser("sandbox-python", help="Execute untrusted Python only in a restricted Docker container")
    code.add_argument("--file", required=True)
    code.add_argument("--image", required=True, help="Local image pinned with @sha256:...")
    code.add_argument("--timeout", type=int, default=10)
    code.add_argument("--approve", action="store_true")
    serve = commands.add_parser("serve", help="Serve authenticated loopback HTTP API/dashboard")
    serve.add_argument("--port", type=int, default=8787)
    search = commands.add_parser("search", help="Verifier-guided prompt search on development tasks only")
    search.add_argument("agent_id")
    search.add_argument("--dataset", default="data/tasks.json")
    search.add_argument("--method", choices=("best", "beam", "tree"), default="beam")
    search.add_argument("--budget", type=int, default=12)
    search.add_argument("--allow-live", action="store_true")
    plan = commands.add_parser("execute-plan", help="Execute a JSON bounded tool plan with recovery")
    plan.add_argument("--plan-file", required=True)
    plan.add_argument("--max-steps", type=int, default=20)
    plan.add_argument("--max-actions", type=int, default=50)


def dispatch(args, store) -> dict | None:
    if args.command == "train-model":
        from .model_training import ModelTrainingError, TrainingConfig, train
        try:
            return train(TrainingConfig(
                method=args.method, model_path=args.model_path,
                dataset_path=args.dataset, output_dir=args.output,
                steps=args.steps, learning_rate=args.learning_rate,
                group_size=args.group_size, reward_mode=args.reward_mode), approved=args.approve)
        except ModelTrainingError as exc:
            raise ValueError(str(exc)) from None
    if args.command == "sandbox-python":
        from .sandbox import execute_python
        if not args.approve:
            raise ValueError("Sandbox execution requires explicit --approve")
        return execute_python(Path(args.file).read_text(),
                              image=args.image, timeout=args.timeout).__dict__
    if args.command == "serve":
        from .api import serve
        serve(state_dir=str(store.root), port=args.port)
        return {"server": "stopped"}
    if args.command == "search":
        from .strategy_search import search_dev
        return search_dev(store, args.agent_id, args.dataset, method=args.method,
                          budget=args.budget, allow_live=args.allow_live)
    if args.command == "execute-plan":
        from .planning import PlanStep, execute_plan
        from .runtime import calculator
        from .evidence import source_search, static_code_review
        payload = json.loads(Path(args.plan_file).read_text())
        if not isinstance(payload, list):
            raise ValueError("Plan JSON must be a list")
        steps = [PlanStep(
            id=row["id"], tool=row["tool"], arguments=row.get("arguments", {}),
            requires=tuple(row.get("requires", [])),
            retries=row.get("retries", 0)) for row in payload]
        def calc(params, previous):
            prev = previous.get(params.get("previous_step"))
            return calculator(params["expression"], previous=prev)
        tools = {
            "calculator": calc,
            "source_search": lambda params, previous: source_search(
                params["query"], params.get("sources", [])),
            "code_review": lambda params, previous: static_code_review(params["code"]),
        }
        return execute_plan(steps, tools, max_steps=args.max_steps,
                            max_actions=args.max_actions).as_dict()
    return None
