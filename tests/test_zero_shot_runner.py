"""Tests for the zero-shot experiment driver (no JVM, no WebShop server)."""

import sys
from argparse import Namespace
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from benchmarks.run_zero_shot import (  # noqa: E402
    TEXTCRAFT_DISCOVERY_SEED,
    agent_module,
    discovery_reset,
    evaluate,
    evaluation_episodes,
    evaluation_size,
    make_agent,
)
from stateact import zero_shot  # noqa: E402


class FakeLLM:
    def __call__(self, prompt, stop=None):
        return "action: look"


class FakeAgent:
    last_step_responses = []

    def run_step(self, observation):
        return "look", ""


class FakeTextCraftEnv:
    def __init__(self):
        self.done = False
        self.reward = 0.0
        self.success = False
        self.task = "Crafting commands"
        self.seeds = []

    def reset(self, seed=None):
        self.seeds.append(seed)
        self.done = False
        self.success = False
        self.reward = 0.0
        return f"task-{seed}"

    def step(self, action):
        self.done = True
        self.reward = 1.0
        self.success = True
        return "done"


class FakeLogger:
    def __init__(self):
        self.rows = []
        self.traces = []

    def log_episode(self, **kwargs):
        self.rows.append(kwargs)

    def log_trace(self, agent, record, task="", metadata=None):
        self.traces.append({"task": task, "record": record})


def test_make_agent_uses_benchmark_configuration():
    webshop_agent = make_agent("webshop", "stateact", FakeLLM(), "P")
    assert webshop_agent.history_format == "turns"
    assert webshop_agent.stop == ["</turn>"]
    assert webshop_agent.prompt_order == agent_module("webshop").prompt_order(
        "stateact"
    )

    alfworld_agent = make_agent("alfworld", "react", FakeLLM(), "P")
    assert alfworld_agent.history_format == "raw"
    assert alfworld_agent.prompt_order == ["thought", "action"]

    zero_agent = make_agent(
        "textcraft", "stateact", FakeLLM(), "P", zero_shot=True,
    )
    assert zero_agent.zero_shot is True

    trajectory = zero_shot.Trajectory(
        task="t", steps=[{"observation": "o", "action": "a", "state": {}}],
        success=True,
    )
    learned = make_agent(
        "alfworld", "react", FakeLLM(), "P", trajectories=[trajectory],
    )
    assert learned.trajectories == [trajectory]


def test_textcraft_discovery_reset_uses_fixed_seeds():
    args = Namespace(train_envs=6)
    hook = discovery_reset("textcraft", args)
    env = FakeTextCraftEnv()

    hook(env, 0, 0)
    hook(env, 5, 5)
    hook(env, 0, 6)

    assert env.seeds == [
        TEXTCRAFT_DISCOVERY_SEED,
        TEXTCRAFT_DISCOVERY_SEED + 5,
        TEXTCRAFT_DISCOVERY_SEED,
    ]


def test_scienceworld_evaluation_plan_covers_test_tasks_and_variations():
    args = Namespace(eval_envs=None, variations=5)
    assert evaluation_size("scienceworld", args) == 30

    class FakeSW:
        done = False
        score = 0

        def __init__(self):
            self.calls = []

        def reset(self, task_name, variation):
            self.calls.append((task_name, variation))
            return f"{task_name}-{variation}"

        def describe(self, observation):
            return observation

    env = FakeSW()
    episodes = list(evaluation_episodes("scienceworld", env, args))

    assert len(episodes) == 30
    assert len(env.calls) == 30
    assert episodes[0][3]["variation"] == 0
    assert episodes[4][3]["variation"] == 4
    assert episodes[4][3]["task"] == episodes[0][3]["task"]
    assert episodes[5][3]["task"] != episodes[0][3]["task"]


def test_textcraft_evaluation_plan_uses_seeds_zero_to_n():
    args = Namespace(eval_envs=3)
    env = FakeTextCraftEnv()

    episodes = list(evaluation_episodes("textcraft", env, args))

    assert env.seeds == [0, 1, 2]
    assert [item[0] for item in episodes] == [0, 1, 2]


def test_evaluate_logs_every_episode_and_uses_stop_hook():
    env = FakeTextCraftEnv()
    logger = FakeLogger()
    args = Namespace(eval_envs=2, max_steps=3, verbose=False)

    evaluate(lambda: FakeAgent(), env, "textcraft", args, logger)

    assert len(logger.rows) == 2
    assert all(row["success"] for row in logger.rows)
    assert logger.rows[0]["details"]["task"] == "Crafting commands"


def test_state_tracking_prompt_and_trajectory_rendering():
    agent = make_agent(
        "scienceworld", "stateact", FakeLLM(), "P", state_tracking=True,
    )
    assert agent.prompt_order == [
        "goal", "location", "inventory", "thought", "action",
    ]

    react = make_agent(
        "scienceworld", "react", FakeLLM(), "P", state_tracking=True,
    )
    assert react.prompt_order == ["thought", "action"]

    trajectory = zero_shot.Trajectory(
        task="task",
        steps=[{
            "observation": "You are in the kitchen.",
            "action": "open fridge",
            "thought": "the water is inside",
            "state": {"goal": "boil water", "location": "kitchen",
                      "inventory": "none"},
        }],
        success=True,
    )
    learned = make_agent(
        "scienceworld", "stateact", FakeLLM(), "P",
        trajectories=[trajectory], state_tracking=True,
    )
    prompt = learned._examples_text()
    assert "location: kitchen" in prompt
    assert "inventory: none" in prompt
    assert "action: open fridge" in prompt


def test_textcraft_state_tracking_keys():
    agent = make_agent(
        "textcraft", "stateact", FakeLLM(), "P", state_tracking=True,
    )
    assert agent.prompt_order == ["goal", "inventory", "thought", "action"]

    standard = make_agent("textcraft", "stateact", FakeLLM(), "P")
    assert standard.prompt_order == ["goal", "thought", "action"]
