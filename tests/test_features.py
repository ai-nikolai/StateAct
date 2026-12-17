"""Tests for retrieval (RAG), SFT trace recording, Reflexion and ADaPT."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from stateact import agents, zero_shot  # noqa: E402
from stateact.envs.base import BaseEnv  # noqa: E402
from stateact.retrieval import ExperienceStore, RuleStore, TfidfIndex  # noqa: E402
from stateact.sft import TraceRecorder  # noqa: E402


class FakeLLM:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.prompts = []

    def __call__(self, prompt, stop=None):
        self.prompts.append(prompt)
        return self.responses.pop(0) if self.responses else "action: wait"


class FakeEnv(BaseEnv):
    preamble = "ENV"
    domain = "test"

    def __init__(self, solve=False):
        super().__init__()
        self.solve = solve
        self.n = 0

    def reset(self):
        self.done = False
        self.reward = 0.0
        self.n = 0
        return "task observation"

    def step(self, action):
        self.n += 1
        won = self.solve and action == "solve"
        self.done = won or self.n >= 2
        self.reward = 1.0 if won else 0.0
        return "next observation"


def _trajectory(task, observation="", success=True):
    return zero_shot.Trajectory(
        task=task,
        steps=[{"observation": observation, "action": "a", "state": {}}],
        success=success,
    )


# -- retrieval ---------------------------------------------------------


def test_tfidf_index_ranks_similar_documents():
    index = TfidfIndex(
        ["put the apple in the fridge", "craft a map from paper"]
    )
    hits = index.nearest("I need to put an apple in the fridge", k=1)
    assert hits == ["put the apple in the fridge"]


def test_experience_store_returns_trajectories():
    kitchen = _trajectory("boil water", "You are in the kitchen.")
    crafting = _trajectory("craft a map", "Crafting commands: ...")
    store = ExperienceStore([kitchen, crafting])

    hits = store.nearest("the kitchen has a sink", k=1)

    assert hits == [kitchen]


def test_rule_store_returns_guidelines():
    store = RuleStore(
        ["check the price before buying", "select the right size option"]
    )
    hits = store.nearest("what price should I check", k=1)
    assert hits == ["check the price before buying"]


# -- SFT recording -----------------------------------------------------


def test_trace_recorder_writes_chat_messages(tmp_path):
    agent = agents.StateActAgent(llm=FakeLLM(), system_prompt="SYSTEM")
    agent.history = [
        {"role": "user", "content": "obs"},
        {"role": "assistant", "content": "action: look"},
    ]
    path = tmp_path / "traces.jsonl"
    TraceRecorder(str(path)).record(
        agent,
        {"success": True, "reward": 1.0, "steps": 1, "done": True},
        task="do the thing",
        domain="test",
    )

    payload = json.loads(path.read_text().strip())
    assert payload["messages"][0] == {"role": "system", "content": "SYSTEM"}
    assert payload["messages"][1] == {"role": "user", "content": "obs"}
    assert payload["success"] is True
    assert payload["task"] == "do the thing"


def test_run_logger_writes_traces(tmp_path):
    from stateact.results import RunLogger

    agent = agents.StateActAgent(llm=FakeLLM(), system_prompt="S")
    agent.history = [{"role": "user", "content": "obs"}]
    logger = RunLogger(
        "test", agent="a", model="m", trial="t",
        results_folder=str(tmp_path),
    )
    logger.log_trace(agent, {"success": False, "reward": 0.0, "steps": 0})

    assert (Path(logger.directory) / "traces.jsonl").exists()


# -- Reflexion ---------------------------------------------------------


def test_reflexion_reflection_is_carried_in_memory():
    llm = FakeLLM(["reflect on this", "action: a1"])
    base = agents.StateActAgent(llm=llm)
    agent = agents.ReflexionAgent(base, llm=llm)

    agent.reflect("failed observation", "bad action", reward=0.0)
    agent.run_step("next observation")

    prompt = llm.prompts[-1]
    assert "Memory / reflections:" in prompt
    assert "reflect on this" in prompt


def test_discover_reflexion_collects_reflections():
    class Agent:
        def __init__(self):
            self.reflections = []

        def reset(self, preserve_memory=False):
            pass

        def run_step(self, observation):
            return "wait", ""

        def reflect_trajectory(self, trajectory):
            self.reflections.append("r")

    agent = Agent()
    zero_shot.discover(
        agent, FakeEnv(solve=False), total_attempts=2, total_envs=1,
        strategy="reflexion", max_steps=1, annotate=False,
        extract_state=False,
    )

    assert len(agent.reflections) == 2


# -- RAG ---------------------------------------------------------------


def test_discover_rag_builds_experience_store():
    agent = agents.StateActAgent(
        llm=FakeLLM(["action: solve"] * 4), mode="zero-shot",
    )

    result = zero_shot.discover(
        agent, FakeEnv(solve=True), total_attempts=2, total_envs=1,
        strategy="rag", max_steps=1, annotate=False, extract_state=False,
    )

    assert result.metadata["strategy"] == "rag"
    assert isinstance(agent.retriever, ExperienceStore)
    assert len(agent.retriever) >= 1


def test_agent_prompt_includes_retrieved_experiences():
    trajectory = _trajectory("boil water", "You are in the kitchen.")
    llm = FakeLLM(["action: a1"])
    agent = agents.StateActAgent(
        llm=llm,
        example_trajectories="EXAMPLES",
        retriever=ExperienceStore([trajectory]),
    )

    agent.run_step("You are in the kitchen.")

    prompt = llm.prompts[0]
    assert "Relevant past experiences:" in prompt
    assert "EXAMPLES" in prompt


# -- ADaPT -------------------------------------------------------------


def test_adapt_agent_plans_after_stall():
    llm = FakeLLM(["1. open the fridge\n2. take the apple", "action: open fridge"])
    base = agents.StateActAgent(llm=llm)
    agent = agents.AdaptAgent(base, llm=llm, max_depth=1)

    action, _state = agent.run_step("Nothing happens.")

    assert action == "open fridge"
    assert "Suggested plan" in llm.prompts[-1]
    # The plan is static memory; it must not be appended to the observation
    # (that made ReAct agents answer in prose instead of acting).
    assert "Nothing happens.\n\nSuggested plan" not in llm.prompts[-1]
    assert base.memory == ""


def test_run_with_reflexion_reflects_once_per_failed_attempt():
    from benchmarks.run import run_with_reflexion

    llm = FakeLLM([
        "action: wait", "action: wait", "reflection A",
        "action: wait", "action: wait", "reflection B",
    ])
    env = FakeEnv(solve=False)
    args = SimpleNamespace(verbose=False)

    agent, record, _observation, reflections = run_with_reflexion(
        lambda observation: agents.StateActAgent(llm=llm),
        env, env.reset, max_steps=5, trials=2, args=args,
    )

    assert record["success"] is False
    assert reflections == ["reflection A", "reflection B"]
    assert len(agent.reflections) == 2          # not duplicated by the runner
    assert any("Task: task observation" in prompt for prompt in llm.prompts)


def test_reset_attempt_requests_same_task_when_supported():
    from benchmarks.run import _reset_attempt

    calls = []

    def reset(same_task=False):
        calls.append(same_task)
        return "obs"

    assert _reset_attempt(reset, same_task=True) == "obs"
    assert calls == [True]

    def plain_reset():
        return "plain"

    assert _reset_attempt(plain_reset, same_task=True) == "plain"


def test_webshop_env_forwards_same_task():
    from stateact.envs import WebshopEnv

    class Client:
        def __init__(self):
            self.calls = []

        def reset(self, same_task=False):
            self.calls.append(same_task)
            return "obs", {}

        def step(self, action):
            return "next", 0.0, False, {}

    client = Client()
    env = WebshopEnv(client=client)
    env.reset(same_task=True)
    assert client.calls == [True]


def test_discover_adapt_wraps_the_agent():
    result = zero_shot.discover(
        agents.StateActAgent(llm=FakeLLM(["action: wait"] * 4)),
        FakeEnv(solve=False), total_attempts=2, total_envs=1,
        strategy="adapt", max_steps=1, annotate=False, extract_state=False,
    )

    assert result.metadata["adapt_depth"] == 2


def test_prepare_agent_wraps_and_attaches_retriever():
    from benchmarks.run import prepare_agent

    base = agents.StateActAgent(llm=FakeLLM())
    store = ExperienceStore([])
    args = SimpleNamespace(adapt=True, adapt_depth=2, _retrieval_store=store)

    wrapped = prepare_agent(base, base.llm, args)

    assert isinstance(wrapped, agents.AdaptAgent)
    assert wrapped.base_agent is base
    assert base.retriever is store


# -- Deep analysis -----------------------------------------------------


def test_deep_analyst_distils_and_retrieves_rules():
    from stateact.deep_analysis import DeepAnalyst

    llm = FakeLLM([
        "What happened: failed to open fridge.\nRoot cause: searched without opening.",
        "- Always open the fridge before searching inside.\n- Verify the object before taking it.",
    ])
    analyst = DeepAnalyst(llm=llm)
    trajectory = _trajectory(
        "put a clean apple in the fridge", observation="fridge is closed",
        success=False,
    )

    record = analyst.analyze(trajectory)

    assert len(analyst.rules) == 2
    assert record["new_rules"] == analyst.rules
    assert len(llm.prompts) == 2
    assert "Diagnosis of the latest attempt" in llm.prompts[1]
    hits = analyst.retrieve("fridge apple")
    assert any("fridge" in rule for rule in hits)


def test_deep_analyst_deduplicates_rules():
    from stateact.deep_analysis import DeepAnalyst

    llm = FakeLLM([
        "diagnosis one",
        "- Open containers before searching.",
        "diagnosis two",
        "- Open containers before searching.",
    ])
    analyst = DeepAnalyst(llm=llm)
    trajectory = _trajectory("task", observation="obs", success=False)

    analyst.analyze(trajectory)
    analyst.analyze(trajectory)

    assert len(analyst.rules) == 1
    assert len(analyst.analyses) == 2


def test_discover_deep_analysis_injects_rules_and_records_metadata():
    llm = FakeLLM([
        "goal: g\naction: wait",
        "What happened: waited.\nRoot cause: did not solve.",
        "- For task observation, try the solve action.",
        "goal: g\naction: solve",
        "What happened: solved.\nSuccess factor: used solve.",
        "- Prefer the solve action when available.",
    ])
    agent = agents.StateActAgent(llm=llm, mode="zero-shot")
    result = zero_shot.discover(
        agent, FakeEnv(solve=True), total_attempts=2, total_envs=1,
        strategy="deep-analysis", max_steps=1, annotate=False,
        extract_state=False,
    )

    assert result.success_rate == 0.5
    assert len(result.metadata["deep_analysis_rules"]) == 2
    assert result.metadata["deep_analysis_analyses"] == 2
    assert any("Deep analysis insights:" in prompt for prompt in llm.prompts)
    # success reseeds the explorer like bootstrap
    assert result.attempts[1]["success"] is True


def test_zero_shot_variants_include_deep_analysis():
    from benchmarks import run_zero_shot

    assert "deep-analysis" in run_zero_shot.VARIANTS


def test_agent_examples_respect_character_budget():
    trajectories = [
        _trajectory(f"task {i}", observation="x" * 500)
        for i in range(20)
    ]
    agent = agents.StateActAgent(
        llm=FakeLLM(), trajectories=trajectories, max_examples_chars=2000,
    )
    rendered = agent._examples_text()
    assert rendered
    assert len(rendered) <= 2000
