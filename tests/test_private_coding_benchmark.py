"""Private external benchmark contracts, provenance, leakage and paired grading."""
from __future__ import annotations

import ast
from hashlib import sha256
import json
from pathlib import Path
import re
import tempfile
import unittest

from self_improving_agent.code_verifier import VerificationError
from self_improving_agent.sandbox import SandboxResult
from scripts.benchmark_private_coding import (
    validate_private_files, validate_suites, run_benchmark,
)

ROOT = Path(__file__).resolve().parents[1]


def sample_dataset(path: Path, *, count: int = 12):
    dev, test = [], []
    for number in range(count):
        task_id = f"external-task-{number:03d}"
        prompt = f"Implement sum_pair_{number}(a, b), adding two integers with sign handling."
        fn = f"sum_pair_{number}"
        common = {"id": task_id, "prompt": prompt,
                  "entrypoint": fn, "category": "software"}
        dev.append({**common, "split": "dev", "cases": [
            {"args": [1, number+1], "kwargs": {}, "expected": number+2},
            {"args": [-1, number+1], "kwargs": {}, "expected": number},
        ]})
        test.append({**common, "split": "test", "cases": [
            {"args": [a, number+1], "kwargs": {}, "expected": a+number+1}
            for a in (-12, 2, 34, 1001, -300)
        ]})
    dev_file, holdout_file, manifest_file = (
        path / "dev.json", path / "holdout.json", path / "manifest.json"
    )
    dev_file.write_text(json.dumps(dev))
    holdout_file.write_text(json.dumps(test))
    manifest_file.write_text(json.dumps({
        "schema_version": 1, "dataset_id": "test-private-suite",
        "curator": "External fixture curator",
        "curation_method": "Unit test synthetic test fixture, not an independently curated benchmark",
        "license": "synthetic test data",
        "dev_sha256": sha256(dev_file.read_bytes()).hexdigest(),
        "holdout_sha256": sha256(holdout_file.read_bytes()).hexdigest(),
    }))
    return dev_file, holdout_file, manifest_file


def fake_sandbox(script):
    # Fake independent code interpreter, never executes candidate Python on host.
    marker = re.search(r"__CODE_VERIFIER_[a-f0-9]{32}__", script)
    if marker is None:
        raise AssertionError("Verifier nonce missing")
    line = next(line for line in script.splitlines()
                if line.startswith("_verify_cases = _verify_json.loads("))
    expression = line[len("_verify_cases = _verify_json.loads("):-1]
    inputs = json.loads(ast.literal_eval(expression))
    uses_sum = "return a + b" in script
    output = [{"value": a+b if uses_sum else a-b, "error": None}
              for item in inputs
              for a, b in [item["args"]]]
    return SandboxResult(0, marker.group() + json.dumps(output) + "\n",
                         "", False)


class PrivateBenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.dev, self.test, self.manifest = sample_dataset(self.root)

    def test_curator_provenance_and_disjoint_examples(self):
        summary = validate_private_files(self.manifest, self.dev, self.test)
        self.assertTrue(summary["validated"])
        self.assertEqual(summary["task_count"], 12)
        self.assertEqual(summary["release_case_count"], 60)

    def test_fails_on_data_tampering(self):
        raw = json.loads(self.test.read_text())
        raw[0]["cases"][0]["expected"] = 999
        self.test.write_text(json.dumps(raw))
        with self.assertRaisesRegex(VerificationError, "SHA-256 mismatch"):
            validate_private_files(self.manifest, self.dev, self.test)

    def test_fails_on_case_leakage(self):
        raw = json.loads(self.test.read_text())
        raw[0]["cases"][0] = json.loads(self.dev.read_text())[0]["cases"][0]
        self.test.write_text(json.dumps(raw))
        manifest = json.loads(self.manifest.read_text())
        manifest["holdout_sha256"] = sha256(self.test.read_bytes()).hexdigest()
        self.manifest.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(VerificationError, "overlap"):
            validate_private_files(self.manifest, self.dev, self.test)

    def test_rejects_public_coding_problem_reuse(self):
        public = json.loads((ROOT / "benchmarks" / "coding_dev.json").read_text())
        dev = json.loads(self.dev.read_text())
        release = json.loads(self.test.read_text())
        dev[0]["prompt"] = public[0]["prompt"]
        release[0]["prompt"] = public[0]["prompt"]
        self.dev.write_text(json.dumps(dev))
        self.test.write_text(json.dumps(release))
        manifest = json.loads(self.manifest.read_text())
        manifest["dev_sha256"] = sha256(self.dev.read_bytes()).hexdigest()
        manifest["holdout_sha256"] = sha256(self.test.read_bytes()).hexdigest()
        self.manifest.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(VerificationError, "repeats a public"):
            validate_private_files(self.manifest, self.dev, self.test)

    def test_no_less_than_twelve_tasks(self):
        dev, release, _ = sample_dataset(self.root, count=3)
        from self_improving_agent.code_verifier import load_coding_tasks
        with self.assertRaises(VerificationError):
            validate_suites(load_coding_tasks(dev, split="dev"),
                            load_coding_tasks(release, split="test"))

    def test_real_runner_logic_freezes_candidates_before_holdout(self):
        messages = []
        def provider(spec, prompt, system):
            messages.append(prompt)
            previous = "PREVIOUS CODE:" in prompt
            fn = re.search(r"Implement (sum_pair_[0-9]+)", prompt).group(1)
            return (f"def {fn}(a,b):\n    return a + b" if previous else
                    f"def {fn}(a,b):\n    return a - b", "stop", {"total_tokens": 40})
        report = run_benchmark(
            dev_path=self.dev, holdout_path=self.test,
            manifest_path=self.manifest,
            spec_path=ROOT/"agents/examples/live-coding.json",
            image="fake-image", provider_call=provider,
            sandbox_call=fake_sandbox, max_attempts=2)
        self.assertEqual(report["tasks"], 12)
        self.assertEqual(report["release_cases"], 60)
        self.assertEqual(report["baseline_solved"], 0)
        self.assertEqual(report["repaired_solved"], 12)
        self.assertEqual(report["paired_wins"], 12)
        self.assertEqual(report["paired_losses"], 0)
        self.assertEqual(report["model_calls"], 24)
        # Test input values and expected outputs are not sent to provider.
        for message in messages:
            self.assertNotIn("1001", message)
            self.assertNotIn('"expected"', message)
        self.assertEqual(report["provider"], "test-double")
        self.assertTrue(report["provenance_is_self_attested"])


if __name__ == "__main__":
    unittest.main()
