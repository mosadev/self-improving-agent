"""Offline regression coverage of course-aligned advanced capabilities."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import http.client
import json
import tempfile
import threading
import unittest

from self_improving_agent.search import SearchError, best_of_n, beam_search, tree_search
from self_improving_agent.planning import PlanError, PlanStep, execute_plan
from self_improving_agent.sandbox import SandboxError, docker_command, execute_python
from self_improving_agent.model_training import (
    ModelTrainingError, TrainingConfig, load_training_examples, train)
from self_improving_agent.api import AgentHTTPServer
from self_improving_agent.registry import AgentStore
from self_improving_agent.specs import load_spec
from self_improving_agent.strategy_search import search_dev

ROOT = Path(__file__).resolve().parents[1]
DIGEST = "python@sha256:" + "a" * 64


class AdvancedSearchTests(unittest.TestCase):
    def test_best_of_n_selects_best_and_respects_budget(self):
        result = best_of_n([1, 3, 5, 8, 10], lambda x: -abs(8-x), budget=4)
        self.assertEqual(result.best, 8)
        self.assertEqual(result.evaluations, 4)
        with self.assertRaises(SearchError):
            best_of_n([], lambda x: x)

    def test_beam_search_optimizes_bounded_depth(self):
        result = beam_search(0, lambda x: [x+1, x+2], lambda x: x,
                             width=2, depth=4, budget=16)
        self.assertEqual(result.best, 8)
        self.assertLessEqual(result.evaluations, 16)

    def test_uct_tree_reproducible_and_bounded(self):
        expand = lambda x: [x+1, x+2] if x < 8 else []
        a = tree_search(0, expand, lambda x: -abs(x-7),
                        iterations=35, max_depth=5, seed=21)
        b = tree_search(0, expand, lambda x: -abs(x-7),
                        iterations=35, max_depth=5, seed=21)
        self.assertEqual(a.explored, b.explored)
        self.assertEqual(a.evaluations, 36)
        self.assertGreaterEqual(a.score, -1)

    def test_dev_only_search_prevents_test_contamination(self):
        with tempfile.TemporaryDirectory() as root:
            store = AgentStore(Path(root)/"state")
            spec = load_spec(ROOT/"agents/examples/engineering.json")
            store.create(spec)
            tasks = Path(root)/"tasks.json"
            tasks.write_text(json.dumps([{
                "id":"dev1", "domain":"engineering","split":"dev",
                "input":"Return 12 N", "expected_text":"12 N"}]))
            from self_improving_agent.engine import Result
            def mock_runner(spec, task, prompt):
                answer = "12 N" if "Cross-check the final result" in prompt else "0 N"
                return Result(answer, [], "stop", "test-transport", 0, {})
            result = search_dev(store, spec.id, str(tasks),
                                method="beam", budget=15, runner=mock_runner)
            self.assertGreater(result["best_dev_score"], result["baseline_score"])
            self.assertIn("proposed_revision", result)
            tasks.write_text(json.dumps([{"id":"test-only","domain":"engineering",
                                           "split":"test","input":"secret","expected_text":"secret"}]))
            from self_improving_agent.engine import EngineError
            with self.assertRaises(EngineError):
                search_dev(store, spec.id, str(tasks), method="best", runner=mock_runner)


class LongHorizonTests(unittest.TestCase):
    def test_dependency_sequence_and_verification(self):
        steps = [
            PlanStep("step1", "calc", {"expression":"12*1000"}),
            PlanStep("step2", "calc", {"expression":"previous/4"}, requires=("step1",)),
        ]
        from self_improving_agent.runtime import calculator
        actions = {"calc": lambda args, obs: calculator(
            args["expression"], previous=obs.get("step1"))}
        result = execute_plan(steps, actions, verify=lambda step, value: value is not None)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.observations["step2"], "3E+3")
        self.assertEqual(result.executed, 2)

    def test_failure_retry_then_replan(self):
        attempts = {"bad":0}
        def tool(args, previous):
            if args.get("fail"):
                attempts["bad"] += 1
                raise RuntimeError("tool untrusted output must never reach logs")
            return "ok"
        steps = [PlanStep("broken", "test", {"fail": True}, retries=1)]
        def replan(step, error, observations):
            return [PlanStep("recovered", "test", {"fail": False})]
        result = execute_plan(steps, {"test":tool}, replan=replan, max_replans=1)
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.executed, 3)
        self.assertEqual(result.replans, 1)
        self.assertNotIn("untrusted output", str(result.as_dict()))

    def test_budget_permissions_and_cycle_rejected(self):
        with self.assertRaises(PlanError):
            execute_plan([PlanStep("x","shell",{})], {"calc":lambda a,b:0})
        with self.assertRaises(PlanError):
            execute_plan([PlanStep("x","calc",{},("x",))],
                         {"calc":lambda a,b:0})
        result = execute_plan([PlanStep("x","calc",{},retries=2)],
                              {"calc":lambda a,b: (_ for _ in ()).throw(ValueError("fail"))},
                              max_actions=1)
        self.assertEqual(result.status, "budget_exhausted")


class SandboxingTests(unittest.TestCase):
    def test_docker_restrictions_and_pinned_digest(self):
        with tempfile.TemporaryDirectory() as root:
            command = docker_command(DIGEST, Path(root).resolve())
            for required in ("--network", "none", "--read-only", "--cap-drop",
                             "ALL", "--security-opt", "no-new-privileges",
                             "--pids-limit", "--memory", "--cpus", "--pull", "never"):
                self.assertIn(required, command)
            self.assertIn("type=bind,src=", " ".join(command))
            self.assertIn("readonly", " ".join(command))
            with self.assertRaises(SandboxError):
                docker_command("python:latest", Path(root).resolve())

    def test_injected_runner_never_executes_on_host(self):
        seen = []
        def fake_runner(argv, **kwargs):
            seen.append(argv)
            self.assertEqual(argv[0], "docker")
            self.assertNotIn("eval", argv)
            return SimpleNamespace(stdout="42", stderr="", returncode=0)
        result = execute_python("print(42)", image=DIGEST, runner=fake_runner)
        self.assertEqual(result.stdout, "42")
        self.assertEqual(result.isolation, "docker-restricted")
        self.assertEqual(len(seen), 1)

    def test_fail_closed_on_missing_docker(self):
        def no_docker(*args, **kwargs):
            raise FileNotFoundError()
        with self.assertRaises(SandboxError):
            execute_python("print(42)", image=DIGEST, runner=no_docker)


class TrainingContractTests(unittest.TestCase):
    def test_sft_and_rl_splits_checked(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/"data.jsonl"
            sample = {"split":"dev","instruction":"What is 2+2?",
                      "verified":True,"verified_response":"4",
                      "expected_text":"4"}
            path.write_text(json.dumps(sample)+"\n")
            self.assertEqual(len(load_training_examples(str(path), method="sft")),1)
            self.assertEqual(len(load_training_examples(str(path), method="grpo")),1)
            path.write_text(json.dumps({**sample,"split":"test"})+"\n")
            with self.assertRaises(ModelTrainingError):
                load_training_examples(str(path), method="sft")
            with self.assertRaises(ModelTrainingError):
                load_training_examples(str(path), method="grpo")

    def test_training_never_autoruns(self):
        config = TrainingConfig("sft", "/nonexistent/local/model",
                                "/nonexistent/data","/nonexistent/output")
        with self.assertRaises(ModelTrainingError):
            train(config)
        with self.assertRaises(ModelTrainingError):
            train(config, approved=True)


class LocalModelIntegrationTests(unittest.TestCase):
    def test_local_spec_roundtrip_and_opt_in(self):
        from self_improving_agent.engine import EngineError, execute
        from self_improving_agent.local_model import generate, LocalModelError
        from self_improving_agent.specs import AgentSpec
        from unittest.mock import patch
        template = load_spec(ROOT/"agents/examples/engineering.json").manifest()
        local = AgentSpec.from_dict({**template, "provider": "local-transformers",
                                     "model": "/tmp/approved-local-model",
                                     "adapter_path": "/tmp/approved-local-adapter"})
        self.assertEqual(local.adapter_path, "/tmp/approved-local-adapter")
        self.assertEqual(AgentSpec.from_dict(local.manifest()), local)
        with self.assertRaises(EngineError):
            execute(local, {"input": "Compute 2+2"}, prompt="Calculate", allow_live=False)
        with patch("self_improving_agent.local_model._load",
                   return_value=(None, None, None)), patch(
                   "self_improving_agent.local_model.generate",
                   return_value=("FINAL ANSWER: 4 1", "stop", {"total_tokens":5})):
            result = execute(local, {"input": "Compute 2+2"}, prompt="Calculate", allow_live=True)
        self.assertEqual(result.answer, "FINAL ANSWER: 4 1")
        with self.assertRaises(ValueError):
            AgentSpec.from_dict({**template, "adapter_path": "/untrusted/adapter"})


class APIServiceTests(unittest.TestCase):
    def test_http_auth_create_run_and_reject_bad_input(self):
        with tempfile.TemporaryDirectory() as root:
            server = AgentHTTPServer(("127.0.0.1", 0),
                                      store=AgentStore(Path(root)/"state"),
                                      token="local-test-secret-token-123456")
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(thread.join, 3)
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            self.addCleanup(conn.close)
            def call(method, path, obj=None, auth=True):
                headers = {"Content-Type":"application/json"}
                if auth:
                    headers["Authorization"]="Bearer local-test-secret-token-123456"
                conn.request(method, path, body=json.dumps(obj) if obj is not None else None,
                             headers=headers)
                result = conn.getresponse()
                return result.status, json.loads(result.read())
            self.assertEqual(call("GET","/health",auth=False)[0], 200)
            self.assertEqual(call("GET","/api/agents",auth=False)[0], 401)
            spec = load_spec(ROOT/"agents/examples/engineering.json")
            self.assertEqual(call("POST","/api/agents",spec.manifest())[0], 201)
            self.assertEqual(call("GET","/api/agents")[1]["agents"][0]["id"], spec.id)
            status, body = call("POST",f"/api/agents/{spec.id}/run",
                                {"input":"Calculate", "expression":"12*1000","unit":"N"})
            self.assertEqual(status, 200)
            self.assertIn("FINAL ANSWER:", body["answer"])
            self.assertEqual(call("POST",f"/api/agents/{spec.id}/run",
                                  {"input":"bad","forbidden":"shell"})[0], 400)
            self.assertEqual(call("GET","/api/agents/../../etc/passwd")[0], 404)


if __name__ == "__main__":
    unittest.main()
