# Advanced CS329A implementation (draft PR #3)

This is an **experimental reference implementation** of techniques described by the
[Stanford CS329A course overview](https://cs329a.stanford.edu/), not a literal
reproduction of all course assignments or a certified production system.
The author's local course files are not accessible from GitHub, so official
published syllabus themes were used. The implementation builds on draft
[PR #1](https://github.com/mosadev/self-improving-agent/pull/1)
and [PR #2](https://github.com/mosadev/self-improving-agent/pull/2).

## Install and verify

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
agent-factory --help
```

## 1. Test-time scaling and search

New `search.py` implements three bounded, verifier-scored strategies:
**best-of-N** sampling/selection, **beam search**, and **UCT-style tree search**.
Callbacks propose alternatives and verifiers score them. The tree variant
uses per-node verifier scores, *not learned value functions or deep rollouts*.
The `search` CLI performs prompt mutations on **development cases only**:

```bash
agent-factory create agents/examples/engineering.json
agent-factory search engineering-checker --dataset data/tasks.json --method best --budget 8
agent-factory search engineering-checker --dataset data/tasks.json --method beam --budget 12
agent-factory search engineering-checker --dataset data/tasks.json --method tree --budget 20
```

For real model experiments, create a separate spec with
`provider: openai-compatible` and an installed model; pass `--allow-live` and
set provider credentials via environment variables. Keep protected tests out
of search. No automatic promotion happens; a candidate needs independent
release verification and explicit owner approval.

## 2. Long-horizon planning and recovery

`planning.py` implements typed dependency-aware `PlanStep` objects,
plan validation, bounded action retries, a verifier hook, safe tool-output
observations, failure classification, replanning callbacks and checkpointable
JSON reports. An explicit plan can be executed using the allowlisted
calculator, read-only source lookup or static code inspection tools:

```bash
agent-factory execute-plan --plan-file examples/advanced-plan.json
```

This implements executable multi-step plans with recovery. **It does not**
prove state-of-the-art autonomous long-horizon agent performance or
open-ended goal decomposition. Tools remain bounded and caller-approved.

## 3. Real LoRA fine-tuning and group-relative RL

`model_training.py` performs **actual torch gradient updates** on a local
causal language model using PEFT LoRA adapters. This is *not* a mocked
training report. Two educational algorithms are supported:

- `sft`: teacher-forced next-token cross-entropy on independently
  verified development/train responses, masking instruction tokens.
- `grpo`: a compact group-relative **REINFORCE** objective that samples
  multiple completions per prompt, computes deterministic verifier rewards,
  subtracts their within-group mean baseline, and optimizes completion
  log-probabilities using backpropagation.

**Important:** The `grpo` option is an educational group-relative
policy-gradient variant, not full production GRPO/PPO with clipped policy
ratios, reference KL, distributed batching or importance corrections. No
claim of improved model accuracy is made until a new held-out experiment
succeeds. Sparse zero rewards may give no useful gradient signal.

Requires a downloaded locally available, trusted Transformers causal LM,
hardware appropriate to its size, and optional training dependencies.
Models load with `local_files_only=True` and
`trust_remote_code=False`, and outputs are saved as LoRA adapters.

```bash
python -m pip install -e '.[training]'

# Replace MODEL_PATH with an already downloaded local Transformers model.
agent-factory train-model --method sft --model-path /path/to/local/model \
  --dataset examples/sft-train.jsonl --output private/adapters/sft-v1 \
  --steps 20 --approve

agent-factory train-model --method grpo --model-path /path/to/local/model \
  --dataset examples/grpo-train.jsonl --output private/adapters/grpo-v1 \
  --steps 20 --group-size 4 --approve
```

The JSONL dataset must use `"split": "train"` or `"dev"`. For SFT:
`instruction`, `verified_response`, and `verified: true`. For
group-relative RL: `instruction` and independent `expected_text`, or
`expected_number`, `expected_unit`, `abs_tolerance`. Protected
`test` examples are rejected. Training never uses credentials or
reaches a remote API. No GPU benchmark or model-quality evaluation was
executed in CI.

Do not treat an exported `verified: true` flag as proof of independent
verification unless dataset provenance is checked. A verified-data export
can be produced via the existing `export-feedback` command. The user
remains responsible for training dataset licenses, privacy and quality.

### Use a trained adapter in an agent

After training, create a new agent specification with
`"provider": "local-transformers"`, `"model": "/absolute/path/to/local/base-model"`,
and `"adapter_path": "/absolute/path/to/adapter"`. The runtime uses
`local_files_only=True` and refuses to load remote Python model code.
Run `agent-factory create your-agent.json` followed by
`agent-factory evaluate <agent-id> --dataset ... --split dev --allow-live`.
The `--allow-live` flag also gates this local, compute-intensive inference.

**Model loader security:** only use trusted local checkpoints and adapters;
model serialization formats and third-party dependencies can have security
risks despite `trust_remote_code=False`. A separate, never-before-used
held-out suite is needed to establish whether a trained adapter improved
quality over the untrained baseline.

## 4. Restricted code execution

`sandbox.py` provides an **opt-in, fail-closed** Docker execution adapter:

```bash
# Use a pre-pulled, security-reviewed image pinned by an ACTUAL digest.
agent-factory sandbox-python --file example.py \
  --image 'python@sha256:<64-character-real-digest>' \
  --timeout 10 --approve
```

The container is launched with no network, read-only root filesystem,
a read-only source mount, non-root user, all capabilities dropped, no-new-
privileges, memory/CPU/PID/file limits, a noexec scratch tmpfs and a bounded
wall-time. If Docker is missing, the adapter **never** falls back to host
execution. Test doubles verify command construction, but the image/daemon
boundary is **not yet red-team tested**. Docker itself has a privileged
daemon model; for untrusted production execution use rootless Docker plus
VM/gVisor/Kata/microVM isolation, digest/signature validation, a seccomp/AppArmor
profile and expert review. This module alone must not be called a
production-grade sandbox.

## 5. Authenticated API and dashboard

A dependency-free API/dashboard is available **on loopback only**:

```bash
export AGENT_FACTORY_TOKEN='generate-a-random-secret-at-least-24-characters'
agent-factory serve --port 8787
# Browser: http://127.0.0.1:8787
```

Routes:
- `GET /health`: liveness status
- `GET /api/agents`: list local agent revisions
- `POST /api/agents`: create versioned agent from a v1 specification
- `GET /api/agents/{id}`: inspect agent
- `POST /api/agents/{id}/run`: execute an offline, mock-provider task

The API uses a constant-time bearer-token comparison, input-size and type
limits, browser security headers, no-store caching, no dynamic HTML from
user inputs and an explicit ban on remote/model execution through HTTP.
Requests do not log prompts or secrets.

**Not an internet production service:** HTTP is not TLS, there's no
multi-user tenancy, durable rate limiter, DB migrations, operational alerting
or independently audited authorization; network binding is intentionally
restricted to 127.0.0.1. Use a TLS-terminating, authenticated reverse proxy
and an audited service before considering external deployment.

## Coverage and acceptance evidence

| Component | Implemented | Verification status |
|---|---|---|
| Best-of-N, beam, UCT search | Yes | Deterministic regression tests |
| Dependency planning, retry, replanning | Yes | Deterministic regression tests |
| LoRA supervised fine-tuning | Trainable code | Dataset/opt-in tests; real checkpoint run required |
| Group-relative policy-gradient RL | Trainable code | Dataset/opt-in tests; real checkpoint run required |
| Docker restrictions | Fail-closed adapter | Command and failure tests; actual daemon isolation audit required |
| Authenticated local API and dashboard | Yes | HTTP auth, create/run and input validation tests |
| Live end-to-end quality improvement | Not verified | Run provider/model benchmark on fresh held-out tasks |
| Hosted production infrastructure | Not provided | Requires external TLS, identity, observability, hardening |

## Recommended release gates

1. Merge and verify PR #1, then PR #2, then PR #3 after review.
2. Test an actual pinned Docker image on an isolated development machine.
3. Run LoRA training on a small, trusted local model and record loss,
   hardware use, seed and adapter digest; verify checkpoint reload.
4. Evaluate SFT and RL policies against an immutable *fresh* benchmark
   and untreated baseline. Record confidence, cost, failure categories.
5. Perform threat modelling, dependency audits and network auth tests
   before any remotely accessible deployment.
