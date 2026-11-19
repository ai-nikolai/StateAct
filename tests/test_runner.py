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
    assert "Respond with one line per key" not in prompts.STATEACT_PROMPT
    assert "Specified time" in prompts.STATEACT_PROMPT


def test_benchmark_preambles_are_available():
    from benchmarks.preambles import get_preamble

    for benchmark in ("alfworld", "webshop", "textcraft", "scienceworld"):
        preamble = get_preamble(benchmark)
        assert isinstance(preamble, str)
        assert len(preamble) > 40


def test_scienceworld_split_is_24_6_and_disjoint():
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))

    from benchmarks.scienceworld_runs import splits

    assert len(splits.TRAIN_TASKS) == 24
    assert len(splits.TEST_TASKS) == 6
    assert len(splits.ALL_TASKS) == 30
    assert not set(splits.TRAIN_TASKS) & set(splits.TEST_TASKS)
    assert splits.ALL_TASKS == sorted(splits.TRAIN_TASKS + splits.TEST_TASKS)
    assert splits.tasks_for("train") == splits.TRAIN_TASKS
    assert splits.tasks_for("test") == splits.TEST_TASKS
    assert splits.tasks_for("all") == splits.ALL_TASKS
    assert len(splits.tasks_for(None)) == 30


def test_scienceworld_prompt_state_tracking():
    from benchmarks.run import SW_STATEFUL_KEYS, scienceworld_prompt

    base, order, fmt = scienceworld_prompt("stateact", state_tracking=True)
    assert order == SW_STATEFUL_KEYS
    assert "Specified time" in base
    assert fmt is None

    _base, order, _fmt = scienceworld_prompt("stateact", state_tracking=False)
    assert order == ["goal", "thought", "action"]

    _base, order, _fmt = scienceworld_prompt("react", state_tracking=True)
    assert order == ["thought", "action"]


def test_alfworld_agent_configuration_matches_the_paper_runner():
    from benchmarks.run import configure_benchmark_agent

    stateact = make_agent("stateact", FakeLLM(), "", ["goal", "action"], -1)
    configure_benchmark_agent(stateact, "alfworld", "stateact")
    assert stateact.trailing_prompt == ""
    assert stateact.max_turns == 1
    assert stateact.fallback_to_raw is True

    react = make_agent("react", FakeLLM(), "", ["thought", "action"], -1)
    configure_benchmark_agent(react, "alfworld", "react")
    assert react.trailing_prompt == ""
    assert react.max_turns == 3
    assert react.fallback_to_raw is True

    textcraft = make_agent("stateact", FakeLLM(), "", ["goal", "action"], -1)
    configure_benchmark_agent(textcraft, "textcraft", "stateact")
    assert textcraft.max_turns == 1
    assert textcraft.trailing_prompt == ">"

    webshop = make_agent("react", FakeLLM(), "", ["thought", "action"], -1)
    configure_benchmark_agent(webshop, "webshop", "react")
    assert webshop.max_turns == 1
    assert webshop.fallback_to_raw is True


def test_textcraft_prompt_order_with_state_tracking():
    from benchmarks.run import (
        TEXTCRAFT_KEYS,
        TEXTCRAFT_STATEFUL_KEYS,
        textcraft_prompt_order,
    )

    assert textcraft_prompt_order("stateact") == TEXTCRAFT_KEYS
    assert textcraft_prompt_order("stateact", state_tracking=True) == (
        TEXTCRAFT_STATEFUL_KEYS
    )
    assert TEXTCRAFT_STATEFUL_KEYS == [
        "goal", "inventory", "thought", "action",
    ]
    assert textcraft_prompt_order("react", state_tracking=True) == [
        "thought", "action",
    ]


def test_alfworld_put_action_correction():
    from benchmarks.run import alfworld_action

    assert alfworld_action("put pan 1 on countertop 2") == (
        "move pan 1 to countertop 2"
    )
    assert alfworld_action("put pan 1 in/on countertop 2") == (
        "move pan 1 to countertop 2"
    )
    assert alfworld_action("take pan 1 from stoveburner 2") == (
        "take pan 1 from stoveburner 2"
    )


def test_textcraft_success_is_environment_scored():
    from benchmarks.run import textcraft_stop

    class Agent:
        last_step_responses = ["goal: g\naction: None\nTask Completed!"]

    class Env:
        success = False
        reward = 0.0
        done = False

    env = Env()
    assert textcraft_stop(Agent(), "obs", env) is False
    assert env.success is False
