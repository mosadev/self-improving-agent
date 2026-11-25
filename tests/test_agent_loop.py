"""Deterministic tests of model-driven tool orchestration, never contacting a provider."""
import unittest
from self_improving_agent.agent_loop import act
from self_improving_agent.engine import EngineError
from self_improving_agent.runtime import ToolError
from self_improving_agent.specs import AgentSpec

def spec(**overrides):
    base = {
        "spec_version": 1, "id": "test-math-agent", "domain": "engineering",
        "objective": "Calculate using safe bounded tools and verify outputs.",
        "provider": "openai-compatible", "model": "test-model",
        "tools": ["calculator"], "max_steps": 3, "max_calls": 3,
        "verification": "numeric",
    }
    return AgentSpec.from_dict({**base, **overrides})

class AgentLoopTests(unittest.TestCase):
    def test_tool_then_final_answer(self):
        calls = []
        def transport(agent, messages, tools):
            calls.append(messages)
            if len(calls) == 1:
                return {"message": {"content": None, "tool_calls": [{
                    "id": "tool-1", "type": "function",
                    "function": {"name": "calculator", "arguments": '{"expression":"12*1000"}'}}]},
                    "finish_reason": "tool_calls", "usage": {"total_tokens": 30}}
            self.assertEqual(messages[-1]["role"], "tool")
            self.assertIn("1.2E+4", messages[-1]["content"])
            return {"message": {"content": "FINAL ANSWER: 12000 N"},
                    "finish_reason": "stop", "usage": {"total_tokens": 25}}
        result = act(spec(), {"input": "Convert 12 kN to N."},
                     prompt="Use tools when needed.", transport=transport)
        self.assertEqual(result["answer"], "FINAL ANSWER: 12000 N")
        self.assertEqual(result["model_calls"], 2)
        self.assertEqual(result["tool_steps"], 1)
        self.assertEqual(result["usage"]["total_tokens"], 55)

    def test_disallowed_tool_rejected(self):
        def transport(agent, messages, tools):
            return {"message": {"tool_calls": [{
                "id": "x", "function": {"name": "shell", "arguments": '{"command":"rm -rf /"}'}}]}}
        with self.assertRaises(ToolError):
            act(spec(), {"input":"Run shell"}, prompt="Test", transport=transport)

    def test_max_steps_and_model_calls_enforced(self):
        def tool_call(agent, messages, tools):
            return {"message": {"tool_calls": [{
                "id":"x", "function":{"name":"calculator", "arguments": '{"expression":"1+1"}'}}]}}
        with self.assertRaises(EngineError):
            act(spec(max_steps=2, max_calls=2), {"input":"Compute."},
                prompt="Test", transport=tool_call)
        with self.assertRaises(EngineError):
            act(spec(max_steps=1, max_calls=1), {"input":"Compute."},
                prompt="Test", transport=tool_call)

    def test_arbitrary_expressions_cannot_execute(self):
        def transport(agent, messages, tools):
            return {"message": {"tool_calls": [{
                "id":"x", "function":{"name":"calculator",
                "arguments": '{"expression":"__import__(\\\"os\\\")"}'}}]}}
        with self.assertRaises((ToolError, EngineError)):
            act(spec(), {"input":"Compute."}, prompt="Test", transport=transport)

    def test_cannot_run_live_without_optin(self):
        with self.assertRaises(EngineError):
            act(spec(), {"input":"Compute."}, prompt="Test")
if __name__ == "__main__":
    unittest.main()
