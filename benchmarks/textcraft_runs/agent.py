"""TextCraft prompt and agent configuration.

The paper prompt shows ``goal``/``inventory``/``think``/``action``; the state
tracking variant makes the inventory an explicit output key. Success is
environment-scored (crafted the goal), never the model's completion claim.
"""

from benchmarks.textcraft_runs import prompts

KEYS = ["goal", "thought", "action"]
STATEFUL_KEYS = ["goal", "inventory", "thought", "action"]
HISTORY_FORMAT = "raw"
STOP = None
LLM_MODE = "completion"
LLM_MAX_TOKENS = 150
MAX_HISTORY_CHARS = 80000
ASSISTANT_PREFIX = "> "
HISTORY_SEPARATOR = "\n\n"
TURN_OBSERVATION_PREFIX = ""


def prompt_order(agent_name, state_tracking=False):
    if agent_name in ("react", "agentbench"):
        return ["thought", "action"]
    if state_tracking:
        return list(STATEFUL_KEYS)
    return list(KEYS)


def system_prompt(agent_name):
    if agent_name in ("react", "agentbench"):
        return prompts.REACT_EXAMPLES
    return prompts.STATEACT_EXAMPLES


def configure(agent, agent_name):
    agent.max_history_chars = MAX_HISTORY_CHARS
    agent.assistant_prefix = ASSISTANT_PREFIX
    # Original runner: StateAct uses blank lines between turns, ReAct single
    # newlines (``prompt += f' {action}\n{observation}\n>'``).
    agent.history_separator = (
        HISTORY_SEPARATOR if agent_name in ("stateact", "stateact-json") else "\n"
    )
    if agent_name in ("stateact", "stateact-json"):
        agent.max_turns = 1
        agent.fallback_to_raw = True
    return agent


def action_transform(action):
    return action
