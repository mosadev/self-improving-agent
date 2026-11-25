# Feature development team — planner → implementer → reviewer

**Status:** Human-gated MVP. This adds an actual local-GitHub lifecycle to the
existing agent factory. It is not an unattended autonomous coding platform:
all model outputs, repository writes, CI and final merges need human oversight.

## Requirements

- Python 3.11+, Git, GitHub CLI (gh) authenticated to the target repo.
- Configured OpenAI-compatible model endpoint and credentials. Example for Groq:
  - LLM_BASE_URL=https://api.groq.com/openai/v1
  - LLM_API_KEY set through a trusted secret store (never in command arguments)
- An actual cloned Git repository, clean at the commit used for planning.
- The existing software agent spec at agents/examples/live-coding.json.

The orchestrated roles are implemented in src/self_improving_agent/dev_team.py:
one real model-driven planner, one strictly file-scoped implementer, and one
advisory reviewer; all call the existing provider adapter. These are separate
roles and distinct prompts, but not fine-tuned or independent foundation models.

## Usage

1. Create a GitHub issue describing a feature with acceptance criteria.
2. Run the planning role. The plan is written to a separate local directory.
   Inspect it and correct the issue if needed before proceeding.

    agent-factory dev-plan --repo /path/to/cloned-project --issue 42 \
      --output /tmp/issue-42-plan.json

3. After inspecting the plan, explicitly approve bounded local changes:

    agent-factory dev-implement --repo /path/to/cloned-project \
      --plan /tmp/issue-42-plan.json \
      --workspace /tmp/feature-issue-42 --approve

4. Inspect the generated patch before publication. To publish directly as
   a DRAFT PR instead, rerun step 3 in a fresh workspace with --publish
   at the first invocation; do not run both commands with the same worktree.

    agent-factory dev-implement --repo /path/to/cloned-project \
      --plan /tmp/issue-42-plan.json \
      --workspace /tmp/feature-issue-42 --approve --publish

5. After CI finishes, ask the review role to inspect the PR diff against the
   approved plan. Without --post-comment it prints JSON locally only.

    agent-factory dev-review --repo /path/to/cloned-project \
      --plan /tmp/issue-42-plan.json --pr 55 \
      > /tmp/pr-55-review.json

6. If the review requests changes, inspect the JSON and explicitly authorize
   a bounded revision (at most two corrections). The revision requires the
   review's head SHA to equal the current worktree commit.

    agent-factory dev-revise --repo /path/to/cloned-project \
      --workspace /tmp/feature-issue-42 \
      --plan /tmp/issue-42-plan.json \
      --review-report /tmp/pr-55-review.json \
      --approve --publish

7. Rerun CI and the reviewer against the new PR commit. A human decides final
   approval and merge. There is NO auto-merge, no GitHub review approval API
   call, and no default automatic comment posting.

## Built-in safety constraints

- Plan describes at most four relative .py/.json/.md/.txt/.toml files.
- The implementer reads and rewrites only planned files, rejects symlinks,
  traversal, workflow files, deploy files and other protected locations.
- A human must pass --approve. The source checkout must be clean and at the
  exact plan SHA. A new git worktree is created outside the source checkout.
- The implementer validates the entire change JSON and Python/JSON syntax
  before touching the worktree. It NEVER executes proposed source locally.
- --publish is separately opt-in and creates a DRAFT PR (not a merge).
- Reviewer analyzes the PR diff, risks and acceptance criteria, returning
  explicit blocking/warning findings. It does not certify CI as successful.
- Existing development-only coding repair and private release benchmark
  remain separate; model agents cannot read protected test oracles.

## Known limitations / next engineering milestone

- This implementation supports an explicitly approved correction loop after
  review, but NOT unattended multi-round orchestration or auto-fixes.
- It uses a bounded file snapshot and complete replacements, not arbitrary
  multi-file patch hunks or full source search/architecture understanding.
- Human operators need to verify generated tests in an isolated CI environment.
  Never run untrusted generated project code on a privileged host.
- Commit/push/pr failure recovery, GitHub permissions hardening, idempotency
  and approval audit trails require additional development before unattended use.
- It does not yet fetch and validate CI statuses. A verdict indicating no
  blocking findings is NOT an independent security or test approval.
- Next: explicit bounded fix/re-review loop, source-repo-aware testing in
  sandboxed CI, PR comment provenance, approval state machine, and systematic
  measurement of issue-to-accepted-PR success and regression rates.

The original implementation_status.md and post-PR7 snapshot are preserved
unaltered to support historical comparisons.
