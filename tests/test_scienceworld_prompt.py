"""Prompt-construction tests for ScienceWorld StateAct (standard vs state)."""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from benchmarks.run import make_agent  # noqa: E402
from benchmarks.scienceworld_runs import agent as sw_agent  # noqa: E402
from benchmarks.scienceworld_runs import prompts as sp  # noqa: E402


class FakeLLM:
    def __init__(self, response=""):
        self.response = response
        self.prompts = []

    def __call__(self, prompt, stop=None):
        self.prompts.append(prompt)
        return self.response


def build_prompt(state_tracking):
    base, order, fmt = sw_agent.system_prompt(
        "stateact", state_tracking=state_tracking
    )
    agent = make_agent(
        "stateact", FakeLLM(), "", order, -1, system_prompt=base,
        format_instructions=fmt,
    )
    agent.history.append({"role": "user", "content": "You are in a hallway."})
    return agent, order, agent.build_prompt()


def test_base_prompt_does_not_hardcode_keys():
    assert "Respond with one line per key" not in sp.STATEACT_PROMPT
    assert sp.STATEACT_PROMPT.rstrip().endswith("Specified time")


def test_standard_prompt_has_one_three_key_format_block():
    _agent, order, prompt = build_prompt(False)

    assert order == ["goal", "thought", "action"]
    assert prompt.count("Respond with one line per key") == 1
    block = prompt.split("Respond with one line per key:")[1]
    block = block.split("Interaction:")[0]
    positions = [block.index(f"{key}: <value>") for key in order]
    assert positions == sorted(positions)
    assert "location: <value>" not in block


def test_state_tracking_prompt_has_one_five_key_format_block():
    _agent, order, prompt = build_prompt(True)

    assert order == [
        "goal", "location", "inventory", "thought", "action",
    ]
    assert prompt.count("Respond with one line per key") == 1
    block = prompt.split("Respond with one line per key:")[1]
    block = block.split("Interaction:")[0]
    positions = [block.index(f"{key}: <value>") for key in order]
    assert positions == sorted(positions)
    # The old hardcoded instruction must not leak back in.
    assert "goal: <the task restated>" not in prompt


def test_state_tracking_agent_parses_location_and_inventory():
    response = (
        "goal: boil water\n"
        "location: kitchen\n"
        "inventory: none\n"
        "thought: I need to find water.\n"
        "action: look around"
    )
    base, order, fmt = sw_agent.system_prompt("stateact", state_tracking=True)
    agent = make_agent(
        "stateact", FakeLLM(response), "", order, -1, system_prompt=base,
        format_instructions=fmt,
    )

    action, state = agent.run_step("You are in the kitchen.")

    assert action == "look around"
    assert state["goal"] == "boil water"
    assert state["location"] == "kitchen"
    assert state["inventory"] == "none"
    assert state["thought"] == "I need to find water."
