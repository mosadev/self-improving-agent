"""End-to-end, safety and regression tests for the initial multi-wave implementation."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path
import json
import tempfile
import unittest

from self_improving_agent.cli import main as cli
from self_improving_agent.engine import EngineError, Result, evaluate, execute, search_candidates
from self_improving_agent.evidence import EvidenceError, source_search, static_code_review
from self_improving_agent.memory import EpisodicMemory, MemoryError
from self_improving_agent.registry import AgentStore, StoreError
from self_improving_agent.runtime import ToolError, calculator, run_tools
from self_improving_agent.specs import AgentSpec, load_spec

EXAMPLES = Path(__file__).resolve().parents[1] / "agents" / "examples"
TASKS = Path(__file__).resolve().parents[1] / "examples"

class FactoryIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = AgentStore(self.dir.name)
        self.eng = load_spec(EXAMPLES / "engineering.json")
        self.code = load_spec(EXAMPLES / "coding.json")
        self.research = load_spec(EXAMPLES / "source-research.json")

    def test_calculator_ast_is_not_python_execution(self):
        self.assertEqual(calculator("12*1000"), "1.2E+4")
        self.assertEqual(calculator("(1+2)*3"), "9")
        for expr in ("__import__('os').system('whoami')", "open('/etc/passwd')",
                     "[1,2][0]", "1/0", "2**100000", "a+1"):
            with self.subTest(expr=expr), self.assertRaises(ToolError):
                calculator(expr)

    def test_permissions_and_readonly_tools(self):
        data = json.loads((TASKS / "calculator_task.json").read_text())
        with self.assertRaises(ToolError):
            run_tools(self.code, data)
        result = execute(self.eng, data, prompt="Calculate and verify.")
        self.assertIn("12000", result.answer.replace("1.2E+4", "12000"))
        self.assertEqual(result.trace[1]["kind"], "calculator")
        research_task = json.loads((TASKS / "source_task.json").read_text())
        evidence = execute(self.research, research_task, prompt="Use evidence.")
        self.assertIn("course-notes", evidence.answer)
        with self.assertRaises(ToolError):
            run_tools(self.eng, research_task)
        code_task = json.loads((TASKS / "code_task.json").read_text())
        code_result = execute(self.code, code_task, prompt="Review without executing.")
        self.assertIn("syntax_ok", code_result.answer)
        self.assertTrue(static_code_review("eval('1+1')")["findings"])
        self.assertEqual(source_search("nothing matches", [{"id":"a", "text":"evidence"}]), [])

    def test_agent_registry_review_and_rollback(self):
        rev1 = self.store.create(self.eng)
        with self.assertRaises(StoreError):
            self.store.create(self.eng)
        rev2 = self.store.propose(self.eng.id, "Check all dimensions and units.", source="dev-only-search")
        self.assertNotEqual(rev1, rev2)
        self.assertEqual(self.store.get(self.eng.id)["revision"], rev1)
        with self.assertRaises(StoreError):
            self.store.promote(self.eng.id, rev2)
        self.store.promote(self.eng.id, rev2, approved=True)
        self.assertEqual(self.store.get(self.eng.id)["revision"], rev2)
        with self.assertRaises(StoreError):
            self.store.rollback(self.eng.id)
        self.assertEqual(self.store.rollback(self.eng.id, approved=True), rev1)
        with self.assertRaises(StoreError):
            self.store.get(self.eng.id, "../../secret")

    def test_independent_evaluation_and_mock_warning(self):
        task = json.loads((TASKS / "calculator_task.json").read_text())
        report = evaluate(self.eng, [task], prompt="Compute.", split="dev")
        self.assertEqual(report["score"], 1)
        self.assertEqual(report["count"], 1)
        self.assertIn("Mock", report["warning"])
        with self.assertRaises(EngineError):
            evaluate(self.eng, [task], prompt="No.", split="test")
        bad = {"id":"echo", "domain":self.eng.domain, "split":"dev",
               "input":"Answer expected 123", "must_contain":["123"]}
        mock_report = evaluate(self.eng, [bad], prompt="No.", split="dev")
        self.assertEqual(mock_report["score"], 0)

    def test_dev_only_prompt_search_and_no_silent_promotion(self):
        self.store.create(self.eng)
        task = {"id":"t", "domain":"engineering", "split":"dev", "input":"Return verified value",
                "expected_number":"12", "expected_unit":"N", "abs_tolerance":"0"}
        def runner(spec, task, prompt):
            answer = "FINAL ANSWER: 12 N" if "methodically" in prompt else "FINAL ANSWER: 0 N"
            return Result(answer, [], "stop", "test-double", 1, {})
        report = search_candidates(self.eng, [task], baseline_prompt="Answer accurately and concisely.",
                                   runner=runner)
        self.assertIsNotNone(report["proposal"])
        rev = self.store.propose(self.eng.id, report["proposal"]["prompt"], source="dev-only-search")
        self.assertNotEqual(rev, self.store.state(self.eng.id)["active"])
        with self.assertRaises(EngineError):
            search_candidates(self.eng, [{**task,"split":"test"}],
                              baseline_prompt="Answer accurately and concisely.", runner=runner)
        tie = search_candidates(self.eng, [task], baseline_prompt="Answer accurately and concisely.",
                                runner=lambda spec, task, prompt: Result("FINAL ANSWER: 12 N", [], "stop", "test-double", 1, {}))
        self.assertIsNone(tie["proposal"])

    def test_memory_is_optin_and_dev_only(self):
        memory = EpisodicMemory(Path(self.dir.name)/"memory.json", capacity=2)
        self.assertIsNone(memory.lookup("task", split="test"))
        with self.assertRaises(MemoryError):
            memory.remember("task", "answer", split="test", verified=True)
        with self.assertRaises(MemoryError):
            memory.remember("task", "answer", split="dev", verified=False)
        memory.remember("task", "verified answer", split="dev", verified=True)
        self.assertEqual(memory.lookup("task", split="dev"), "verified answer")
        self.assertIsNone(memory.lookup("task", split="test"))
        memory.clear()
        self.assertIsNone(memory.lookup("task", split="dev"))

    def test_cli_workflow(self):
        state = str(Path(self.dir.name) / "state")
        spec = str(EXAMPLES / "engineering.json")
        task = str(TASKS / "calculator_task.json")
        def call(*args):
            out = StringIO()
            with redirect_stdout(out), redirect_stderr(StringIO()):
                exit_code = cli(["--state-dir", state, *args])
            return exit_code, out.getvalue()
        self.assertEqual(call("create", spec)[0], 0)
        self.assertEqual(call("run", self.eng.id, "--task-file", task)[0], 0)
        self.assertEqual(call("inspect", self.eng.id)[0], 0)
        self.assertEqual(call("history", self.eng.id)[0], 0)
        self.assertEqual(call("promote", self.eng.id, "aaaaaaaaaaaa")[0], 2)
        self.assertEqual(call("memory-clear", self.eng.id)[0], 2)

    def test_multi_step_tool_plan_with_budget(self):
        task = json.loads((TASKS / "multistep_task.json").read_text())
        result = execute(self.eng, task, prompt="Use a calculator.")
        self.assertEqual(len([x for x in result.trace if x["kind"] == "calculator"]), 2)
        self.assertEqual(evaluate(self.eng, [task], prompt="Use a calculator.", split="dev")["score"], 1.0)
        exhausted = AgentSpec.from_dict({**self.eng.manifest(), "max_steps": 1, "max_calls": 1})
        with self.assertRaises(ToolError):
            execute(exhausted, task, prompt="Use a calculator.")

    def test_verified_training_export_is_opt_in_and_dev_only(self):
        from self_improving_agent.training import TrainingError, export_verified_dev
        task = json.loads((TASKS / "calculator_task.json").read_text())
        report = {"provider": "openai-compatible", "split": "dev",
                  "cases": [{"id": task["id"], "score": 1.0,
                             "answer": "FINAL ANSWER: 12000 N", "finish_reason": "stop"}]}
        target = Path(self.dir.name) / "samples.jsonl"
        with self.assertRaises(TrainingError):
            export_verified_dev(report, [task], target)
        exported = export_verified_dev(report, [task], target, approved=True)
        self.assertEqual(exported["verified_examples"], 1)
        self.assertIn("source", target.read_text())
        with self.assertRaises(TrainingError):
            export_verified_dev({**report, "split": "test"}, [task], target, approved=True)
        with self.assertRaises(TrainingError):
            export_verified_dev({**report, "provider": "mock"}, [task], target, approved=True)
        with self.assertRaises(TrainingError):
            export_verified_dev(report, [{**task, "split": "test"}], target, approved=True)
    def test_cli_promotion_requires_matching_reviewed_test(self):
        state = str(Path(self.dir.name) / "registry")
        store = AgentStore(state)
        store.create(self.eng)
        proposed = store.propose(self.eng.id, "Verify calculations carefully and check units.",
                                 source="test")
        report = {"split": "test", "domain": self.eng.domain,
                  "revision": proposed, "count": 2, "score": 1.0,
                  "provider": "test-double"}
        report_file = Path(self.dir.name) / "review.json"
        report_file.write_text(json.dumps(report))
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(cli(["--state-dir", state, "promote",
                                  self.eng.id, proposed, "--approve"]), 2)
            self.assertEqual(cli(["--state-dir", state, "promote",
                                  self.eng.id, proposed, "--approve",
                                  "--reviewed-report", str(report_file)]), 0)
        self.assertEqual(store.state(self.eng.id)["active"], proposed)
        report_file.write_text(json.dumps({**report, "revision": "aaaaaaaaaaaa"}))
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(cli(["--state-dir", state, "promote",
                                  self.eng.id, proposed, "--approve",
                                  "--reviewed-report", str(report_file)]), 2)
    def test_no_unapproved_remote_call(self):
        real = AgentSpec.from_dict({
            **self.eng.manifest(), "provider":"openai-compatible", "model":"test-model"})
        with self.assertRaises(EngineError):
            execute(real, {"input":"test"}, prompt="Test prompt", allow_live=False)


if __name__ == "__main__":
    unittest.main()
