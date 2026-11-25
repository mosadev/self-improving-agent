"""Agent factory foundation. No autonomous agent execution is implemented yet."""

from .specs import AgentSpec, SpecError, load_spec

__all__ = ["AgentSpec", "SpecError", "load_spec"]
