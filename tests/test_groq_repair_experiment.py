"""Live Groq experiment security and fresh holdout regression tests (offline)."""
import json
import unittest
from pathlib import Path

from scripts.run_groq_repair_experiment import fresh_holdout, experiment
from self_improving_agent.code_verifier import load_coding_tasks

ROOT = Path(__file__).resolve().parents[1]


class FreshHoldoutTests(unittest.TestCase):
    def setUp(self):
        self.dev = load_coding_tasks(ROOT / "benchmarks" / "coding_dev.json", split="dev")

    def test_fresh_cases_are_reproducible_with_test_seed(self):
        first = fresh_holdout(self.dev, seed=123, per_task=12)
        second = fresh_holdout(self.dev, seed=123, per_task=12)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 8)
        self.assertEqual(sum(len(task.cases) for task in first), 96)
        self.assertTrue(all(t.split == "test" for t in first))
        for task in first:
            self.assertEqual(task.category, "software")
            original = next(t for t in self.dev if t.id == task.id)
            self.assertNotEqual(task.cases, original.cases)

    def test_seed_changes_unseen_test_values(self):
        left = fresh_holdout(self.dev, seed=101)
        right = fresh_holdout(self.dev, seed=102)
        self.assertTrue(any(a.cases != b.cases for a, b in zip(left, right)))

    def test_rejects_invalid_task_set_and_case_budget(self):
        with self.assertRaises(ValueError):
            fresh_holdout(self.dev[:1], seed=0)
        with self.assertRaises(ValueError):
            fresh_holdout(self.dev, seed=0, per_task=100)

    def test_no_groq_secret_fails_before_running_code(self):
        from unittest.mock import patch
        with patch.dict("os.environ", {}, clear=True):
            with self.assertRaisesRegex(ValueError, "Missing configured"):
                experiment(
                    spec_path=ROOT / "agents" / "examples" / "live-coding.json",
                    dataset=ROOT / "benchmarks" / "coding_dev.json",
                    image="unavailable")

    def test_no_non_groq_endpoint(self):
        from unittest.mock import patch
        with patch.dict("os.environ", {
            "LLM_API_KEY": "nonempty",
            "LLM_BASE_URL": "https://example.com/v1",
        }, clear=True):
            with self.assertRaisesRegex(ValueError, "official Groq"):
                experiment(
                    spec_path=ROOT / "agents" / "examples" / "live-coding.json",
                    dataset=ROOT / "benchmarks" / "coding_dev.json",
                    image="unavailable")


if __name__ == "__main__":
    unittest.main()
