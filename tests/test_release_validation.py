"""Security and deployment regression tests, no external services."""
from __future__ import annotations
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from self_improving_agent.api import AgentHTTPServer
from self_improving_agent.registry import AgentStore
from self_improving_agent.sandbox import execute_python, SandboxError
from self_improving_agent.isolation_validation import PROBES

ROOT = Path(__file__).resolve().parents[1]
DIGEST = "python@sha256:" + "a" * 64


class ReleaseSecurityTests(unittest.TestCase):
    def test_reinforcement_reward_shaping_is_explicit_and_bounded(self):
        from self_improving_agent.model_training import _reward, TrainingConfig, ModelTrainingError
        case = {"expected_number": "4", "expected_unit": "1", "abs_tolerance": "0"}
        self.assertEqual(_reward("FINAL ANSWER: 4 1", case, "exact"), 1.0)
        self.assertEqual(_reward("random words", case, "exact"), 0.0)
        partial = _reward("the answer is 4", case, "token_overlap")
        self.assertGreater(partial, 0)
        self.assertLess(partial, 1)
        self.assertEqual(_reward("FINAL ANSWER: 4 1", case, "token_overlap"), 1.0)
        with self.assertRaises(ModelTrainingError):
            TrainingConfig("sft", "a", "b", "c", reward_mode="token_overlap").validate()

    def test_live_probes_cover_six_protections(self):
        self.assertEqual(set(PROBES), {
            "non_root", "no_network", "read_only_rootfs",
            "read_only_workspace", "no_new_privileges", "capabilities_dropped"
        })

    def test_docker_output_cap_is_configured(self):
        import inspect
        from self_improving_agent import sandbox
        source = inspect.getsource(sandbox.execute_python)
        self.assertIn("RLIMIT_FSIZE", source)
        self.assertIn("65536", source)
        self.assertIn("stdin=subprocess.DEVNULL", source)

    def test_rootless_socket_env_rejects_remote_and_clears_credentials(self):
        import os
        from unittest.mock import patch
        from self_improving_agent.sandbox import _docker_env
        with patch.dict(os.environ, {
            "DOCKER_HOST": "unix:///run/user/1000/docker.sock",
            "XDG_RUNTIME_DIR": "/run/user/1000",
            "LLM_API_KEY": "NEVER_PASS_ME",
        }, clear=True):
            env = _docker_env()
            self.assertEqual(env["DOCKER_HOST"], "unix:///run/user/1000/docker.sock")
            self.assertNotIn("LLM_API_KEY", env)
        with patch.dict(os.environ, {"DOCKER_HOST": "tcp://127.0.0.1:2375"}, clear=True):
            with self.assertRaises(SandboxError):
                _docker_env()

    def test_rootless_daemon_enforced_fail_closed(self):
        from subprocess import CompletedProcess
        with patch("self_improving_agent.sandbox.subprocess.run",
                   return_value=CompletedProcess(["docker"], 0, '["name=seccomp","name=apparmor"]', "")):
            with self.assertRaisesRegex(SandboxError, "(?i)rootless"):
                execute_python("print(42)", image=DIGEST)
        with patch("self_improving_agent.sandbox.subprocess.run", side_effect=FileNotFoundError):
            with self.assertRaises(SandboxError):
                execute_python("print(42)", image=DIGEST)

    def test_rootless_without_cgroups_is_rejected(self):
        from subprocess import CompletedProcess
        responses = [
            CompletedProcess(["docker"], 0, '["name=rootless"]', ""),
            CompletedProcess(["docker"], 0, "none", ""),
        ]
        with patch("self_improving_agent.sandbox.subprocess.run", side_effect=responses):
            with self.assertRaisesRegex(SandboxError, "cgroup"):
                execute_python("print(42)", image=DIGEST)

    def test_production_service_and_proxy_do_not_expose_app_port(self):
        service = (ROOT / "deploy" / "agent-factory.service").read_text()
        proxy = (ROOT / "deploy" / "nginx-agent-factory.conf").read_text()
        for required in ("User=agentfactory", "NoNewPrivileges=yes", "ProtectSystem=strict",
                         "ProtectHome=yes", "StateDirectoryMode=0700", "UMask=0077"):
            self.assertIn(required, service)
        for required in ("listen 443 ssl", "limit_req_zone", "limit_conn_zone",
                         "proxy_pass http://127.0.0.1:8787", "client_max_body_size 16k"):
            self.assertIn(required, proxy)
        self.assertNotIn("listen 8787", proxy)

    def test_api_rejects_foreign_origin_and_abusive_rate(self):
        with tempfile.TemporaryDirectory() as work:
            server = AgentHTTPServer(("127.0.0.1", 0),
                                     store=AgentStore(Path(work) / "state"),
                                     token="security-test-token-123456789")
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                headers = {"Authorization": "Bearer security-test-token-123456789",
                           "Content-Type": "application/json",
                           "Origin": "https://attacker.example"}
                conn.request("POST", "/api/agents", body="{}", headers=headers)
                response = conn.getresponse()
                self.assertEqual(response.status, 403)
                response.read()
                conn.close()
                statuses = []
                for _ in range(61):
                    c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                    c.request("GET", "/health")
                    res = c.getresponse()
                    statuses.append(res.status)
                    res.read()
                    c.close()
                self.assertIn(429, statuses)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
