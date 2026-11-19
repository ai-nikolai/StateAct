"""WebShop prompt and agent configuration.

WebShop uses the paper's ``<turn>`` history, stops on ``</turn>``, writes every
observation after the initial page as ``Observation: ...``, and makes a single
model call per step.
"""

from benchmarks.webshop_runs import prompts

KEYS = [
    "goal", "current_location", "current_selection", "thought", "action",
]
STATEFUL_KEYS = None
HISTORY_FORMAT = "turns"
STOP = ["</turn>"]
LLM_MODE = "completion"
LLM_MAX_TOKENS = 500
MAX_HISTORY_CHARS = 80000
TURN_OBSERVATION_PREFIX = "Observation: "


def prompt_order(agent_name, state_tracking=False):
    if agent_name in ("react", "agentbench"):
        return ["thought", "action"]
    return list(KEYS)


def system_prompt(agent_name):
    """The paper's full WebShop prompt (system text + one demonstration)."""
    if agent_name in ("react", "agentbench"):
        return prompts.REACT_EXAMPLES
    return prompts.STATEACT_EXAMPLES


def configure(agent, agent_name):
    agent.max_history_chars = MAX_HISTORY_CHARS
    agent.max_turns = 1
    agent.fallback_to_raw = True
    return agent


def action_transform(action):
    return action
