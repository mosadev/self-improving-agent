"""Verifier-guided development-only prompt search using multiple algorithms."""
from __future__ import annotations

from hashlib import sha256
from .engine import EngineError, evaluate, load_tasks
from .registry import AgentStore
from .search import SearchError, best_of_n, beam_search, tree_search
from .specs import AgentSpec


_MUTATIONS = (
    " Check calculations and units.",
    " Decompose the problem into independently verifiable steps.",
    " Cross-check the final result against the question constraints.",
    " State the result precisely and avoid unsupported assumptions.",
    " Use a concise plan before taking any action.",
    " Verify evidence and cite the supplied source IDs.",
)


def _expand(prompt: str) -> list[str]:
    # Avoid runaway context growth; deterministic and replayable mutation set.
    return [prompt + instruction for instruction in _MUTATIONS
            if instruction not in prompt and len(prompt) + len(instruction) <= 1600][:4]


def search_dev(store: AgentStore, agent_id: str, dataset: str, *,
               method: str = "beam", budget: int = 12,
               allow_live: bool = False, runner=None) -> dict:
    if method not in ("best", "beam", "tree") or not 2 <= budget <= 100:
        raise SearchError("Invalid method or candidate budget")
    manifest = store.get(agent_id)
    spec = AgentSpec.from_dict(manifest["spec"])
    tasks = load_tasks(dataset, split="dev", domain=spec.domain)
    if not tasks or any(t.get("split") != "dev" for t in tasks):
        raise EngineError("Search requires nonempty development-only tasks")
    baseline_prompt = manifest["prompt"]
    cache: dict[str, float] = {}

    def evaluate_prompt(prompt: str) -> float:
        if prompt not in cache:
            report = evaluate(spec, tasks, prompt=prompt, split="dev",
                              allow_live=allow_live, runner=runner, max_cases=100)
            cache[prompt] = report["score"]
        return cache[prompt]

    baseline = evaluate_prompt(baseline_prompt)
    if method == "best":
        prompts = [baseline_prompt] + _expand(baseline_prompt)
        result = best_of_n(prompts, evaluate_prompt, budget=budget)
    elif method == "beam":
        result = beam_search(baseline_prompt, _expand, evaluate_prompt,
                             width=3, depth=4, budget=budget)
    else:
        result = tree_search(baseline_prompt, _expand, evaluate_prompt,
                             iterations=min(budget-1, 50), max_depth=4, seed=7)
    proposed = result.best if result.score > baseline else None
    output = {
        "method": method, "baseline_score": baseline,
        "best_dev_score": result.score, "evaluations": result.evaluations,
        "unique_evaluations": len(cache), "candidate_scores": cache,
        "proposal": proposed,
        "warning": "Search used development cases ONLY. A new held-out release check and human review are required.",
    }
    if proposed is not None:
        output["proposed_revision"] = store.propose(
            agent_id, proposed, source="search-" + method)
    store.save_report(agent_id, "search-" + method, output)
    return output
