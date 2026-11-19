"""ScienceWorld prompt and agent configuration.

Prompt-based evaluation uses AgentBoard's ReAct prompt or the command grammar
with StateAct's output format. The state tracking variant adds
``location``/``inventory`` to the output keys.
"""

from benchmarks.scienceworld_runs import prompts

KEYS = ["goal", "thought", "action"]
STATEFUL_KEYS = ["goal", "location", "inventory", "thought", "action"]
HISTORY_FORMAT = "labelled"
STOP = None
LLM_MODE = "chat"
LLM_MAX_TOKENS = 2000
MAX_HISTORY_CHARS = 80000
TURN_OBSERVATION_PREFIX = ""


def prompt_order(agent_name, state_tracking=False):
    if agent_name in ("react", "agentbench"):
        return ["thought", "action"]
    if state_tracking:
        return list(STATEFUL_KEYS)
    return list(KEYS)


def system_prompt(agent_name, state_tracking=False):
    """Return ``(base_prompt, prompt_order, format_instructions)``."""
    if agent_name in ("react", "agentbench"):
        return prompts.REACT_PROMPT, ["thought", "action"], ""
    return (
        prompts.STATEACT_PROMPT,
        prompt_order(agent_name, state_tracking),
        None,
    )


def configure(agent, agent_name):
    agent.max_history_chars = MAX_HISTORY_CHARS
    return agent


def action_transform(action):
    return action
