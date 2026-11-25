"""Budgeted test-time search: best-of-N, beam search and UCT tree search.

Pure algorithms work with arbitrary proposal/evaluation callbacks. They do not
themselves call models, mutate agents or read protected test data.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import inf, log, sqrt, isfinite
from random import Random
from typing import Callable, TypeVar

T = TypeVar("T")

class SearchError(ValueError):
    pass


@dataclass
class SearchResult:
    best: object
    score: float
    evaluations: int
    explored: list[dict] = field(default_factory=list)


def _score(evaluator: Callable[[T], float], candidate: T) -> float:
    score = float(evaluator(candidate))
    if not isfinite(score):
        raise SearchError("Verifier must return finite scores")
    return score


def best_of_n(candidates: list[T], evaluator: Callable[[T], float],
              *, budget: int = 8) -> SearchResult:
    if not 1 <= budget <= 1000 or not candidates:
        raise SearchError("Invalid evaluation budget or candidates")
    scores = []
    for candidate in candidates[:budget]:
        scores.append((candidate, _score(evaluator, candidate)))
    winner = max(range(len(scores)), key=lambda index: scores[index][1])
    return SearchResult(scores[winner][0], scores[winner][1], len(scores),
                        [{"index": i, "score": score} for i, (_, score) in enumerate(scores)])


def beam_search(initial: T, expand: Callable[[T], list[T]],
                evaluator: Callable[[T], float], *, width: int = 3,
                depth: int = 3, budget: int = 30) -> SearchResult:
    if not 1 <= width <= 20 or not 1 <= depth <= 20 or not 1 <= budget <= 1000:
        raise SearchError("Invalid beam-search limits")
    best, best_score = initial, _score(evaluator, initial)
    evaluations = 1
    frontier = [initial]
    history = [{"depth": 0, "score": best_score}]
    for level in range(1, depth + 1):
        scored: list[tuple[float, T]] = []
        for parent in frontier:
            children = expand(parent)
            if not isinstance(children, list):
                raise SearchError("Expand callback must return a list")
            for child in children:
                if evaluations >= budget:
                    break
                score = _score(evaluator, child)
                evaluations += 1
                scored.append((score, child))
                history.append({"depth": level, "score": score})
                if score > best_score:
                    best, best_score = child, score
            if evaluations >= budget:
                break
        if not scored or evaluations >= budget:
            break
        scored.sort(key=lambda item: item[0], reverse=True)
        frontier = [candidate for _, candidate in scored[:width]]
    return SearchResult(best, best_score, evaluations, history)


@dataclass
class _Node:
    value: object
    parent: "_Node | None" = None
    children: list["_Node"] = field(default_factory=list)
    untried: list = field(default_factory=list)
    visits: int = 0
    total: float = 0.0
    expanded: bool = False


def tree_search(initial: T, expand: Callable[[T], list[T]],
                evaluator: Callable[[T], float], *, iterations: int = 30,
                max_depth: int = 5, exploration: float = 1.414,
                seed: int = 0) -> SearchResult:
    """UCT-style tree search using terminal node score as the sampled reward.

    This is a lightweight MCTS variant without environment rollouts, intended
    for verifier-guided strategy exploration; it is not a trained world model.
    """
    if not 1 <= iterations <= 1000 or not 1 <= max_depth <= 20:
        raise SearchError("Invalid tree budget")
    if not 0 <= exploration <= 10:
        raise SearchError("Invalid exploration constant")
    rng = Random(seed)
    root = _Node(initial)
    best, best_score = initial, _score(evaluator, initial)
    history = [{"iteration": 0, "depth": 0, "score": best_score}]
    root.visits = 1
    root.total = best_score
    evaluations = 1
    for iteration in range(iterations):
        node = root
        depth = 0
        while depth < max_depth:
            if not node.expanded:
                items = expand(node.value)
                if not isinstance(items, list) or len(items) > 100:
                    raise SearchError("Expansion must return at most 100 children")
                node.untried = list(items)
                rng.shuffle(node.untried)
                node.expanded = True
            if node.untried:
                child = _Node(node.untried.pop(), parent=node)
                node.children.append(child)
                node = child
                depth += 1
                break
            if not node.children:
                break
            node = max(
                node.children,
                key=lambda child: (child.total / child.visits
                    + exploration * sqrt(log(max(2, node.visits)) / child.visits))
                if child.visits else inf,
            )
            depth += 1
        reward = _score(evaluator, node.value)
        evaluations += 1
        history.append({"iteration": iteration + 1, "depth": depth, "score": reward})
        if reward > best_score:
            best, best_score = node.value, reward
        while node is not None:
            node.visits += 1
            node.total += reward
            node = node.parent
    return SearchResult(best, best_score, evaluations, history)
