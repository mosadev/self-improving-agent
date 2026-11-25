# P0–P2: Executable Evaluation & Feedback-Driven Coding (initial slice)

This change implements an initial working vertical slice for priorities [P0–P2](../implementation_status.md) while leaving the **2026-11-25 baseline snapshot unchanged**.

**Scope:** A software task has a public objective and a separate oracle with independent inputs/expected outputs. A model generates code using the objective, and subsequent attempts receive only sanitized pass/fail summaries. **Only test arguments enter the sandbox; expected answers remain in the host-side evaluator.** Candidate code executes inside the existing restricted Docker adapter. The process is bounded, saves candidate files for human review and does not modify the repository automatically.

## New components

- `code_verifier.py`: strict typed task validation; independent test harness; fail-closed Docker execution; per-case verdicts; Wilson 95% uncertainty intervals. Does not execute untrusted code on the host.
- `code_agent.py`: task → code generation → independent test → feedback category → regenerate (up to `max_attempts`) → retain best candidate. Repeated candidate outputs terminate early.
- `coding_cli.py`: opt-in live model generation and isolated development repair; separately gated frozen release evaluation.
- `benchmarks/coding_dev.json`: 8 public development tasks, **24 independent executable cases**, covering arithmetic, strings and lists.
- `scripts/smoke_coding_verifier.py`: actual Docker smoke of incorrect then corrected code using 3 independent cases.
- `tests/test_coding_feedback.py`: unit tests for no test answers in generator prompts, validation, failed-sandbox behavior, repair feedback, repeated candidates, paired metrics and release gates.
- `.github/workflows/coding-verifier.yml`: pull-request CI smoke on ephemeral rootful GitHub runner, explicitly **not** a production rootless security certification.

## Setup

Install from the review branch and use the opt-in [`agents/examples/live-coding.json`](../agents/examples/live-coding.json) software agent; it uses an OpenAI-compatible provider and a configurable model ID. The older `coding.json` mock example is **not** accepted for real repair.

```bash
python -m pip install -e .
agent-factory create agents/examples/live-coding.json
```

Use trusted HTTPS endpoint credentials in the runtime environment, not in the agent spec:

```bash
export LLM_BASE_URL='https://your-compatible-provider.example/v1'
export LLM_API_KEY='FROM_A_SECRET_STORE'
export LLM_REQUEST_DELAY_SECONDS=2.2
```

A previously pulled Docker image must be pinned to a **real SHA-256 digest**, and the sandbox requires a working **rootless Docker daemon with cgroup limits**. No fallback to host Python is permitted.

```bash
agent-factory repair-code <your-agent-id> \
  --dataset benchmarks/coding_dev.json \
  --image 'python@sha256:<real-prepulled-digest>' \
  --max-tasks 8 --max-attempts 3 \
  --allow-live --approve-execution
```

The report is saved in `.agent-factory/coding-repair-agent/reports/coding-repair-dev.json`. Best candidate source files are stored privately in `.agent-factory/<agent-id>/coding_candidates/`; **review them before using them**. Passing the public development tests does not make a code candidate trustworthy or deployable.

### Frozen, external held-out evaluation

Keep test cases **outside this repository**, inaccessible to the candidate generator and candidate search. First freeze one source file. Then run independent release evaluation:

```bash
agent-factory evaluate-code \
  --dataset /protected/eval/coding_test.json \
  --source .agent-factory/<agent-id>/coding_candidates/<task-id>-<hash>.py \
  --image 'python@sha256:<real-prepulled-digest>' \
  --split test --release-check --approve-execution
```

This command **does not generate, repair or select code**. The private test data uses the same task schema as public dev data, but with `"split": "test"`. The verifier does not protect against malicious grader-tampering code that reflects upon its harness—trusted code review and stronger isolation are necessary for adversarial evaluations.

## Updated benchmark: eight-task Docker development suite

The `Agent benchmark` GitHub Actions workflow has two jobs:

1. The historical five-domain **mock** prompt-selection benchmark, kept unchanged for regression comparability.
2. A **separate scripted coding-development benchmark** using the eight tasks/24 test cases in `benchmarks/coding_dev.json` and the real restricted Docker execution verifier.

The coding benchmark uses explicitly hard-coded baseline/corrected function candidates in `scripts/benchmark_coding.py` to exercise the full feedback loop. It measures baseline and repaired solve rate, paired wins, Wilson 95% score intervals, attempt counts, runtime and per-task results. This is a reproducible **pipeline health check**, **not** a model intelligence, autonomous self-improvement or hidden-held-out benchmark.

Run in a reviewed rootless environment with an already pinned/prepulled image:

```bash
python scripts/benchmark_coding.py \
  --dataset benchmarks/coding_dev.json \
  --image 'python@sha256:<real-digest>' \
  --output results/coding_scripted_dev.json
```

The GitHub Actions workflow uses `--ci-rootful-docker` **only on its disposable runner**, records that exception and publishes `coding-scripted-benchmark` as a separate artifact. To measure an actual coding model, use `agent-factory repair-code` with a real provider and independently protected external test suite.

## Interpretation of results

Development-suite `baseline_rate` and `repaired_rate` measure task completion before/after bounded feedback on the **same tasks**; they are not a generalization estimate. Wilson intervals describe binomial uncertainty but not model-run variance. The report includes per-task candidate hashes, pass counts and a warning. No model run, Groq performance claim or autonomous self-improvement success is assumed from mocked test doubles.

For a credible improvement claim, run several independent model seeds on larger **fresh, private** code tasks; compare frozen baseline and repaired implementations using the same oracle, report paired wins/losses, generation cost/tokens, runtime and failure categories. Validate the original engineering, software, research, business and productivity tasks separately.

## Still required to complete P0–P2

1. Extend real executable verification to multi-file/repository tasks, mutation-based oracle robustness, multiple test suites, hidden test access control and source provenance.
2. Add feedback/error clustering across tasks, candidate mutation beyond code regeneration, experiment lineage and promotion gates linked to code artifacts.
3. Implement repository patch preparation, sandboxed project dependencies, separate test generation, HumanEval and SWE-style benchmarks, PR-only change proposals and failure rollback.
4. Run **live-model** repair experiments with a real rootless sandbox and protected heldout tasks; demonstrate statistically meaningful improvement.

**No changes to `implementation_status.md`:** that file is intentionally a frozen baseline for future comparisons.
