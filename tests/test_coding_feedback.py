"""P0-P2 regression coverage; never executes candidate Python on the host."""
from __future__ import annotations

import ast
from pathlib import Path
import json
import re
import tempfile
import unittest
from unittest.mock import patch

from self_improving_agent.code_verifier import (
    CodingTask, CodeResult, VerificationError, _harness, evaluate_code,
    load_coding_tasks, wilson_interval,
)
from self_improving_agent.code_agent import (
    repair_task, evaluate_repair_suite, _feedback, _extract_python,
)
from self_improving_agent.sandbox import SandboxResult, SandboxError
from self_improving_agent.cli import main as cli

ROOT = Path(__file__).resolve().parents[1]


def task(split="dev"):
    return CodingTask.parse({
        "id": "sample-add", "prompt": "Implement add_two(a, b) returning the integer sum.",
        "entrypoint": "add_two", "split": split, "category": "software",
        "cases": [
            {"args": [2,3], "kwargs": {}, "expected": 5},
            {"args": [-3,1], "kwargs": {}, "expected": -2},
            {"args": [0,0], "kwargs": {}, "expected": 0},
        ],
    })


def fake_sandbox(script):
    """A deterministic test-double. Does not run candidate or grade actual code."""
    marker = re.search(r"__CODE_VERIFIER_[0-9a-f]{32}__", script)
    if marker is None:
        raise AssertionError("Missing verifier envelope")
    good = "return a + b" in script
    values = [5, -2, 0] if good else [1, -4, 0]
    results = [{"value": value, "error": None} for value in values]
    return SandboxResult(0, marker.group(0) + json.dumps(results) + "\n", "", False)


class CodingVerificationTests(unittest.TestCase):
    def test_dataset_and_schema(self):
        tasks = load_coding_tasks(ROOT / "benchmarks/coding_dev.json", split="dev")
        self.assertEqual(len(tasks), 8)
        self.assertEqual(sum(len(t.cases) for t in tasks), 24)
        with self.assertRaises(VerificationError):
            CodingTask.parse({**task().__dict__, "split": "wrong", "cases": []})
        with self.assertRaises(VerificationError):
            load_coding_tasks(ROOT / "benchmarks/coding_dev.json", split="oops")

    def test_test_cases_do_not_appear_in_generator_interface(self):
        t = task()
        messages = []
        def generate(prompt, feedback, previous):
            messages.append((prompt, feedback, previous))
            return "def add_two(a,b):\n    return a+b"
        def verify(current, source):
            return CodeResult(current.id, 3, 3, True, "none", (), "a"*64)
        report = repair_task(t, generate, verify)
        self.assertTrue(report.solved)
        self.assertEqual(messages[0][0], t.prompt)
        self.assertNotIn(str(t.cases), str(messages))
        self.assertNotIn("expected", str(messages))

    def test_harness_python_parses_and_independent_cases(self):
        generated = _harness("def add_two(a,b):\n    return a+b\n", task(), "a"*32)
        ast.parse(generated)
        self.assertIn("_verify_cases", generated)
        self.assertNotIn("expected", generated)
        self.assertIn("'value': _verify_actual", generated)

    def test_correct_and_incorrect_candidates(self):
        good = evaluate_code(task(), "def add_two(a,b):\n    return a + b", image="ignored", runner=fake_sandbox)
        bad = evaluate_code(task(), "def add_two(a,b):\n    return a - b", image="ignored", runner=fake_sandbox)
        self.assertEqual(good.passed, 3)
        self.assertTrue(good.success)
        self.assertEqual(bad.passed, 1)
        self.assertFalse(bad.success)

    def test_malformed_and_failed_sandbox_are_not_success(self):
        def bogus(script):
            return SandboxResult(0, "PASS\n", "", False)
        result = evaluate_code(task(), "def add_two(a,b): return 1", image="x", runner=bogus)
        self.assertEqual(result.passed, 0)
        self.assertEqual(result.failure_type, "execution_error")
        def missing(script):
            raise SandboxError("Docker unavailable")
        with self.assertRaises(VerificationError):
            evaluate_code(task(), "def add_two(a,b): return 1", image="x", runner=missing)

    def test_wilson_intervals(self):
        self.assertEqual(wilson_interval(0,0), (0.0, 1.0))
        lo,hi = wilson_interval(3,4)
        self.assertLess(lo, .75)
        self.assertGreater(hi, .75)
        with self.assertRaises(VerificationError):
            wilson_interval(5,4)


class SelfRepairTests(unittest.TestCase):
    def test_execution_feedback_improves_verifiable_result(self):
        received = []
        def generator(prompt, feedback, previous):
            received.append((prompt,feedback,previous))
            return "def add_two(a,b):\n    return a - b" if previous is None else "def add_two(a,b):\n    return a + b"
        report = repair_task(task(), generator, lambda t,source:
                             evaluate_code(t,source,image="x",runner=fake_sandbox),
                             max_attempts=3)
        self.assertEqual(report.baseline_passed, 1)
        self.assertEqual(report.best_passed, 3)
        self.assertEqual(report.improvement, 2)
        self.assertTrue(report.solved)
        self.assertEqual(len(report.attempts), 2)
        self.assertIn("1/3", received[1][1])
        self.assertNotIn("expected", received[1][1])
        self.assertEqual(received[1][2].strip(), "def add_two(a,b):\n    return a - b")

    def test_rejects_test_split_for_adaptive_repair(self):
        with self.assertRaises(VerificationError):
            repair_task(task("test"), lambda *args: "def add_two(a,b): return a+b",
                        lambda *args: None)

    def test_no_infinite_duplicate_candidates(self):
        def generator(*args):
            return "```python\ndef add_two(a,b):\n    return a-b\n```"
        report = repair_task(task(), generator,
                             lambda t,s: evaluate_code(t,s,image="x",runner=fake_sandbox),
                             max_attempts=8)
        self.assertEqual(len(report.attempts), 1)
        self.assertFalse(report.solved)

    def test_evaluation_paired_rates_and_no_silent_test_selection(self):
        generator = lambda prompt,feedback,previous: (
            "def add_two(a,b): return a-b" if previous is None else
            "def add_two(a,b): return a + b")
        verifier = lambda t,s: evaluate_code(t,s,image="x",runner=fake_sandbox)
        report = evaluate_repair_suite([task(),CodingTask.parse({
            **{k:v for k,v in task().__dict__.items() if k != "cases"},
            "id":"second-task","cases":list(task().cases)})],
            generator, verifier)
        self.assertEqual(report["paired_wins"], 2)
        self.assertEqual(report["baseline_rate"],0)
        self.assertEqual(report["repaired_rate"],1)
        with self.assertRaises(VerificationError):
            evaluate_repair_suite([task("test")],generator,verifier)

    def test_cli_refuses_unapproved_execution(self):
        with patch("sys.stderr"):
            self.assertEqual(cli(["repair-code", "x", "--image","dummy"]), 2)
            self.assertEqual(cli(["evaluate-code", "--dataset","x",
                                  "--source","y","--image","dummy"]), 2)


if __name__ == "__main__":
    unittest.main()
