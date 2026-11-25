# PLAN — Self-Improving Agent Factory

Status: **PRs #1–#4 merged into main; P0–P2 executable coding evaluation/repair initial slice proposed in draft PR #5; protected heldout real-model learning and production certification remain outstanding**  
Repository: [mosadev/self-improving-agent](https://github.com/mosadev/self-improving-agent)  
Course basis: [Stanford CS329A — Self-Improving AI Agents (Autumn 2025)](https://cs329a.stanford.edu/)  
Local course-kit location supplied by the project owner: `~/Documents/courses/stanford_cs329a_local_course_kit/stanford_cs329a_local`

> **Scope and source note:** The roadmap maps to the publicly available official CS329A syllabus (lectures, readings, and homework themes). The downloaded files on the owner's computer were **not accessible** for direct inspection here. Before implementing course-specific homework details, compare them against the local materials. This is an engineering roadmap inspired by the course, **not** a claim that Stanford prescribes this exact architecture. Keep local course materials outside Git unless licensing and size permit inclusion.

## 1. Product goal

Evolve the current prompt-selection benchmark into an **Agent Factory** that generates domain-specific, reusable agents from declarative specifications; lets each agent learn from *verified* feedback by improving prompts, tools, workflows, memory, search strategies, and optionally trainable policies; and promotes new versions only after reproducible evaluations establish improvement.

**Target user journey:**
1. Define an agent in `agent.yaml`: objective, domain, tasks, models, tools, policies, budget, verifier, and success criteria.
2. Run `agent-factory create agent.yaml` to materialize a versioned agent and baseline.
3. Run `agent-factory evaluate <agent-id>` to evaluate on development tasks and report independent held-out scores.
4. Run `agent-factory improve <agent-id> --budget ...`: the system proposes candidate changes, executes them in isolation, checks correctness and safety, and selects only a validated improvement.
5. Run `agent-factory promote <agent-id> --candidate ...` to approve publication; `rollback` restores the last good version.
6. Inspect artifacts: task traces, rubric/verifier results, cost, latency, failure categories, model/provider versions, and reproducible manifests.

**Precise use of “self-improving”:** Initial versions improve *agent behavior/configuration*, not LLM weights. Train-time fine-tuning/RL is a separate, opt-in advanced track requiring data, compute, and safety evaluation. Automatic self-modifying production code is **not** part of the MVP.

## 2. Verified starting point and gaps

Existing repository:
- `main.py`: one-step LLM calls via an OpenAI-compatible API (currently Groq in live CI); two fixed prompt candidates (`baseline`, `structured`); evaluation and `improve` commands.
- `data/tasks.json`: train/dev/test task splits covering engineering, software, research, business, productivity; currently **75 engineering held-out cases**, including numerical engineering tasks.
- `verify()`: string/verdict and structured numerical final-answer scoring; not a universal correctness verifier.
- GitHub Actions: mock benchmark/unit tests and opt-in live Groq evaluation; result artifacts.
- Recent verified live run (2026-11-25): **74/75**, 98.67% on the engineering suite. A correct-looking final calculation with empty assistant content can still receive 0; finish reasons and token usage are not yet retained.

Missing: agent specification/factory, multi-step environment, tool registry, persistent memory, planner, critique/revision, automated strategy search, proper candidate lineage, robust leakage-resistant benchmarks, policy-gated autonomy, long-horizon evaluations, and train-time learning.

**Baseline preservation:** Do not rewrite everything at once. Keep `python main.py ...` and the existing CI functional until the replacement CLI has compatibility coverage.

## 3. Target architecture

```text
                  AgentSpec (domain, goals, policy, model, tools, budget)
                                        |
                                  Agent Factory
                                        |
                           Versioned Agent + Manifest
                                        |
                     +------------------+------------------+
                     |                                     |
                Task Runner                         Improvement Engine
          (plan → act → observe)         (analyze errors → propose changes)
                     |                                     |
             Model / Tools / Memory            Candidate Registry + Search
                     |                                     |
              Trace + Evidence --------------> Verifiers / Critic
                     |                                     |
                     +-------------- Evaluation ------------+
                                    dev / test / safety
                                           |
                            Promotion Gate + Human Approval
                                           |
                                  Version / Rollback
```

**Packages (proposed; subject to tests and review):**
```text
src/self_improving_agent/
  cli.py                     # create / run / evaluate / improve / inspect / promote / rollback
  specs.py                   # AgentSpec JSON schema/Pydantic validation
  factory.py                 # instantiate agent from config and starter templates
  models/                   # OpenAI-compatible backend, retries, accounting
  runtime/                  # execution state, planner, tool calls, budgets, guardrails
  tools/                    # typed registry, filesystem, search, calculator, Python sandbox
  memory/                   # bounded episodic memory, retrieval and provenance
  verifiers/                # deterministic, executable, rubric, optional model-judge
  evaluation/               # dataset loading, split rules, metrics, trace/score reports
  improvement/              # diagnosis, mutation, search, reflection, candidate selection
  registry/                 # versioned immutable specs, lineage, promotions, rollback
  training/                 # OPTIONAL offline SFT/preference/RL experiments
agents/examples/            # engineering, coding, research starter specs
benchmarks/                 # public dev + protected held-out + adversarial + safety
tests/                      # unit, integration, regression, property, smoke
docs/                       # design decisions, course mapping, operating guide
```

**Core contracts:** `AgentSpec`, `Task`, `Observation`, `Action`, `Trace`, `VerifierResult`, `Candidate`, `EvaluationReport`, `PromotionDecision`. Version these schemas and persist trace IDs, model ID, task hash, prompts, tool versions, randomness, cost, latency, and verifier confidence.

## 4. Phased roadmap mapped to CS329A

The lecture mappings below reference the **official syllabus topics**, not unverified claims about local lecture slide contents.

| Phase | Stanford topic | Deliverables | Exit criteria |
|---|---|---|---|
| **0 — Baseline and specification** | Agentic evaluations & long-horizon tasks (Nov 17) | Capture current scores, split manifests, test suite, installable package, `AgentSpec` schema, reproducibility settings, migration guide | Existing CLI and CI pass; two example specs validate; no secret leakage |
| **1 — Agent factory and tools** | Learning from feedback with tools/code (Oct 3); software engineering frameworks (Nov 3) | `create/run/inspect` CLI, isolated agent instances, typed tool interface, execution traces, local runner with caps | Two distinct generated agents solve multi-step tasks through safe tool calls; replayable traces |
| **2 — Robust verifiers and evaluation** | Robust Verification (Sep 29); Agentic Evaluations (Nov 17) | Deterministic executable graders, numerical/unit checks, rubric judges with calibration, failure taxonomy, contamination checks, adversarial and long-horizon suites | Benchmarks include pass/fail and edge cases, graded examples and verifier agreement tests; immutable holdout never used to optimize |
| **3 — Feedback and search at inference time** | Test-time Compute Scaling (Sep 26); Search & Deep Research (Oct 17) | Best-of-N, self-consistency, verifier-guided reranking, bounded tree/beam search, optional retrieval with sources | Accuracy/cost/latency curves; budget controls; improvement vs fixed baseline demonstrated on dev |
| **4 — Planning and memory** | Multi-step Reasoning/Planning (Oct 6); Augmenting Agents with Memory (Nov 7) | Plan–act–observe loop, task decomposition, replanning, bounded episodic memory, source-aware retrieval, memory deletion/TTL | Repeated long-horizon tasks, tool failure recovery, measurable gains without leakage |
| **5 — Autonomous improvement engine** | Open-Ended Evolution (Oct 13); learning from feedback (Oct 3) | Error clustering, prompt/tool/workflow mutation operators, candidate search, lineage, paired dev evaluation, promotion gate and rollback | `improve` proposes >=2 materially distinct candidates, selects by predeclared score, never silently alters deployed agent |
| **6 — Research/coding agent templates** | Search & Deep Research (Oct 17); software engineering frameworks (Nov 3) | Generated engineering, coding, and research agents; citations/provenance; sandboxed coding tests, static analysis, PR-only patch proposal | Each template has a task suite and grounded evidence; code agent cannot push/merge autonomously |
| **7 — Train-time scaling (optional)** | Train Time Scaling/Scaling RL (Oct 10); future research (Dec 5) | Verified trajectory collection, preference pairs, offline supervised fine-tuning prototype, optional RL in isolated experiments | Measured gains vs no-training baseline on **fresh** held-out tasks; budget/compute/reproducibility documented |
| **8 — Production quality and governance** | Cross-cutting course themes | API/UI, local/GitHub CI, agent registry, audit log, policy approvals, release process, observability, documentation | End-to-end factory demo: create → run → evaluate → improve → approve → promote → rollback |

**Implementation order:** phases 0–2 first (trustworthy substrate), 3–5 next (behavioral self-improvement), 6 for useful generated agents, and 7–8 when the earlier phases are stable. Every phase ships with tests and an example, rather than completing all architecture up front.

## 4A. Recommended phased delivery strategy (execution plan)

**Recommendation: deliver small vertical slices in separate reviewable PRs rather than building every course feature in one rewrite.** Prioritize a usable, testable agent factory before autonomy or training. Keep the existing Groq benchmark and `main.py` CLI running throughout. Do not merge a phase merely because mock scores increase.

| Delivery wave | Phase(s) | What users can do at the end | Gate before advancing |
|---|---|---|---|
| **Wave A: reproducible foundation** | **0** | Install package, validate versioned agent specs, inspect a baseline, run legacy commands | Clean install, representative specs validate, mock CI and live workflow remain compatible |
| **Wave B: usable agent factory** | **1–2** | Generate isolated agents, use allowlisted tools, run real tasks, inspect typed verification and traces | End-to-end demo with **two different agents**, deterministic tests, data split checks, tool safety tests |
| **Wave C: learning from feedback** | **3 and 5 (first slice)** | Search candidate prompts/plans on dev, compare to baseline, save proposals and explicitly approve promotion | Measurable improvement on predeclared dev cases, independent test remains untouched, rollback works |
| **Wave D: long-horizon capability** | **4 and 6** | Generate planning/memory-enabled engineering, coding, and research agents with bounded tools | Tool-recovery and long-horizon tasks pass; no unapproved repo writes or external side effects |
| **Wave E: advanced research** | **7, then 8** | Optionally train from verified trajectories; operate with registry, audit and monitoring | Fresh held-out results demonstrate value over simpler approaches; safety and cost gates remain green |

**Detailed implementation order and PR checkpoints:**
1. **PR-01 / Phase 0 (now):** `pyproject.toml`, installable package, validated agent-spec data contract, example specs, compatibility tests, baseline documentation. **No dynamic tools or autonomous changes yet.**
2. **PR-02 / Phase 1a:** `create`, `run`, `inspect` with immutable versioned manifests, minimal mock runner and safe calculator, explicit step/time limits.
3. **PR-03 / Phase 1b + Phase 2:** tool registry with capability permissions; typed traces; deterministic verifiers; dev/test separation; replay and negative security tests.
4. **PR-04 / Phase 3:** budgeted test-time search, self-consistency and reranking, with cost/accuracy reports and a replayable baseline.
5. **PR-05 / Phase 5:** failure-driven mutation search, agent candidate lineage, approval-only promotion, rollback; ensure the improvement loop never reads protected test tasks during candidate selection.
6. **PR-06 / Phase 4 + Phase 6:** bounded planner/memory and three agent templates; research grounding, sandboxed software tests, coding PR proposals (no auto merge).
7. **PR-07 / Phase 7–8:** optional SFT/preference/RL research, governance, observability and service/UI, after benchmarking the previous waves.

**Operating rules:** a PR must include a minimal runnable example, unit/integration tests, a risk/rollback note, and clear acceptance evidence. Review/approve each PR before merging. Feature flags gate remote API calls, code execution and training; mock-only CI is the default. Update this plan's status after each merged milestone, not after aspirational code is merely committed.

**What is intentionally excluded from PR-01:** autonomous agent generation/execution, planner, memory, self-modifying code, training and protected-holdout optimization. Those belong to later waves.

## 4B. Implementation checkpoint — 2026-11-25

**PR #1:** [Phase 0 foundation](https://github.com/mosadev/self-improving-agent/pull/1) is still open. **PR #2:** [Agent factory prototype](https://github.com/mosadev/self-improving-agent/pull/2) is stacked onto the Phase 0 branch, not merged into `main`. Merge them in order, only after CI/review.

**Prototype slices landed on PR #2 (subject to CI):**
- **Wave B:** create/run/inspect CLI, versioned JSON specs, calculator, read-only source search and static coding review, typed traces and independent numeric grading.
- **Wave C:** prompt-candidate search **only on dev**, failure reports, immutable revision lineage, explicit approval on promotion and rollback.
- **Wave D:** bounded sequential calculations with a previous-result dependency, opt-in verified development memory, research/coding templates.
- **Wave E:** local metrics (categories, finish reason, usage, latency), JSON report artifacts and opt-in verified development feedback export. **This is not LLM weight training.**

**Not implemented and not to be claimed complete:** general open-ended mutation or verifier-guided beam/MCTS, full long-horizon LLM planner, tool isolation by hardened containers, robust executable grading for software/research, trained memory/RL model, production API/dashboard, live-model generalization evidence for the new factory. These require separate PRs, realistic benchmarks and security review. Refer to [docs/waves-b-e.md](docs/waves-b-e.md) for commands and limitation matrix.

**Revised next PR sequence:** after reviewing PR #2, add (i) independently tested executable verifiers and better datasets; (ii) test-time search/planning and recovery loops; (iii) optional SFT/RL experiments with licensed datasets and compute; (iv) production isolation, policies and observability. Do **not** skip the gates simply because a proof-of-concept module exists.

## 4C. Advanced research implementation checkpoint (draft PR #3)

[PR #3: Advanced CS329A capabilities](https://github.com/mosadev/self-improving-agent/pull/3), stacked on PR #2. The [advanced setup and limitations](docs/advanced-course.md) describe the executable commands, security controls and required validation.

| Course-aligned topic | Added code / algorithm | Current evidence | Remaining gate |
|---|---|---|---|
| Test-time scaling | Best-of-N, beam search and UCT-style tree search, dev-only prompt mutator | Deterministic algorithm tests | Compare against baseline on new, immutable real-model tasks |
| Multi-step planning | Dependency ordering, tool observation checks, retries and replanning | Recovery and budget tests | Real long-horizon environment / dynamic planner evaluation |
| Train-time scaling | Local LoRA supervised cross-entropy and group-relative policy-gradient optimization (REINFORCE variant, not full GRPO) | Training-data validation and explicit opt-in tests | Run local checkpoint training, inspect gradient/adapters and quantify fresh held-out gains |
| Code execution safety | No-network, non-root, read-only, resource-limited digest-pinned Docker invocation; fail closed without Docker | Command-construction and failure tests | Actual daemon runtime test, image audit, VM-level isolation for hostile workloads |
| Product API/UI | Token-authenticated 127.0.0.1 HTTP service, create/list/run endpoints, safe static browser dashboard | Local HTTP auth/input tests | TLS, identity/tenancy, durable rate limiting, operational observability and security review |

**Do not equate code coverage with research reproduction or safe production deployment.** New model-training code performs real gradient updates when invoked with optional dependencies and local model weights, but the repository's standard CI deliberately does not train an LLM or pull gigabytes of model weights. Similarly, a Docker command unit test does not certify the host runtime sandbox. Treat the above as usable reference implementations that still require the named empirical/security gates.

**Merge sequencing:** review and merge PR #1 → PR #2 → PR #3; retarget stacked PRs to `main` after their bases merge, rerun all tests and review changes before any deployment.

## 4D. P0–P2 initial implementation checkpoint (draft PR #5)

[PR #5](https://github.com/mosadev/self-improving-agent/pull/5) begins the prioritized evaluation → execution-feedback → coding-agent vertical slice:

- **P0:** independent function-level executable oracle, strict task schema, 8 public coding development tasks / 24 test examples, Wilson confidence intervals, protected test evaluation separate from adaptive search.
- **P1:** bounded code proposal → isolated test → classified feedback → regeneration → best-candidate retention. Oracle answers are never included in generator messages.
- **P2:** opt-in real-model software agent, rootless-Docker test runner, privately stored reviewable candidate files, separate frozen-source release-check command; real Docker scripted smoke in CI.
- **Evidence:** ordinary CI and a Docker verifier smoke job are prerequisites for merge; passing scripted repair tests **does not demonstrate** live model improvement. See [docs/p0-p2-coding-feedback.md](docs/p0-p2-coding-feedback.md).
- **Next gates:** independently protected/oracle-resistant test services, multi-file code changes and repository PR proposals, HumanEval/SWE-style suites, real-model multiple-seed experiments and statistically meaningful held-out wins.

Keep `implementation_status.md` frozen at its pre-improvement commit. Merge PR #5 only after checks and review.

## 5. Improvement algorithm (proposed)

```python
def improve(agent, dev_tasks, budget, policy):
    baseline = evaluate(agent, dev_tasks)
    observations = categorize_failures(baseline.traces)
    candidates = propose_mutations(agent, observations, budget)
    results = []
    for candidate in candidates:
        if not policy.allows(candidate):
            continue
        report = evaluate_isolated(candidate, dev_tasks, budget=budget)
        if report.safety_pass and report.cost <= budget.max_cost:
            results.append((candidate, report))
    winner = select_with_statistical_guardrails(results, baseline)
    return proposal_for_human_review(winner)  # no automatic deployment
```

Mutation operators: prompt rewriting, examples, tool choice, retrieval strategy, memory policy, plan structure, decoding/search budget, verifier selection, and tool-chain ordering. Keep the candidate proposer separate from the objective verifier. Reject unsupported claims of improvement or reward-hacking tricks.

**Promotion rule:** Optimize on dev; lock candidate; evaluate *once* on protected test at release time; use separate regression/safety suite, paired uncertainty bounds and predeclared acceptance thresholds; record a decision; require approval for any external side effect, code change or live deployment. Do not repeatedly query held-out results to tune candidates.

## 6. Safety, cost, and scientific validity (non-negotiable)

- **Least privilege:** Tools have explicit capabilities; no unrestricted shell, network, repository writes, browser actions or secret access in generated agents by default.
- **Sandbox and approvals:** Execute generated code inside a resource-limited container (no network by default), allowlist paths/domains, and require human approval for destructive/irreversible actions. Code improvements ship as reviewable PRs, not self-merged commits.
- **Secrets:** Environment/secret store only; never put keys in datasets, traces, prompts or artifacts. Scrub outputs and store minimal credential metadata.
- **Prompt injection and tool output:** Treat retrieved documents, websites and tool output as untrusted input; isolate instructions from evidence.
- **Budgets:** Enforce maximum steps, time, tokens, API calls, rate and dollars; retries/backoff; cancellation; use deterministic mocks in routine CI and explicitly opt-in live tests.
- **Verification quality:** Prefer executable or independently derived ground truth; calibrate LLM judges; separate judge, proposer and task solver when practical; measure verifier false positives/negatives.
- **Statistical rigor:** Pre-register success metrics and task splits; report per-category accuracy, variance/confidence, cost and latency; use multiple seeds and fresh tasks. Current 75 engineering fixtures are useful regression cases but insufficient for universal agent claims.
- **No silent self-modification:** The runtime cannot rewrite its own policies, budgets, verifiers, hidden tests or approval logic.
- **Training governance:** Track datasets/licenses, consent, provenance, evaluation separation, rollback, model cards and compute. Train-time RL is not required to claim behavior-level self-improvement.

## 7. Data and evaluation strategy

- Support JSONL/task registry with `task_id`, `domain`, `difficulty`, `split`, `tools_allowed`, `expected`, `verifier`, `seed`, `source`.
- Treat **train**, **dev**, **protected test**, **adversarial** and **safety** as separate cohorts. Keep protected tests inaccessible to candidate generation and agent memory.
- Create >1 example per category and multiple domain templates; test unseen parameterizations and distribution shifts rather than memorized phrasing.
- Metrics: exact functional success, verifier precision/recall, long-horizon completion, tool-call correctness, constraint violations, $/successful task, tokens, runtime, confidence intervals, and improvement reproducibility.
- Log complete non-sensitive failure traces for debugging, including provider finish_reason and usage. Empty model outputs are explicitly tracked as generation failures.
- Track `baseline → candidate → promoted` lineage and compare using paired tasks; hold a protected final set for release decisions only.

## 8. Milestones and deliverable acceptance

- **M0: Foundation:** `pip install -e .`; spec schema; maintain existing `main.py`; clean tests; reproducible benchmark snapshot.
- **M1: First generated agent:** YAML → runnable engineering agent, safe calculator and verifier; trace export.
- **M2: Rigorous evaluation:** typed grading, independent ground truth, >2 dev cases, immutable protected tests, error diagnostics.
- **M3: Real self-improvement loop:** automated candidate proposal/ranking, baseline comparisons, budget enforcement, manual promotion/rollback.
- **M4: Advanced agent:** plan + tools + memory + search; coding/research agent templates and source-grounded output.
- **M5: Optional learning experiment:** offline feedback dataset, baseline vs SFT/RL experiment, reproducible report.

**Definition of done for MVP (M0–M3):** From a clean checkout, a user can create two different agents, run each, collect non-sensitive traces, improve a candidate through a bounded dev-only search, inspect the measurable outcome, and explicitly approve a reversible promotion; normal CI remains green.

## 9. Decisions to document before coding

1. **Scope:** Python-only first; CLI first, API/dashboard later.
2. **Model providers:** retain Groq/OpenAI-compatible adapter; use an abstraction allowing later local models.
3. **Storage:** filesystem + SQLite initially, rather than hosted services.
4. **Orchestration:** minimal in-house typed execution graph before adopting an external agent framework.
5. **Memory:** local opt-in memory with provenance and deletion, not unlimited agent self-rewriting.
6. **Training:** experimental track only after verifier quality and datasets are established.
7. **Deployment:** `main` protected by review where available; autonomous execution is sandboxed; human controls promotion.
8. **Course materials:** local kit used as a study/reference input, not automatically copied into the repo or sent to LLM providers.

Record any changed decisions as short ADRs in `docs/adr/`.

## 10. First implementation PR breakdown

1. **PR-01:** package skeleton (`pyproject.toml`, `src/`, test migration, compatibility wrapper) and reproducible baseline.
2. **PR-02:** `AgentSpec` schema + validation + sample engineering/coding/research agent YAMLs.
3. **PR-03:** model/tool interfaces + sandboxed calculator and deterministic trace recorder.
4. **PR-04:** evaluator split registry + executable verification + immutable reporting + adversarial tests.
5. **PR-05:** bounded candidate mutations and dev-only search + promotion/rollback registry.
6. **PR-06:** multi-step planner, memory, retrieval, and tool-use long-horizon tests.
7. **PR-07:** optional advanced research/learning experiments, guarded behind explicit flags.

Use a new feature branch/PR for each stage, and do not merge without its acceptance tests.

## 11. Course-to-feature traceability and references

Official CS329A syllabus: https://cs329a.stanford.edu/  
Course playlist supplied by owner: https://www.youtube.com/playlist?list=PLangBM27OtEA  
Official Stanford GitHub organization: https://github.com/stanford-cs329a

| Official lecture theme | Proposed project module |
|---|---|
| Test-time Compute Scaling | `improvement/search`, inference budget, reranking |
| Robust Verification | `verifiers/`, calibration, independent graders |
| Learning from feedback with tools/code | `runtime/`, `tools/`, feedback loop |
| Multi-step Reasoning/Planning | `runtime/planner`, plan–act–observe |
| Train Time Scaling/Scaling RL | `training/` (opt-in research only) |
| Open-Ended Evolution of Self-Improving Agents | `factory.py`, mutation/search, candidate registry |
| Self improvement with Search & Deep Research Agents | retrieval, source provenance, research template |
| Agentic Frameworks for Software Engineering | coding agent, sandbox, code test/PR workflow |
| Augmenting Agents with Memory | `memory/`, retrieval lifecycle |
| Agentic Evaluations & Long-Horizon Tasks | `evaluation/`, long-horizon suite |

**Current action:** Implement PR-01 on a feature branch and open a reviewable pull request. Compare local course homework materials before claiming assignment-level coverage.
