# Groq coding repair — live experiment #1

**Run date:** 2026-11-25  
**GitHub Actions:** [#45683580318](https://github.com/mosadev/self-improving-agent/actions/runs/45683580318) — **successful**  
**Code revision:** [`1064ec9eff5edc1cb3ae60135ed43c91f1dec914`](https://github.com/mosadev/self-improving-agent/commit/1064ec9eff5edc1cb3ae60135ed43c91f1dec914)  
**Workflow:** `.github/workflows/groq-coding-experiment.yml`  
**Experiment implementation:** `scripts/run_groq_repair_experiment.py`  
**Model/provider:** `openai/gpt-oss-20b` via live Groq HTTPS API

## Observed results

| Measurement | Value |
|---|---:|
| Public development coding task descriptions | 8 |
| Newly generated holdout test inputs | 12 per task, 96 total |
| Frozen baseline solutions solving all hidden cases | 8 / 8 (100%) |
| Frozen dev-selected solutions solving all hidden cases | 8 / 8 (100%) |
| Paired improvements | **0** |
| Paired regressions | **0** |
| Total real Groq model calls | **8** |
| Prompt tokens | 1,238 |
| Completion tokens | 1,095 |
| Total tokens | **2,333** |
| Job conclusion | **success** |

## Protocol

The model received only the eight public development problem descriptions and feedback from the public development test cases. Generated Python was tested inside the restricted CI Docker runner with expected outputs checked by the host-side verifier. Since the first attempt solved each development task, the repair loop stopped immediately after one model call per task.

After those candidates were frozen, the runner generated independent random **test inputs** with fresh entropy for the same eight tasks and evaluated frozen baseline/repaired versions. The hidden input/answer pairs and random seed were not included in the model prompts, GitHub repository, uploaded report, or logs.

**No improvement occurred.** The experiment verifies that real-model code generation and the Docker grading pathway execute, but provides no evidence that test feedback improved Groq's behavior: every development task was already solved on the first try.

## Scientific limits

1. The tasks were **not unseen**: the eight problem statements and public development examples already exist in `benchmarks/coding_dev.json`. Only the **96 runtime-generated test inputs** were fresh and model-hidden.
2. The task descriptions and holdout generator are in the public repository. This is not a third-party curated, independently access-controlled private task suite.
3. A single 8-task run with one model and no errors to repair provides no statistically meaningful estimate of repair effectiveness.
4. GitHub's ephemeral CI runner explicitly used a **rootful Docker waiver**; it is not proof of production rootless sandbox isolation.
5. This is a coding-task feasibility test, **not** a completed P0–P2 evaluation or general autonomous improvement claim.

## Next experimental gate

Create a larger, **separately curated private benchmark of unseen coding task specifications** with an independent evaluator and explicit train/dev/test separation. Include tasks difficult enough to expose recoverable initial failures, use multiple random seeds, keep model generation and development feedback separate from the private release oracle, and report paired wins, losses, cost, time, and intervals. Freeze all candidate strategies before private release evaluation; never adapt using release-set results.

## Evidence

- [Live Groq workflow and artifact](https://github.com/mosadev/self-improving-agent/actions/runs/45683580318)
- [Experiment protocol](https://github.com/mosadev/self-improving-agent/blob/main/docs/groq-live-coding-experiment.md)
- [Pre-improvement implementation snapshot](https://github.com/mosadev/self-improving-agent/blob/main/implementation_status.md)
