"""Phase 0 smoke and negative validation tests."""
from pathlib import Path
import json
import unittest
from unittest.mock import patch

from self_improving_agent.cli import main as cli_main
from self_improving_agent.specs import AgentSpec, SpecError, load_spec


EXAMPLES = Path(__file__).resolve().parents[1] / "agents" / "examples"


class AgentSpecTests(unittest.TestCase):
    def test_two_distinct_example_agents(self):
        engineering = load_spec(EXAMPLES / "engineering.json")
        research = load_spec(EXAMPLES / "research.json")
        self.assertNotEqual(engineering.id, research.id)
        self.assertEqual(engineering.verification, "numeric")
        self.assertEqual(research.domain, "research")
        self.assertEqual(AgentSpec.from_dict(engineering.manifest()), engineering)

    def test_unknown_fields_and_credential_injection_rejected(self):
        spec = load_spec(EXAMPLES / "engineering.json").manifest()
        for field in ("api_key", "shell", "network_access"):
            with self.subTest(field=field):
                with self.assertRaises(SpecError):
                    AgentSpec.from_dict({**spec, field: "secret"})

    def test_invalid_quotas_and_tool_permissions(self):
        spec = load_spec(EXAMPLES / "engineering.json").manifest()
        for patch_fields in ({"max_steps": 0}, {"max_calls": 101},
                             {"max_calls": 9}, {"tools": ["shell"]},
                             {"tools": ["calculator", "calculator"]},
                             {"spec_version": 2}, {"max_steps": True}):
            with self.subTest(fields=patch_fields):
                with self.assertRaises(SpecError):
                    AgentSpec.from_dict({**spec, **patch_fields})

    def test_no_yaml_claim(self):
        with self.assertRaises(SpecError):
            load_spec(EXAMPLES / "engineering.yaml")

    def test_cli_validation_and_inspection(self):
        spec = str(EXAMPLES / "engineering.json")
        self.assertEqual(cli_main(["validate", spec]), 0)
        self.assertEqual(cli_main(["inspect", spec]), 0)
        self.assertEqual(cli_main(["validate", str(EXAMPLES / "missing.json")]), 2)

    def test_reject_malformed(self):
        with self.assertRaises(SpecError):
            AgentSpec.from_dict([])
        with self.assertRaises(SpecError):
            AgentSpec.from_dict({"id": "no-other-fields"})


if __name__ == "__main__":
    unittest.main()
