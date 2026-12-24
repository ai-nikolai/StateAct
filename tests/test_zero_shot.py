"""Tests for zero-shot trajectory discovery."""

import json

import pytest

from stateact import zero_shot
from stateact.agents import StateActAgent
from stateact.envs.base import BaseEnv


class FakeLLM:
    def __init__(self, responses):
        self.responses = list(responses)
        self.prompts = []

    def __call__(self, prompt, stop=None):
        self.prompts.append(prompt)
        return self.responses.pop(0) if self.responses else "action: wait"


class FakeEnv(BaseEnv):
    preamble = "ENV PREAMBLE"
    domain = "test-domain"

    def __init__(self, solve_at=1):
        super().__init__()
        self.solve_at = solve_at
        self.index = 0
        self._steps = 0

    def reset(self):
        self.done = False
        self.reward = 0.0
        self._steps = 0
        self.index += 1
        return f"task-{self.index}"

    def step(self, action):
        self._steps += 1
        won = self._steps >= self.solve_at and action == "solve"
        self.reward = 1.0 if won else 0.0
        self.done = won or self._steps >= self.solve_at + 1
        return f"obs-{self._steps}"


def make_agent(responses, **kwargs):
    return StateActAgent(
        llm=FakeLLM(responses),
        mode="zero-shot",
        **kwargs,
    )


def test_discover_returns_all_trajectories_and_successes():
    agent = make_agent(["goal: g\nthought: t\naction: solve"] * 4)
    result = zero_shot.discover(
        agent, FakeEnv(), total_attempts=2, total_envs=2, max_steps=3,
    )

    assert len(result.trajectories) == 2
    assert len(result.successful) == 2
    assert result.success_rate == 1.0
    assert result["metadata"]["successes"] == 2
    assert result["metadata"]["domain"] == "test-domain"
    assert result["metadata"]["steps"] == 2
    assert result["attempts"][0]["env_index"] == 0
    assert result["attempts"][1]["env_index"] == 1
    assert result.trajectories[0].task == "task-1"


def test_simple_ignores_total_envs():
    agent = make_agent(["goal: g\nthought: t\naction: solve"] * 8)
    result = zero_shot.discover(
        agent, FakeEnv(), total_attempts=4, total_envs=2, strategy="simple",
        max_steps=3,
    )

    assert [item["env_index"] for item in result.attempts] == [0, 1, 2, 3]


def test_bootstrap_revisits_envs():
    agent = make_agent(["goal: g\nthought: t\naction: solve"] * 8)
    result = zero_shot.discover(
        agent, FakeEnv(), total_attempts=4, total_envs=2, strategy="bootstrap",
        max_steps=3,
    )

    assert [item["env_index"] for item in result.attempts] == [0, 1, 0, 1]


def test_bootstrap_reseeds_the_explorer_with_successes():
    llm = FakeLLM(["goal: g\nthought: t\naction: solve"] * 4)
    agent = StateActAgent(llm=llm, mode="zero-shot")

    zero_shot.discover(
        agent, FakeEnv(), total_attempts=2, total_envs=1,
        strategy="bootstrap", max_steps=3,
    )

    # The second attempt sees the first successful trajectory in its prompt.
    assert "action: solve" in llm.prompts[-1]
    assert agent.zero_shot is True


def test_failures_are_returned_but_not_in_successful():
    agent = make_agent(["goal: g\nthought: t\naction: wait"] * 4)
    result = zero_shot.discover(
        agent, FakeEnv(solve_at=1), total_attempts=1, total_envs=1, max_steps=2,
    )

    assert len(result.trajectories) == 1
    assert result.trajectories[0].success is False
    assert result.successful == []
    assert result.success_rate == 0.0
    assert result["metadata"]["failures"] == 1


def test_discover_validates_attempt_budget():
    agent = make_agent([])
    with pytest.raises(ValueError):
        zero_shot.discover(agent, FakeEnv(), total_attempts=0, total_envs=1)
    with pytest.raises(ValueError):
        zero_shot.discover(agent, FakeEnv(), total_attempts=1, total_envs=0)
    with pytest.raises(ValueError):
        zero_shot.discover(
            agent, FakeEnv(), total_attempts=2, total_envs=3,
            strategy="bootstrap",
        )
    with pytest.raises(NotImplementedError):
        zero_shot.discover(agent, FakeEnv(), strategy="beam")


def test_discover_prepends_and_restores_env_preamble():
    agent = make_agent(["goal: g\nthought: t\naction: solve"], system_prompt="AGENT")
    llm = agent.llm

    zero_shot.discover(agent, FakeEnv(), total_attempts=1, total_envs=1, max_steps=2)

    assert "ENV PREAMBLE" in llm.prompts[0]
    assert "AGENT" in llm.prompts[0]
    assert agent.system_prompt == "AGENT"


def test_discover_annotates_missing_thoughts():
    class BareAgent:
        def __init__(self):
            self.llm = FakeLLM(["Because solving is the goal."] * 5)
            self.system_prompt = ""

        def reset(self):
            pass

        def run_step(self, observation):
            return "solve", ""

    result = zero_shot.discover(
        BareAgent(), FakeEnv(), total_attempts=1, total_envs=1, max_steps=2,
    )

    step = result.trajectories[0].steps[0]
    assert step["thought"] == "Because solving is the goal."


def test_discover_extracts_state_with_one_batched_call():
    class BareAgent:
        def __init__(self):
            self.llm = FakeLLM([
                "Because solving is the goal.",
                '[{"location": "lab", "progress": "half"}]',
            ])
            self.system_prompt = ""

        def reset(self):
            pass

        def run_step(self, observation):
            return "solve", ""

    result = zero_shot.discover(
        BareAgent(), FakeEnv(), total_attempts=1, total_envs=1, max_steps=1,
    )

    assert result.trajectories[0].steps[0]["state"] == {
        "location": "lab",
        "progress": "half",
    }


def test_state_extraction_is_skipped_when_the_agent_provides_state():
    agent = make_agent(["goal: g\nthought: t\naction: solve"] * 2)
    zero_shot.discover(
        agent, FakeEnv(), total_attempts=1, total_envs=1, max_steps=1,
    )

    assert len(agent.llm.prompts) == 1


def test_discover_saves_json(tmp_path):
    agent = make_agent(["goal: g\nthought: t\naction: solve"])
    path = tmp_path / "discovery.json"

    result = zero_shot.discover(
        agent, FakeEnv(), total_attempts=1, total_envs=1, max_steps=2,
        save_path=str(path),
    )

    payload = json.loads(path.read_text())
    assert payload["success_rate"] == 1.0
    assert payload["trajectories"][0]["steps"][0]["action"] == "solve"
    assert payload["successful"][0]["success"] is True
    assert result.to_dict()["metadata"]["agent"] == "StateActAgent"


def test_zero_shot_agent_ignores_examples():
    llm = FakeLLM(["goal: g\nthought: t\naction: a"])
    agent = StateActAgent(
        llm=llm, mode="zero-shot", example_trajectories="EXAMPLE_TRAJECTORY",
    )

    agent.run_step("obs")

    assert "EXAMPLE_TRAJECTORY" not in llm.prompts[0]


def test_agent_renders_discovered_trajectories_as_examples():
    trajectory = zero_shot.Trajectory(
        task="task",
        steps=[
            {
                "observation": "obs",
                "action": "solve",
                "thought": "because it is the goal",
                "state": {},
            }
        ],
        success=True,
    )
    llm = FakeLLM(["goal: g\nthought: t\naction: a"])
    agent = StateActAgent(llm=llm, trajectories=[trajectory])

    agent.run_step("obs")

    prompt = llm.prompts[0]
    assert "because it is the goal" in prompt
    assert "action: solve" in prompt


def test_discovery_result_is_mapping_like():
    result = zero_shot.DiscoveryResult(
        trajectories=[], attempts=[], success_rate=0.0, metadata={"a": 1},
    )

    assert result["metadata"] == {"a": 1}
    assert result["successful"] == []
    assert len(result) == 0
    assert list(result) == []


def test_rendered_trajectory_includes_observations():
    trajectory = zero_shot.Trajectory(
        task="task",
        steps=[{
            "observation": "You see a fridge.",
            "action": "open fridge",
            "thought": "the apple is inside",
            "state": {},
        }],
    )
    llm = FakeLLM(["goal: g\nthought: t\naction: a"])
    agent = StateActAgent(llm=llm, trajectories=[trajectory])

    agent.run_step("You see a fridge.")

    prompt = llm.prompts[0]
    assert "Observation: You see a fridge.\n>goal:" in prompt
    assert "action: open fridge" in prompt


def test_discovery_result_trajectories_are_objects():
    result = zero_shot.discover(
        make_agent(["goal: g\nthought: t\naction: solve"] * 2),
        FakeEnv(), total_attempts=1, total_envs=1, max_steps=2,
    )

    assert isinstance(result["trajectories"][0], zero_shot.Trajectory)
    assert isinstance(result.to_dict()["trajectories"][0], dict)


def test_extract_state_true_annotates_even_when_agent_has_state():
    llm = FakeLLM([
        "goal: g\nthought: t\naction: solve",
        '[{"location": "lab", "inventory": "none"}]',
    ])
    agent = StateActAgent(llm=llm, mode="zero-shot")

    result = zero_shot.discover(
        agent, FakeEnv(), total_attempts=1, total_envs=1, max_steps=1,
        extract_state=True,
    )

    step = result.trajectories[0].steps[0]
    assert step["state"]["location"] == "lab"
    assert step["state"]["inventory"] == "none"
    assert len(llm.prompts) == 2
