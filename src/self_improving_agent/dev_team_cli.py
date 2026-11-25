"""CLI for the human-gated planner / implementer / PR reviewer."""
from __future__ import annotations
import json
import os
from pathlib import Path
import tempfile

from .dev_team import plan_issue, implement, review_pr, revise, DevTeamError


def add_parsers(commands):
    plan = commands.add_parser("dev-plan", help="Plan a GitHub issue, with human approval required")
    plan.add_argument("--repo", required=True)
    plan.add_argument("--issue", type=int, required=True)
    plan.add_argument("--spec", default="agents/examples/live-coding.json")
    plan.add_argument("--output", required=True, help="New JSON plan file, outside the source tree")

    change = commands.add_parser("dev-implement", help="Apply an approved plan to a new Git worktree")
    change.add_argument("--repo", required=True)
    change.add_argument("--plan", required=True)
    change.add_argument("--spec", default="agents/examples/live-coding.json")
    change.add_argument("--workspace", required=True)
    change.add_argument("--approve", action="store_true")
    change.add_argument("--publish", action="store_true",
                        help="Push branch and open draft PR (requires --approve)")

    fix = commands.add_parser("dev-revise", help="Repair approved PR after reviewed blocking findings")
    fix.add_argument("--repo", required=True)
    fix.add_argument("--workspace", required=True)
    fix.add_argument("--plan", required=True)
    fix.add_argument("--review-report", required=True)
    fix.add_argument("--spec", default="agents/examples/live-coding.json")
    fix.add_argument("--approve", action="store_true")
    fix.add_argument("--publish", action="store_true", help="Push revision to existing PR branch")

    check = commands.add_parser("dev-review", help="Advisory GitHub PR review, never approves or merges")
    check.add_argument("--repo", required=True)
    check.add_argument("--pr", type=int, required=True)
    check.add_argument("--plan", required=True)
    check.add_argument("--spec", default="agents/examples/live-coding.json")
    check.add_argument("--post-comment", action="store_true",
                       help="Explicitly post review findings as a PR comment")


def dispatch(args) -> dict:
    repo = Path(args.repo).expanduser().resolve()
    spec = Path(args.spec).expanduser().resolve()
    if args.command == "dev-plan":
        result = plan_issue(repo, args.issue, spec)
        target = Path(args.output).expanduser().resolve()
        if target.exists() or target.is_relative_to(repo):
            raise DevTeamError("Plan output must be a new file outside source repository")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=target.parent,
                                         encoding="utf-8", delete=False) as temp:
            json.dump(result, temp, indent=2)
            temp.write("\n")
            temp_name = temp.name
        os.chmod(temp_name, 0o600)
        os.replace(temp_name, target)
        return {"plan_file": str(target), **result}
    if args.command == "dev-implement":
        return implement(repo, Path(args.plan), spec, Path(args.workspace),
                         approved=args.approve, publish=args.publish)
    if args.command == "dev-revise":
        return revise(repo, Path(args.workspace), Path(args.plan),
                      Path(args.review_report), spec,
                      approved=args.approve, publish=args.publish)
    if args.command == "dev-review":
        return review_pr(repo, args.pr, Path(args.plan), spec,
                         post_comment=args.post_comment)
    raise DevTeamError("Unsupported development team command")
