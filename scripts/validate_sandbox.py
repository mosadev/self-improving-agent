"""Run real restricted Docker probes, print machine-readable evidence, fail on violations."""
from __future__ import annotations

import argparse
import json
from self_improving_agent.isolation_validation import run_probes
from self_improving_agent.sandbox import SandboxError

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", required=True)
    parser.add_argument("--ci-rootful-docker", action="store_true",
                        help="Testing ONLY: allow GitHub runner's privileged daemon")
    args = parser.parse_args()
    try:
        result = run_probes(image=args.image,
                            require_rootless=not args.ci_rootful_docker)
    except (SandboxError, OSError, ValueError) as exc:
        print(json.dumps({"status": "error", "type": type(exc).__name__,
                          "message": str(exc)}))
        return 2
    result["daemon_policy"] = "rootful-CI-ONLY" if args.ci_rootful_docker else "rootless-required"
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1

if __name__ == "__main__":
    raise SystemExit(main())
