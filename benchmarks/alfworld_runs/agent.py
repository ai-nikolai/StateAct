"""ALFWorld prompt and agent configuration.

The paper's ALFWorld prompt has no trailing cue, the environment's placement
grammar must be corrected, and StateAct makes one model call per step.
"""

KEYS = [
    "goal", "current_location", "current_inventory", "locations_visited",
    "thought", "action",
]
STATEFUL_KEYS = None
HISTORY_FORMAT = "raw"
STOP = None
LLM_MODE = "chat"
LLM_MAX_TOKENS = 2000
MAX_HISTORY_CHARS = 60000
TURN_OBSERVATION_PREFIX = ""

PROMPT_IDS = [1, 0]
PROMPT_VERSION = 1


def prompt_agent(agent_name):
    """Which ALFWorld prompt family to use for ``agent_name``."""
    if agent_name in ("react", "agentbench"):
        return agent_name
    return "stateact"


def prompt_order(agent_name, state_tracking=False):
    if agent_name in ("react", "agentbench"):
        return ["thought", "action"]
    return list(KEYS)


def build_prompt(env_type, agent_name="stateact"):
    """Return the full paper prompt for this ALFWorld task type."""
    from prompt_builders import generate_prompt_from_example, get_prompt_example

    family = prompt_agent(agent_name)
    _name, examples, base, count = get_prompt_example(
        family, env_type, PROMPT_IDS, PROMPT_VERSION,
        generate_prompt=True,
        keys_to_use=KEYS if family == "stateact" else [],
    )
    return generate_prompt_from_example(
        examples, number_of_examples=count, base_prompt=base,
        return_raw_prompt=True,
    )


def configure(agent, agent_name):
    agent.max_history_chars = MAX_HISTORY_CHARS
    """Apply the paper runner's prompt/parsing behaviour."""
    agent.trailing_prompt = ""
    agent.fallback_to_raw = True
    if agent_name in ("stateact", "stateact-json"):
        agent.max_turns = 1
    return agent


def action_transform(action):
    """ALFWorld expects ``move X to Y`` placement commands."""
    from stateact.parsing import transform_put_action

    corrected, _changed = transform_put_action(
        action, transform_to_move_syntax=True
    )
    return corrected
