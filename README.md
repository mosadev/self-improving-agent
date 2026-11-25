# Self-improving agent benchmark (experimental)

## GitHub feature development agents (human-gated MVP)

The new [development team workflow](docs/development-team.md) provides
three model-driven roles: **feature planner → scoped implementer → advisory PR reviewer**.
It can turn a GitHub issue into an approved plan, bounded source-file edits in an
isolated worktree, a draft PR, and review findings. It requires explicit approval
for writes/publishing and never merges a PR automatically. GitHub CLI and a
configured live model are required; see the guide for commands and limitations.

## Automated private coding benchmark (opt-in)

[Private benchmark setup and security model](docs/private-coding-benchmark.md) describes how to connect a **separately curated, private, pinned** coding task suite to a weekly or manually dispatched Groq evaluation. The workflow publishes paired baseline/repair scores without uploading hidden answers. It remains disabled until `PRIVATE_BENCHMARK_ENABLED=true` and the private repository credentials are configured; no independently curated private dataset has been connected here yet.

## P0–P2: executable coding evaluation and repair (draft PR #5)

An initial **execution-feedback coding agent** can generate functions, run
independent test cases inside restricted Docker, receive failure summaries
and attempt bounded repairs without giving the generator expected answers.
A public eight-task development benchmark has 24 executable cases. Private
release oracles must be supplied separately; no automatic repository writes
or merges occur.

```bash
python -m pip install -e .
agent-factory validate agents/examples/live-coding.json
agent-factory create agents/examples/live-coding.json
# Set LLM_BASE_URL / LLM_API_KEY, use a real local Docker image digest.
agent-factory repair-code coding-repair-agent --dataset benchmarks/coding_dev.json \
  --image 'python@sha256:<real-digest>' --allow-live --approve-execution
```

See [P0–P2 documentation](docs/p0-p2-coding-feedback.md) and
[draft PR #5](https://github.com/mosadev/self-improving-agent/pull/5).
**CI's scripted repair demonstration is not proof of real-model learning.**

## Advanced CS329A research modules

Additional opt-in capabilities include `best-of-N`/`beam`/`UCT` verifier-guided search, bounded plan/act/observe and retry/replanning, genuine local LoRA SFT and group-relative policy-gradient training, local trained-adapter inference, a fail-closed digest-pinned Docker Python execution adapter, and an authenticated loopback HTTP API with a browser dashboard.

**Do not mistake the presence of these implementations for a production safety certification or empirical proof of improved LLM accuracy.** Heavy training and Docker integration require local runtime checks. For setup and limits, see [advanced implementation guide](docs/advanced-course.md), [plan.md](plan.md), and [merged PR #3](https://github.com/mosadev/self-improving-agent/pull/3).

```bash
agent-factory search engineering-checker --method beam --budget 12
agent-factory execute-plan --plan-file examples/advanced-plan.json
AGENT_FACTORY_TOKEN='your-own-strong-random-secret' agent-factory serve --port 8787
```

## Agent factory prototype

The original `main.py` benchmark remains available. The **opt-in agent factory** was introduced in merged PRs [#1](https://github.com/mosadev/self-improving-agent/pull/1) and [#2](https://github.com/mosadev/self-improving-agent/pull/2).

```bash
python -m pip install -e .
agent-factory create agents/examples/engineering.json
agent-factory run engineering-checker --task-file examples/multistep_task.json
agent-factory improve engineering-checker --dataset data/tasks.json
```

The factory supports local agent versions, allowlisted read-only tools, small multi-step calculation plans, typed traces, dev-only prompt search, manual promotion/rollback and opt-in verified-dev memory. **Mock outputs are not evidence of real AI accuracy.** Model calls require an explicit `--allow-live`; broad model-learning gains, robust long-horizon generalization and production-grade sandbox certification have **not been demonstrated**.

See [prototype usage and limitations](docs/waves-b-e.md) and [phased roadmap](plan.md) before enabling external model calls or training exports.

This repository contains a reproducible, five-domain Python harness with two prompt candidates, a dev-set selection step, and a held-out test report. The default GitHub Actions workflow is free of API keys and uses a **mock** provider. Mock scores are **not AI performance measurements**.

## Local tests
```bash
python -m unittest discover -s tests -v
python main.py improve --domain engineering --provider mock
```

## Optional real-model inference
Use an OpenAI-compatible **HTTPS** chat completions endpoint. Configure these environment variables locally, or use GitHub Actions secrets if creating a separate opt-in live evaluation workflow:
- `LLM_BASE_URL`: API root ending in `/v1` (without `/chat/completions`)
- `LLM_MODEL`: model identifier
- `LLM_API_KEY`: provider API key

Then run:
```bash
python main.py eval --domain engineering --split dev --provider openai-compatible
python main.py improve --domain engineering --provider openai-compatible
```

**Security:** Never commit API keys. The live provider may incur charges. This repository's scheduled GitHub Actions workflow never invokes it.

## Methodology and limitations
- Two fixed prompts are evaluated on the dev split. The higher-scoring candidate is selected, with ties favoring the baseline.
- The selected prompt is evaluated once on the test split; the test score is not used for selection.
- The task fixtures are small and keyword-based. They are not robust semantic verifiers. Training/dev/test examples are distinct but still too similar for defensible generalization claims.
- No model fine-tuning, weight updates, autonomous code modification, or guarantee of performance improvement is implemented.
- Expand task diversity, add domain-specific executable verifiers and source-grounded research evaluation, and establish statistical confidence before claiming self-improvement.

Workflow: [Agent benchmark](https://github.com/mosadev/self-improving-agent/actions/workflows/benchmark.yml).
