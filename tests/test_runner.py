"""Smoke tests for the benchmark runner wiring."""

from benchmarks.run import make_agent
from stateact import AgentBenchAgent, ReActAgent, StateActAgent


class FakeLLM:
    def __call__(self, prompt, stop=None):
        return "action: look"


def test_make_agent_types():
    assert isinstance(make_agent("react", FakeLLM(), "", ["thought", "action"], -1), ReActAgent)
    assert isinstance(make_agent("agentbench", FakeLLM(), "", ["thought", "action"], -1), AgentBenchAgent)
    assert isinstance(make_agent("stateact", FakeLLM(), "", ["goal", "action"], -1), StateActAgent)
    assert make_agent("stateact-json", FakeLLM(), "", ["goal", "action"], -1).format == "json"
