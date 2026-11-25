# Automating an independently curated private coding benchmark

**Status:** The integration is automated, but no externally curated private dataset is connected yet. This is not an independently certified benchmark until a separate trusted curator supplies and audits the private task set.

The existing Groq [feasibility run](https://github.com/mosadev/self-improving-agent/actions/runs/45683580318) scored 8/8 on eight public problem statements, with no opportunity to improve. This workflow instead takes **unseen task statements and independent unit-test oracles from a separate, private, pinned Git repository**.

## One-time setup (requires access to your GitHub account)

1. Arrange for a trusted **independent curator** or independent benchmark publisher to provide a legally usable private dataset. Prefer problems not already circulated to model training datasets. The curator should document task sources, licensing, similarity checks, difficulty and oracle construction. The integration alone cannot establish independence or absence of model contamination.
2. Store the suite in a **separate PRIVATE GitHub repository**, e.g. `mosadev/private-coding-evaluation`, with files `dev.json`, `holdout.json`, `manifest.json` at its root. Neither the task files nor their answers belong in `self-improving-agent` or GitHub Actions output.
3. Ask the curator to approve a **fixed commit SHA** after review. Do not use `main` or a mutable tag as the private benchmark reference.
4. In this agent repository's **Settings → Secrets and variables → Actions**, create:
   - Secret `PRIVATE_BENCHMARK_READ_TOKEN`: fine-grained GitHub token or GitHub App credential with **contents:read only on that private benchmark repository**. Do not reuse an organization-wide full-access token.
   - Secret `LLM_API_KEY`: your existing Groq key. If already configured for prior Groq Actions experiments, no change is needed.
   - Repository variable `PRIVATE_BENCHMARK_REPOSITORY`: `owner/private-repository`.
   - Repository variable `PRIVATE_BENCHMARK_SHA`: immutable 40-character Git commit SHA.
   - Repository variable `PRIVATE_BENCHMARK_ENABLED`: `true` **only after checking the above**.
5. Merge the reviewed benchmark workflow into `main`, then run **Actions → Private curated coding benchmark (Groq) → Run workflow**. When enabled, it also runs every **Monday at 05:00 UTC** (paid Groq calls). Set `PRIVATE_BENCHMARK_ENABLED=false` to disable scheduled and manually dispatched evaluation without deleting the workflow.

**Secrets must never be pasted into issue comments, PRs, repository files, or this chat.** GitHub Actions checkout persists neither the agent nor private-repository credentials in Git config. Only the summary report is uploaded, with 14-day artifact retention.

## Private dataset schema

Use two **separate JSON lists** containing **12–40 distinct task specifications**, each with a function name and JSON-serializable input/output oracles. Every task must have the same unique ID, prompt, entrypoint and category in both files. Only `split` and cases differ.

- `dev.json`: `split: "dev"`, **at least 2** independently checked cases per problem. This is task-specific execution feedback used to generate/repair candidates.
- `holdout.json`: `split: "test"`, **at least 5** sealed cases per problem. Case inputs must not overlap the dev cases. Release answers never enter the model prompt or the container; verification occurs on the host side.
- `manifest.json`: curator and provenance metadata, plus SHA-256 checksums pinning both files.

Each task follows this structural example (dummy demonstration only; do not use as the real benchmark):

```json
{
  "id": "example-long-task-001",
  "prompt": "Implement transform_items(items) according to independently reviewed requirements and edge cases.",
  "entrypoint": "transform_items",
  "category": "software",
  "split": "dev",
  "cases": [
    {"args": [[1,2,3]], "kwargs": {}, "expected": [3,2,1]},
    {"args": [[]], "kwargs": {}, "expected": []}
  ]
}
```

Its corresponding `holdout.json` record has **the same ID, prompt and function name**, `split: "test"`, and five or more *distinct* test inputs/expected outputs.

A manifest looks like:

```json
{
  "schema_version": 1,
  "dataset_id": "reviewed-private-suite-v1",
  "curator": "Independent curator name",
  "curation_method": "Independent authorship, manual oracle review and similarity screening",
  "license": "Explicit license or permission governing private evaluation",
  "dev_sha256": "<sha256 of exact dev.json bytes>",
  "holdout_sha256": "<sha256 of exact holdout.json bytes>"
}
```

Generate the SHA-256 hashes locally (e.g. `sha256sum dev.json holdout.json`), replace the placeholder strings, commit all three files to the private repository, and pin that commit. The hashes verify integrity; they **cannot prove that an owner is independent or that code tasks are uncontaminated**.

## Experiment protocol

The public workflow `.github/workflows/private-coding-benchmark.yml` runs only on trusted `main`, never on a pull request. It:

1. Refuses to run without the explicit enable flag, an immutable private SHA and a read-only private repo token.
2. Checks out the approved private dataset using the pinned SHA, validates its schema, provenance hashes, task pairing, and absence of dev/holdout input overlap **before any paid model calls**.
3. Sends **task descriptions and dev-feedback summaries** to Groq `openai/gpt-oss-20b`. The model necessarily sees the problem statements in order to solve them, so their confidentiality against the model provider is not guaranteed.
4. Tests each generated candidate in restricted Docker using **development cases only**, allows a maximum of three attempts per task, and freezes the baseline and best development candidate.
5. Only after freezing does the evaluator load the withheld **holdout cases**, grade both frozen candidates on identical release inputs and calculate paired wins/losses, solve rates, 95% Wilson score intervals, API calls, token usage and latency.
6. Publishes **a summary with task-ID hashes**, not the private dataset, expected values, generated code, detailed task statements, or access credentials.

**CI isolation caveat:** GitHub-hosted Docker is rootful; the workflow explicitly uses that **ephemeral CI-only exception**. The production runner defaults to rootless Docker and requires usable cgroups.

## Validation and interpretation

Run unit tests before enabling paid evaluation:

```bash
python -m pip install -e .
python -m unittest discover -s tests -p 'test_private_coding_benchmark.py' -v
```

The checker requires 12–40 paired tasks, split separation and a signed-off curator declaration. It does not automatically generate independent tasks or obtain a private suite. More difficult problems do **not** guarantee recoverable errors. Compare the current single-run metrics with repeated independent seeds and model baselines when making research claims; report zero/null improvement too.

Unlike the previous 8/8 public benchmark, **this evaluates the agent's repair procedure on novel private task statements**, but task-specific development feedback remains permitted and model prompts are disclosed to the model provider.
