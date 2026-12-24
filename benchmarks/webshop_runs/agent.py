"""WebShop prompt and agent configuration.

WebShop uses the paper's ``<turn>`` history, stops on ``</turn>``, writes every
observation after the initial page as ``Observation: ...``, and makes a single
model call per step.
"""

from benchmarks.webshop_runs import prompts

KEYS = [
    "goal", "current_location", "current_selection", "thought", "action",
]
# Generic state-tracking ablation: `current_location`/`current_selection`
# renamed to `location`/`selection`.
STATEFUL_KEYS = ["goal", "location", "selection", "thought", "action"]
HISTORY_FORMAT = "turns"
STOP = ["</turn>"]
LLM_MODE = "completion"
LLM_MAX_TOKENS = 500
MAX_HISTORY_CHARS = 80000
TURN_OBSERVATION_PREFIX = "Observation: "


def prompt_order(agent_name, state_tracking=False):
    if agent_name in ("react", "agentbench"):
        return ["thought", "action"]
    if state_tracking:
        return list(STATEFUL_KEYS)
    return list(KEYS)


def system_prompt(agent_name, state_tracking=False):
    """The paper's full WebShop prompt (system text + one demonstration)."""
    if agent_name in ("react", "agentbench"):
        return prompts.REACT_EXAMPLES
    text = prompts.STATEACT_EXAMPLES
    if state_tracking:
        text = (
            text.replace("Current Location:", "Location:")
            .replace("Current Selection:", "Selection:")
        )
    return text


def configure(agent, agent_name):
    agent.max_history_chars = MAX_HISTORY_CHARS
    agent.max_turns = 1
    agent.fallback_to_raw = True
    return agent


def action_transform(action):
    return action
