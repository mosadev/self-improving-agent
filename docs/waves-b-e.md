# Agent Factory — Working Prototype (Waves B–E)

This document describes the **implemented, reviewed-prototype functionality** on the feature branch. It does not claim all Stanford CS329A research outcomes are replicated.

## Install

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
```

Legacy `python main.py ...` and its opt-in Groq evaluation remain unchanged. By default no network access or model API calls occur.

## Generated agent workflow

```bash
# Define an agent using a validated versioned JSON spec
agent-factory validate agents/examples/engineering.json

# Create a versioned local agent
agent-factory create agents/examples/engineering.json

# Run one tool-using task: output includes typed trace and final answer
agent-factory run engineering-checker --task-file examples/calculator_task.json

# Bounded two-step calculation: second expression depends on first
agent-factory run engineering-checker --task-file examples/multistep_task.json

# Inspect versioned agent manifest
agent-factory inspect engineering-checker

# Evaluate on a development dataset (mock: NOT evidence of LLM accuracy)
agent-factory evaluate engineering-checker --dataset data/tasks.json --split dev

# Propose, but do NOT automatically deploy, a revised prompt
agent-factory improve engineering-checker --dataset data/tasks.json

# Show current revision and history
agent-factory history engineering-checker
```

Local artifacts are written to `.agent-factory/`, which must remain outside version control. Set `--state-dir <directory>` **before** the subcommand to choose a different location. The output of `improve` includes `proposed_revision` **only if a candidate strictly beats the baseline on development data**; ties result in no proposal.

### Explicit approval and reversal

```bash
# One release-check per candidate revision, using an independent test dataset
agent-factory evaluate engineering-checker --revision <proposed_revision> \
  --dataset data/tasks.json --split test --release-check --allow-live

# After reviewing the candidate-specific test report:
agent-factory promote engineering-checker <proposed_revision> --approve \
  --reviewed-report .agent-factory/engineering-checker/reports/evaluate-test-<proposed_revision>.json
agent-factory rollback engineering-checker --approve
```

Neither changes the repository or model weights. Both update the local active prompt revision only. CLI promotion also requires a reviewed test report matching that candidate revision. **Human approval does not automatically mean the report proves a meaningful improvement**: verify accuracy, baseline, budget, security and safety before promotion. Protected test evaluation requires explicit `--release-check` acknowledgement; do not use that test set for candidate search.

### Model-driven plan–act–observe (experimental)

For an agent spec with `provider: openai-compatible` and a valid model identifier, the model can dynamically request an allowed tool. The runtime validates tool name, exact JSON arguments, and per-task `max_steps`/`max_calls`, sends the tool result back as evidence, and stops once a final answer is produced.

```bash
# Requires locally configured HTTPS LLM_BASE_URL / LLM_API_KEY.
# Task provides tool input but no secret. No network execution without --allow-live.
agent-factory act <agent-id> --task-file examples/calculator_task.json --allow-live

# Compare candidate agent strategies on dev with dynamic tool use:
agent-factory improve <agent-id> --dataset data/tasks.json \
  --allow-live --agent-loop --max-candidates 3

# Run a separate protected release check on the candidate:
agent-factory evaluate <agent-id> --revision <proposed_revision> \
  --dataset data/tasks.json --split test --release-check \
  --allow-live --agent-loop
```

This is a bounded LLM-directed **tool loop**, not open-ended plan generation, general recursive self-modification or autonomous repo editing. Real-provider cost and token limits depend on provider settings. CI uses test doubles and does not invoke remote models.

### Read-only research and coding tools

```bash
agent-factory create agents/examples/source-research.json
agent-factory run source-grounded-researcher --task-file examples/source_task.json
agent-factory create agents/examples/coding.json
agent-factory run python-code-reviewer --task-file examples/code_task.json
```

Research search ranks **only caller-supplied** texts and returns source IDs and untrusted excerpts. It does not download web pages or autonomously cite outside sources. Code review parses Python syntax and flags a few risky calls; it never executes submitted code and is **not** a full security audit or software engineering framework.

### Memory

Memory is opt-in, capacity-bounded and restricted to independently verified development-task results:

```bash
agent-factory remember engineering-checker --task-file examples/calculator_task.json --answer 'FINAL ANSWER: 12000 N' --approve
agent-factory run engineering-checker --task-file examples/calculator_task.json --remember-dev
agent-factory memory-clear engineering-checker --approve
```

Protected test tasks never read or write this memory. Saved memory may contain model responses, so do not save credentials or personal data.

### Live model

Use a configured OpenAI-compatible HTTPS endpoint with the same `LLM_BASE_URL` and `LLM_API_KEY` approach as the existing Groq workflow. Set provider `openai-compatible` and a real model ID in a **different agent spec**, then explicitly add `--allow-live` to run/evaluate/improve. Budget rate by setting `LLM_REQUEST_DELAY_SECONDS`; API usage may incur charges. Never put keys inside agent specs.

## Feedback / offline research track

`evaluate` produces a JSON report with scores, categories, finish reasons, usage, latency, traces and outputs. It is local to the agent's report directory. For research-only dataset collection, export successful, real-provider development answers:

```bash
agent-factory export-feedback engineering-checker \
  --report-file .agent-factory/engineering-checker/reports/evaluate-dev-<active_revision>.json \
  --dataset data/tasks.json \
  --output private/verified-dev.jsonl --approve
```

This export rejects mock reports, protected-test reports, unverified examples and examples with non-`stop` finish reasons. It stores data in an owner-readable file, **not** in the repo by default. Review consent, ownership and provider terms before any fine-tuning. **No actual LLM SFT/RL, GPU training, or weight updates are implemented.**

## Current feature matrix

| Course-aligned wave | Implemented now | Still required for comprehensive course coverage |
|---|---|---|
| **B — Agent factory/verification** | Spec validation, create/run, three agents, bounded tools, graded tasks, traces | Robust independent executable verifiers for all domains, hardened sandbox and data governance |
| **C — Feedback search** | Three bounded prompt candidates, dev-only selection, lineage, approval-only promotion, rollback | Open-ended mutations, statistical confidence, inference-time tree/beam search |
| **D — Planning/memory/templates** | Explicit multi-step arithmetic dependencies, opt-in verified dev memory, research source lookup, static code review | LLM-driven planning/replanning, long-horizon environments, persistent evidence retrieval, safe code sandbox |
| **E — Offline research/governance** | Structured metrics, finish reasons and usage, opt-in verified-dev export, local audit history | Real SFT/preference optimization/RL, model registry, hosted API/UI, production observability |

## Boundaries and limitations

- The calculator is a restricted arithmetic AST evaluator, **not Python code execution**; no general shell/network/file-write tools are available.
- Agent-generated content is never executed. All non-calculator sources are untrusted evidence.
- Task inputs and model outputs may be saved in reports. Treat local state and exported trajectories as sensitive.
- There is **no general YAML loader**; use JSON specs (which are YAML 1.2-compatible documents). Do not assume external YAML libraries are installed.
- The default mock provider returns deterministic simulated responses; **mock success is not LLM capability**.
- Improvement uses the development split only; a separate human-approved release evaluation must check protected tests without iterating based on them.
- The provided local Stanford course kit is on the user's computer, not mounted here. This roadmap is aligned with the official public syllabus, not verified against every local lecture, slide or homework solution.

## Remaining independent work packages

1. **Verifier quality:** generalized executable oracles, calibration, and statistical evaluation on fresh tasks.
2. **Test-time compute:** best-of-N, beam/MCTS variants, reasoning budget controls and paired cost/accuracy studies.
3. **Long-horizon runtime:** real plan-act-observe with tool feedback, dynamic replanning, contextual retrieval, failure recovery.
4. **Training research:** offline SFT/preference optimization and optional policy RL on permitted datasets with fresh held-outs.
5. **Deployment/governance:** hardened container execution, secrets vault, user approval UI, audit retention, hosted API, and operations.

Do not mark these packages complete before they have code, tests, real-model evidence, and a security review.
