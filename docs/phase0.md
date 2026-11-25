# Phase 0 — Foundation

This change is the **first implementation slice** of [plan.md](../plan.md), not a functioning self-improving agent factory.

## Installation and usage

```bash
python -m pip install -e .
agent-factory validate agents/examples/engineering.json
agent-factory inspect agents/examples/research.json
python -m unittest discover -s tests -v
python main.py improve --domain engineering --provider mock
```

Python 3.11+ required. Phase 0 deliberately uses the Python standard library and JSON AgentSpec files (JSON is a subset of YAML 1.2); parsing general YAML, dynamic agent creation, tools and execution are planned for Phase 1. Declaring `calculator` does **not** grant access or execute it. API keys are never fields of AgentSpec and must be injected at runtime by the future model adapter.

## Migration / compatibility

`main.py` and its original `eval`, `run`, and `improve` commands are not changed. The existing Groq workflow continues to call `main.py`. The package is installed before CI tests, so `tests/test_agent_specs.py` can import the new code.

## Baseline snapshot (historical; not a guarantee)

Engineering Groq held-out benchmark: **74/75 (98.67%)**, run [45637477672](https://github.com/mosadev/self-improving-agent/actions/runs/45637477672) on Nov 25 2026. That run uses the final-answer numeric verifier and verdict heuristic, not a general reasoner verifier.

## Phase 0 acceptance

- Package can be installed with `pip install -e .`.
- Two distinct AgentSpec files load and roundtrip via a stable public manifest.
- Unknown or credential-bearing keys, disallowed tools, and invalid budgets are rejected.
- Existing benchmark and Groq workflow remain compatible.
- No automatic model calls, code execution, memory persistence, or agent mutation.

## Rollback

Close PR without merging, or revert its commits. Existing `main.py`/benchmarks were deliberately left untouched.
