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


def test_scienceworld_react_prompt_is_the_agentboard_prompt():
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))

    from benchmarks.scienceworld_runs import prompts

    assert "virtual science school environment" in prompts.SYSTEM_PROMPT
    assert "open {OBJ}" in prompts.INSTRUCTION
    assert "ACTION: look around" in prompts.REACT_EXAMPLES
    assert "Here is an example:" in prompts.REACT_PROMPT
    assert "goal: <the task restated>" in prompts.STATEACT_PROMPT


def test_benchmark_preambles_are_available():
    from benchmarks.preambles import get_preamble

    for benchmark in ("alfworld", "webshop", "textcraft", "scienceworld"):
        preamble = get_preamble(benchmark)
        assert isinstance(preamble, str)
        assert len(preamble) > 40
