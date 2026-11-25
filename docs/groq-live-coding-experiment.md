# Real Groq coding-repair experiment

The live workflow is [Real Groq coding repair - fresh holdout](../.github/workflows/groq-coding-experiment.yml). It is **main-only** for credential protection; pull requests run offline tests instead. A push to main changing the experiment script or workflow triggers one real run if GitHub Actions secret `LLM_API_KEY` is configured. Runs incur API costs.

The experiment:

1. Loads the eight public development coding tasks (24 dev cases). Calls the configured Groq model, initially once per task, and retries failures up to three attempts based on anonymized per-case verdict counts.
2. Runs candidate code only in a no-network, restricted Docker container. Expected values stay in the host-side judge, never in model prompts or container source.
3. **Freezes** the initial solution and the development-selected repaired solution before creating any release data.
4. Uses cryptographic system entropy to create **96 fresh holdout cases** (12 per task) after freezing candidates. These inputs, answers and the random seed remain local to that single runner and are never sent to Groq. These are fresh cases for the **same eight publicly specified functions**, **not independently curated unseen tasks**.
5. Executes each frozen candidate on the same new inputs and reports matched task-level baseline/repaired solve rates, paired wins/losses, Wilson 95% intervals, model calls, token usage, per-task summaries and time.
6. Uploads only the summary JSON report; no hidden cases, generated source, prompts, seed or API credential are uploaded.

**Security limitation:** The GitHub Actions runner uses a rootful Docker daemon with an explicit CI-only waiver. Do not run this path on untrusted, persistent hosts. Production operation should use rootless Docker with working cgroups and stronger isolation.

**Scientific limitation:** A single run across eight public task descriptions (and runtime-hidden inputs) is a feasibility study, not independent third-party benchmark generalization or significant evidence of broad autonomous learning. Positive comparisons may also reflect selecting the highest-scoring dev candidate. To establish generalization use a separately curated and access-controlled private task suite, multiple model seeds and paired confidence analyses.

## Running

After an approved review merge to `main`, the workflow starts automatically on the matching changed paths. It can also be launched with GitHub's **Actions → Real Groq coding repair - fresh holdout → Run workflow** button.

The existing [Real AI evaluation (Groq)](../.github/workflows/groq-live.yml) uses the same Actions secret `LLM_API_KEY` and `LLM_BASE_URL=https://api.groq.com/openai/v1`. If the secret is missing or rejected, this workflow fails before claiming any model accuracy. Never commit keys.

Read results in the `groq-coding-live-fresh-holdout` artifact and the summary printed in the workflow logs. Do not compare its scores directly to the scripted 3/8→8/8 CI demo; the scripted result contains hand-written solutions.
