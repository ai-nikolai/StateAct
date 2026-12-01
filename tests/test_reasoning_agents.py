"""Tests for the reasoning agents and main loop."""

import pytest

from stateact import agents
from stateact.envs import BaseEnv
from stateact.main_loop import main_loop


class FakeLLM:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.prompts = []

    def __call__(self, prompt, stop=None):
        self.prompts.append(prompt)
        return next(self.responses)


def test_react_agent_auto_ok_turn():
    llm = FakeLLM(["think: I should look around", "action: go north"])
    agent = agents.ReActAgent(llm=llm, max_turns=2)

    action, state = agent.run_step("You are in a room.")

    assert action == "go north"
    assert state == {"thought": "I should look around"}
    assert any(entry["role"] == "user" and entry["content"] == "OK."
               for entry in agent.history)
    assert "OK." in llm.prompts[1]


def test_react_agent_bare_action():
    agent = agents.ReActAgent(llm=FakeLLM(["look"]))
    assert agent.run_step("obs")[0] == "look"


def test_agentbench_agent():
    agent = agents.AgentBenchAgent(
        llm=FakeLLM(["THOUGHT: check the room\nACTION: look"])
    )
    action, state = agent.run_step("obs")
    assert action == "look"
    assert state == {"thought": "check the room"}


def test_stateact_string_agent():
    agent = agents.StateActAgent(
        llm=FakeLLM([
            "goal: find an apple\n"
            "current_location: kitchen\n"
            "thought: look in the fridge\n"
            "action: go to fridge 1"
        ]),
        format="string",
        prompt_order=["goal", "current_location", "thought", "action"],
    )
    action, state = agent.run_step("obs")
    assert action == "go to fridge 1"
    assert state["goal"] == "find an apple"
    assert state["current_location"] == "kitchen"
    assert state["thought"] == "look in the fridge"


def test_stateact_json_agent():
    agent = agents.StateActAgent(
        llm=FakeLLM([
            '```json\n{"goal": "find an apple", '
            '"thought": "check fridge", "action": "look"}\n```'
        ]),
        format="json",
        prompt_order=["goal", "thought", "action"],
    )
    action, state = agent.run_step("obs")
    assert action == "look"
    assert state == {"goal": "find an apple", "thought": "check fridge"}


def test_stateact_format_examples():
    agent = agents.StateActAgent(
        llm=FakeLLM(["goal: g\nthought: t\naction: a"]),
        format="string",
        prompt_order=["goal", "thought", "action"],
        example_trajectories=[
            {"goal": "g", "thought": "t", "action": "a"}
        ],
    )
    prompt = agent.build_prompt()
    assert "goal: g" in prompt
    assert "thought: t" in prompt


def test_agent_raises_without_action():
    agent = agents.ReActAgent(
        llm=FakeLLM(["think: still thinking", "think: again"]),
        max_turns=2,
    )
    with pytest.raises(RuntimeError, match="did not produce an action"):
        agent.run_step("obs")


class RecordingAgent:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.observations = []
        self.reset_count = 0
        self.finish_count = 0

    def run_step(self, observation):
        self.observations.append(observation)
        response = next(self.responses, ("look", ""))
        if isinstance(response, Exception):
            raise response
        return response

    def reset(self):
        self.reset_count += 1

    def finish_episode(self, **kwargs):
        self.finish_count += 1


def test_reflexion_adds_reflections_to_memory():
    llm = FakeLLM(["be more careful", "action: a1"])
    base = agents.StateActAgent(llm=llm)
    agent = agents.ReflexionAgent(base, llm=llm)

    agent.reflect("failed obs", "bad action", reward=0)
    agent.run_step("next obs")

    prompt = llm.prompts[-1]
    assert "Memory / reflections:" in prompt
    assert "be more careful" in prompt


def test_reflexion_finish_episode():
    base = RecordingAgent([])
    agent = agents.ReflexionAgent(base, llm=FakeLLM(["reflection"]))
    agent.finish_episode(reward=0, success=False)
    assert agent.reflections == ["reflection"]
    agent.finish_episode(reward=1, success=True)
    assert agent.reflections == ["reflection"]


def test_adapt_retries_with_plan():
    class FailingAgent:
        def __init__(self):
            self.calls = 0
            self.observations = []

        def run_step(self, observation):
            self.observations.append(observation)
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("no action")
            return "look", ""

        def reset(self):
            pass

    base = FailingAgent()
    agent = agents.AdaptAgent(base, llm=FakeLLM(["1. inspect"]), max_depth=1)
    action, state = agent.run_step("obs")
    assert action == "look"
    assert state == ""
    assert "Suggested plan" in base.observations[1]


class FakeEnv(BaseEnv):
    def __init__(self):
        super().__init__()
        self.steps = 0
        self.reset_count = 0

    def reset(self):
        self.reset_count += 1
        self.steps = 0
        self.done = False
        self.reward = 0.0
        self.info = {}
        return "start"

    def step(self, action):
        self.steps += 1
        self.reward = 1.0 if self.steps == 2 else 0.0
        self.done = self.steps >= 2
        return f"step-{self.steps}"


def test_main_loop_runs_episodes():
    agent = RecordingAgent([("a", ""), ("b", ""), ("c", ""), ("d", "")])
    env = FakeEnv()
    results = main_loop(agent, env, num_runs=2, max_steps=10)

    assert len(results) == 2
    assert all(result["steps"] == 2 for result in results)
    assert all(result["success"] for result in results)
    assert agent.reset_count == 2
    assert agent.finish_count == 2


def test_main_loop_preserve_context():
    agent = RecordingAgent([("a", "")])
    env = FakeEnv()
    main_loop(agent, env, num_runs=1, preserve_context=True)
    assert agent.reset_count == 0


@pytest.mark.parametrize(
    "agent_cls,response_template",
    [
        (agents.ReActAgent, "action: {action}"),
        (agents.AgentBenchAgent, "ACTION: {action}"),
        (agents.StateActAgent, "goal: g\naction: {action}"),
    ],
)
@pytest.mark.parametrize(
    "keep_n,should_have,should_not_have",
    [
        (-1, ("obs-one", "obs-two", "obs-three"), ()),
        (0, ("obs-three",), ("obs-one", "obs-two")),
        (1, ("obs-two", "obs-three"), ("obs-one",)),
    ],
)
def test_keep_n_context(agent_cls, response_template, keep_n,
                        should_have, should_not_have):
    llm = FakeLLM([
        response_template.format(action="a1"),
        response_template.format(action="a2"),
        response_template.format(action="a3"),
    ])
    agent = agent_cls(
        llm=llm,
        example_trajectories="EXAMPLE_TRAJECTORY",
        keep_n_context=keep_n,
    )

    agent.run_step("obs-one")
    agent.run_step("obs-two")
    agent.run_step("obs-three")

    prompt = llm.prompts[2]
    assert "EXAMPLE_TRAJECTORY" in prompt
    for text in should_have:
        assert text in prompt
    for text in should_not_have:
        assert text not in prompt


def test_default_keep_all_context():
    llm = FakeLLM(["action: a1", "action: a2"])
    agent = agents.ReActAgent(llm=llm, example_trajectories="EX")
    agent.run_step("obs-one")
    agent.run_step("obs-two")
    assert "obs-one" in llm.prompts[1]
    assert "EX" in llm.prompts[1]


def test_raw_history_format_matches_paper_prompt():
    llm = FakeLLM(["action: a1", "action: a2"])
    agent = agents.StateActAgent(
        llm=llm,
        system_prompt="PROMPT",
        format_instructions="",
        history_format="raw",
    )

    agent.run_step("obs-one")
    agent.run_step("obs-two")

    prompt = llm.prompts[1]
    assert "Observation:" not in prompt
    assert "Interaction:" not in prompt
    assert prompt.rstrip().endswith(">")
    assert "obs-one\n>action: a1\nobs-two\n>" in prompt


def test_raw_history_rejects_unknown_format():
    with pytest.raises(ValueError):
        agents.StateActAgent(llm=FakeLLM([]), history_format="chat")


def test_run_episode_records_agent_error_instead_of_raising():
    from stateact.main_loop import run_episode

    class BrokenAgent:
        def run_step(self, observation):
            raise RuntimeError("model returned no action")

        def reset(self):
            pass

    record = run_episode(BrokenAgent(), FakeEnv(), max_steps=5)

    assert record["success"] is False
    assert record["steps"] == 0
    assert "model returned no action" in record["error"]


def test_run_episode_records_env_error_instead_of_raising():
    from stateact.main_loop import run_episode

    class BadEnv(FakeEnv):
        def step(self, action):
            raise AssertionError("invalid action")

    record = run_episode(RecordingAgent([("a", "")]), BadEnv(), max_steps=5)

    assert record["success"] is False
    assert "invalid action" in record["error"]


def test_raw_history_strips_echoed_prompt_marker():
    llm = FakeLLM(["action: a1", "  >action: a2"])
    agent = agents.StateActAgent(
        llm=llm,
        system_prompt="PROMPT",
        format_instructions="",
        history_format="raw",
    )

    agent.run_step("obs-one")
    action, _state = agent.run_step("obs-two")

    assert action == "a2"
    prompt = llm.prompts[1]
    assert ">>action: a2" not in prompt
    assert "obs-one\n>action: a1\nobs-two\n>" in prompt


def test_react_agent_strips_echoed_action_marker():
    llm = FakeLLM(["think: search the room.", "> go to drawer 1"])
    agent = agents.ReActAgent(
        llm=llm, system_prompt="PROMPT", format_instructions="",
        history_format="raw",
    )

    action, _state = agent.run_step("You are in a room.")

    assert action == "go to drawer 1"


def test_turns_history_format_wraps_each_message():
    llm = FakeLLM(["Action: search[q]", "Action: click[Buy Now]"])
    agent = agents.ReActAgent(
        llm=llm,
        system_prompt="PROMPT",
        format_instructions="",
        history_format="turns",
        stop=["</turn>"],
    )

    action, _state = agent.run_step("obs-one")
    assert action == "search[q]"
    agent.run_step("obs-two")

    prompt = llm.prompts[1]
    assert "<turn>\nobs-one\n</turn>" in prompt
    assert "<turn>\nAction: search[q]\n</turn>" in prompt
    assert prompt.endswith("<turn>")


def test_agent_exposes_step_responses():
    llm = FakeLLM(["think: look around", "action: look"])
    agent = agents.ReActAgent(llm=llm)

    agent.run_step("obs")

    assert len(agent.last_step_responses) == 2
    assert agent.last_response == "action: look"


def test_run_episode_stop_hook_ends_and_marks_success():
    from stateact.main_loop import run_episode

    class ClaimingAgent:
        last_step_responses = ["goal: g\naction: None\nTask Completed!"]

        def run_step(self, observation):
            return "None", ""

        def reset(self):
            pass

    def stop_when(agent, observation, env):
        text = " ".join(agent.last_step_responses).lower()
        if "task completed" in text:
            env.success = True
            return True
        return False

    record = run_episode(
        ClaimingAgent(), FakeEnv(), max_steps=10, stop_when=stop_when,
    )

    assert record["steps"] == 1
    assert record["success"] is True


def test_raw_prompt_can_end_without_marker_and_fall_back():
    llm = FakeLLM(["prose response with no action"])
    agent = agents.StateActAgent(
        llm=llm,
        system_prompt="PROMPT",
        format_instructions="",
        history_format="raw",
        trailing_prompt="",
        fallback_to_raw=True,
        max_turns=1,
    )

    action, _state = agent.run_step("obs-one")

    assert action == "prose response with no action"
    assert llm.prompts[0].endswith("obs-one\n")


def test_prompt_order_is_validated():
    with pytest.raises(ValueError):
        agents.StateActAgent(llm=FakeLLM([]), prompt_order=[])
    with pytest.raises(ValueError):
        agents.StateActAgent(
            llm=FakeLLM([]), prompt_order=["goal", "goal", "action"],
        )


def test_run_episode_applies_action_transform():
    from stateact.main_loop import run_episode

    class RecordingEnv(BaseEnv):
        def __init__(self):
            super().__init__()
            self.actions = []

        def reset(self):
            self.done = False
            self.reward = 0.0
            return "obs"

        def step(self, action):
            self.actions.append(action)
            self.done = True
            self.reward = 1.0
            return "done"

    class Agent:
        def run_step(self, observation):
            return "put pan 1 on countertop 2", ""

        def reset(self):
            pass

    env = RecordingEnv()
    run_episode(
        Agent(), env, max_steps=2,
        action_transform=lambda action: action.replace(" on ", " in/on "),
    )

    assert env.actions == ["put pan 1 in/on countertop 2"]


def test_zero_shot_discovery_applies_action_transform():
    from stateact import zero_shot

    class RecordingEnv(BaseEnv):
        def __init__(self):
            super().__init__()
            self.actions = []

        def reset(self):
            self.done = False
            self.reward = 0.0
            return "obs"

        def step(self, action):
            self.actions.append(action)
            self.done = True
            self.reward = 1.0
            return "done"

    class Agent:
        def run_step(self, observation):
            return "put pan 1 on countertop 2", ""

        def reset(self):
            pass

    env = RecordingEnv()
    zero_shot.discover(
        Agent(), env, total_attempts=1, total_envs=1, max_steps=1,
        annotate=False, extract_state=False,
        action_transform=lambda action: action.replace(" on ", " in/on "),
    )

    assert env.actions == ["put pan 1 in/on countertop 2"]


def test_turns_format_prefixes_observations_after_the_first():
    llm = FakeLLM(["Action: search[q]", "Action: click[Buy Now]"])
    agent = agents.ReActAgent(
        llm=llm, system_prompt="PROMPT", format_instructions="",
        history_format="turns", stop=["</turn>"],
        turn_observation_prefix="Observation: ",
    )

    agent.run_step("init page")
    agent.run_step("search results")

    prompt = llm.prompts[1]
    assert "<turn>\ninit page\n</turn>" in prompt
    assert "<turn>\nObservation: search results\n</turn>" in prompt


def test_history_character_budget_drops_oldest_pairs():
    llm = FakeLLM(["action: a1", "action: a2", "action: a3"])
    agent = agents.StateActAgent(
        llm=llm, system_prompt="P", format_instructions="",
        history_format="raw", max_history_chars=120,
    )

    agent.run_step("x" * 80)
    agent.run_step("y" * 80)
    agent.run_step("z" * 80)

    prompt = llm.prompts[-1]
    assert "z" * 80 in prompt
    assert "y" * 80 not in prompt
    assert "x" * 80 not in prompt


def test_history_budget_always_keeps_the_current_step():
    llm = FakeLLM(["action: a1"])
    agent = agents.StateActAgent(
        llm=llm, system_prompt="P", format_instructions="",
        history_format="raw", max_history_chars=10,
    )

    agent.run_step("current-observation")

    assert "current-observation" in llm.prompts[0]
