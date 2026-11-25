import os, unittest
from unittest.mock import patch
from main import DOMAINS, PROMPTS, evaluate, improve, solve
class ImprovementTests(unittest.TestCase):
    def test_candidates(self): self.assertEqual(set(PROMPTS),{"baseline","structured"})
    def test_improve_all_domains(self):
        for domain in DOMAINS:
            result=improve(domain)
            self.assertIn(result["selected_prompt"],PROMPTS)
            self.assertEqual(len(result["test_cases"]),75 if domain == "engineering" else 1)
    def test_mock_reproducible(self): self.assertEqual(evaluate("engineering"),evaluate("engineering"))
    def test_missing_credentials(self):
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaises(ValueError): solve("test","openai-compatible")
    def test_unknown_prompt(self):
        with self.assertRaises(ValueError): solve("test",prompt="bad")
    def test_heldout_separate(self):
        result=improve("business")
        self.assertTrue(all(c["id"].endswith("-test") for c in result["test_cases"]))
