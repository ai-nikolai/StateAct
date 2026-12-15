"""Smoke tests for the benchmark runner wiring."""

from types import SimpleNamespace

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
    from benchmarks.scienceworld_runs import agent as sw_agent

    base, order, fmt = sw_agent.system_prompt("stateact", state_tracking=True)
    assert order == sw_agent.STATEFUL_KEYS
    assert "Specified time" in base
    assert fmt is None

    _base, order, _fmt = sw_agent.system_prompt(
        "stateact", state_tracking=False
    )
    assert order == ["goal", "thought", "action"]

    _base, order, _fmt = sw_agent.system_prompt("react", state_tracking=True)
    assert order == ["thought", "action"]


def test_benchmark_agent_configuration_matches_the_paper_runners():
    from benchmarks.alfworld_runs import agent as alfworld_agent
    from benchmarks.textcraft_runs import agent as textcraft_agent
    from benchmarks.webshop_runs import agent as webshop_agent

    stateact = make_agent("stateact", FakeLLM(), "", ["goal", "action"], -1)
    alfworld_agent.configure(stateact, "stateact")
    assert stateact.trailing_prompt == ""
    assert stateact.max_turns == 1
    assert stateact.fallback_to_raw is True
    assert stateact.max_history_chars == alfworld_agent.MAX_HISTORY_CHARS

    react = make_agent("react", FakeLLM(), "", ["thought", "action"], -1)
    alfworld_agent.configure(react, "react")
    assert react.trailing_prompt == ""
    assert react.max_turns == 3
    assert react.fallback_to_raw is True

    textcraft = make_agent("stateact", FakeLLM(), "", ["goal", "action"], -1)
    textcraft_agent.configure(textcraft, "stateact")
    assert textcraft.max_turns == 1
    assert textcraft.trailing_prompt == ">"

    webshop = make_agent("react", FakeLLM(), "", ["thought", "action"], -1)
    webshop_agent.configure(webshop, "react")
    assert webshop.max_turns == 1
    assert webshop.fallback_to_raw is True


def test_textcraft_prompt_order_with_state_tracking():
    from benchmarks.textcraft_runs import agent as textcraft_agent

    assert textcraft_agent.prompt_order("stateact") == textcraft_agent.KEYS
    assert textcraft_agent.prompt_order(
        "stateact", state_tracking=True
    ) == textcraft_agent.STATEFUL_KEYS
    assert textcraft_agent.STATEFUL_KEYS == [
        "goal", "inventory", "thought", "action",
    ]
    assert textcraft_agent.prompt_order("react", state_tracking=True) == [
        "thought", "action",
    ]


def test_alfworld_put_action_correction():
    from benchmarks.alfworld_runs import agent as alfworld_agent

    assert alfworld_agent.action_transform("put pan 1 on countertop 2") == (
        "move pan 1 to countertop 2"
    )
    assert alfworld_agent.action_transform(
        "put pan 1 in/on countertop 2"
    ) == "move pan 1 to countertop 2"
    assert alfworld_agent.action_transform(
        "take pan 1 from stoveburner 2"
    ) == "take pan 1 from stoveburner 2"



def test_textcraft_assistant_prefix_matches_the_demonstrations():
    from benchmarks.textcraft_runs import agent as textcraft_agent

    agent = make_agent(
        "stateact", FakeLLM(), "", ["goal", "thought", "action"], -1,
        system_prompt="P", format_instructions="", history_format="raw",
    )
    textcraft_agent.configure(agent, "stateact")
    agent.history.append({"role": "user", "content": "obs"})
    agent.history.append(
        {"role": "assistant", "content": "goal: g\nthought: t\naction: inventory"}
    )

    prompt = agent.build_prompt()

    assert "> goal: g" in prompt
    assert ">goal:" not in prompt
    assert "\n\n> goal: g" in prompt


def test_benchmark_llm_modes_match_the_paper_runners():
    from benchmarks.alfworld_runs import agent as alfworld_agent
    from benchmarks.textcraft_runs import agent as textcraft_agent
    from benchmarks.webshop_runs import agent as webshop_agent

    assert alfworld_agent.LLM_MODE == "chat"
    assert textcraft_agent.LLM_MODE == "completion"
    assert textcraft_agent.LLM_MAX_TOKENS == 150
    assert webshop_agent.LLM_MODE == "completion"
    assert webshop_agent.LLM_MAX_TOKENS == 500


def test_alfworld_generic_state_tracking_prompt():
    from benchmarks.alfworld_runs import agent as alfworld_agent

    assert alfworld_agent.prompt_order("stateact", True) == [
        "goal", "location", "inventory", "thought", "action",
    ]
    prompt = alfworld_agent.build_prompt("clean", "stateact", True)
    assert "location:" in prompt
    assert "inventory:" in prompt
    assert "current_location" not in prompt
    assert "locations_visited" not in prompt


def test_webshop_generic_state_tracking_prompt():
    from benchmarks.webshop_runs import agent as webshop_agent

    assert webshop_agent.prompt_order("stateact", True) == [
        "goal", "location", "selection", "thought", "action",
    ]
    prompt = webshop_agent.system_prompt("stateact", True)
    assert "Location:" in prompt
    assert "Selection:" in prompt
    assert "Current Location:" not in prompt
    assert "Current Selection:" not in prompt


def test_pbs_jobs_forward_feature_flags():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    library = (root / "scripts" / "pbs" / "library_a100.pbs").read_text()
    for flag in ("--adapt", "--reflexion-trials", "--retrieval-memory",
                 "--state-tracking"):
        assert flag in library, flag
    zero_shot = (root / "scripts" / "pbs" / "zero_shot_a100.pbs").read_text()
    assert "--adapt-depth" in zero_shot


def test_alfworld_exact_stateact_history_layout():
    from benchmarks.alfworld_runs import agent as alfworld_agent
    from benchmarks.run import make_agent

    seen = []

    class RecordingLLM:
        def __call__(self, prompt, stop=None):
            seen.append((prompt, stop))
            return "goal: g\nthought: t\naction: look"

    agent = make_agent(
        "stateact", RecordingLLM(), "",
        alfworld_agent.prompt_order("stateact", False), -1,
        system_prompt=alfworld_agent.build_prompt("clean", "stateact", False),
        format_instructions="",
        history_format=alfworld_agent.HISTORY_FORMAT,
    )
    alfworld_agent.configure(agent, "stateact")
    alfworld_agent.configure_prompt_format(agent, "stateact")

    agent.run_step("initial observation")
    agent.run_step("next observation")
    first, second = seen[0][0], seen[1][0]

    assert first.endswith("initial observation\n")
    assert ">goal: g\nthought: t\naction: look\n\nnext observation\n" in second
    assert seen[0][1] == ["\n\n"]


def test_textcraft_prompt_contains_completion_instruction_and_separators():
    from benchmarks.textcraft_runs import agent as textcraft_agent, prompts
    from stateact.agents import ReActAgent, StateActAgent

    instruction = "Now here is a different goal."
    assert instruction in prompts.REACT_EXAMPLES
    assert instruction in prompts.STATEACT_EXAMPLES
    assert prompts.STATEACT_EXAMPLES.endswith("task failed!\n")

    state = StateActAgent(lambda *a, **k: "action: x", system_prompt="S")
    react = ReActAgent(lambda *a, **k: "action: x", system_prompt="S")
    textcraft_agent.configure(state, "stateact")
    textcraft_agent.configure(react, "react")
    assert state.history_separator == "\n\n"
    assert react.history_separator == "\n"


def test_prompt_runner_defaults_to_paper_prompt_keys():
    from benchmarks.run import wants_state

    assert wants_state(SimpleNamespace(agent="stateact"),
                       default_for_stateact=False) is False
    assert wants_state(
        SimpleNamespace(agent="stateact", state_tracking=True),
        default_for_stateact=False,
    ) is True
    assert wants_state(
        SimpleNamespace(agent="stateact", no_state_tracking=True),
        default_for_stateact=False,
    ) is False


def test_webshop_runner_uses_fixed_goal_session_ids():
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[1] / "benchmarks" / "run.py"
    ).read_text()
    assert 'session_prefix=f"{args.trial_name}_fixed"' in source
