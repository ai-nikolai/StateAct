"""Tests for the ScienceWorld zero-shot experiment driver (no JVM)."""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from benchmarks.run_zero_shot import (  # noqa: E402
    discovery_reset,
    evaluate,
    make_agent,
)
from stateact import zero_shot  # noqa: E402


class FakeLLM:
    def __call__(self, prompt, stop=None):
        return "action: look"


class FakeSWEnv:
    def __init__(self):
        self.done = False
        self.reward = 0.0
        self.score = 0
        self.calls = []

    def reset(self, task_name, variation):
        self.calls.append((task_name, variation))
        self.done = False
        self.reward = 0.0
        self.score = 0
        return f"{task_name}-{variation}"

    def describe(self, observation):
        return observation

    def step(self, action):
        self.done = True
        self.reward = 1.0
        self.score = 100
        return "done"


class FakeAgent:
    def run_step(self, observation):
        return "look", ""


class FakeLogger:
    def __init__(self):
        self.rows = []

    def log_episode(self, **kwargs):
        self.rows.append(kwargs)


def test_make_agent_supports_both_agents_and_modes():
    zero_agent = make_agent("stateact", FakeLLM(), "PREAMBLE", zero_shot=True)
    assert zero_agent.zero_shot is True
    assert zero_agent.system_prompt == "PREAMBLE"

    trajectory = zero_shot.Trajectory(
        task="t", steps=[{"observation": "o", "action": "a", "state": {}}],
        success=True,
    )
    learned = make_agent(
        "react", FakeLLM(), "PREAMBLE", trajectories=[trajectory],
    )
    assert learned.zero_shot is False
    assert learned.trajectories == [trajectory]


def test_discovery_reset_rotates_tasks_and_variations():
    env = FakeSWEnv()
    reset = discovery_reset(["a", "b"], 3)

    assert reset(env, 0, 0) == "a-0"
    assert reset(env, 1, 1) == "b-0"
    assert reset(env, 0, 2) == "a-1"
    assert reset(env, 1, 6) == "b-0"


def test_evaluate_covers_every_task_and_variation():
    env = FakeSWEnv()
    logger = FakeLogger()

    evaluate(lambda: FakeAgent(), env, ["a", "b"], 2, logger, max_steps=3)

    assert env.calls == [("a", 0), ("a", 1), ("b", 0), ("b", 1)]
    assert len(logger.rows) == 4
    assert all(row["success"] for row in logger.rows)
    assert logger.rows[0]["details"]["task"] == "a"
    assert logger.rows[0]["details"]["variation"] == 0
