"""Agent factory Phase 0 CLI: validation and manifest inspection only."""
from __future__ import annotations

import argparse
import json
import sys

from .specs import SpecError, load_spec


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agent-factory")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("validate", "inspect"):
        sub = commands.add_parser(command)
        sub.add_argument("spec", help="Path to a version-1 JSON AgentSpec")
    args = parser.parse_args(argv)
    try:
        spec = load_spec(args.spec)
    except SpecError as exc:
        print(f"Invalid agent spec: {exc}", file=sys.stderr)
        return 2
    if args.command == "validate":
        print(f"VALID {spec.id} (AgentSpec v{spec.spec_version})")
    else:
        print(json.dumps(spec.manifest(), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
