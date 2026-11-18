"""Run ReAct / AgentBench / StateAct on a benchmark with the StateAct library.

Examples
--------
    python benchmarks/run.py --benchmark alfworld --agent react \
        --model Qwen/Qwen2.5-14B-Instruct --url http://localhost:8000/v1

    python benchmarks/run.py --benchmark scienceworld --agent stateact --smoke

The model endpoint must be an OpenAI-compatible HTTP server (for example a
local vLLM server).
"""

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
ALFWORLD_DIR = REPO_ROOT / "benchmarks" / "alfworld_runs"
for path in (str(REPO_ROOT), str(ALFWORLD_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

from stateact import (  # noqa: E402
    AgentBenchAgent,
    LLM,
    ReActAgent,
    StateActAgent,
)
from stateact.envs import (  # noqa: E402
    AlfworldEnv,
    ScienceWorldEnv,
    TextcraftEnv,
    WebshopEnv,
)
from stateact.main_loop import run_episode  # noqa: E402
from stateact.results import RunLogger  # noqa: E402

from benchmarks.textcraft_runs import prompts as textcraft_prompts  # noqa: E402
from benchmarks.webshop_runs import prompts as webshop_prompts  # noqa: E402


AGENTS = ("react", "agentbench", "stateact", "stateact-json")

ALFWORLD_KEYS = [
    "goal", "current_location", "current_inventory", "locations_visited",
    "thought", "action",
]
WEBSHOP_KEYS = [
    "goal", "current_location", "current_selection", "thought", "action",
]
TEXTCRAFT_KEYS = ["goal", "thought", "action"]
TEXTCRAFT_STATEFUL_KEYS = ["goal", "inventory", "thought", "action"]


def alfworld_action(action):
    """ALFWorld's put-action grammar correction from the original runner."""
    from stateact.parsing import transform_put_action

    corrected, _changed = transform_put_action(
        action, transform_to_move_syntax=True
    )
    return corrected


def configure_benchmark_agent(agent, benchmark, name):
    """Match the original paper runners' parsing behaviour.

    ALFWorld's prompt ends right after the observation (no trailing ">"), and
    StateAct made a single model call per step; a response without ``action:``
    was sent to the environment as-is instead of ending the episode.
    """
    if benchmark == "alfworld":
        agent.trailing_prompt = ""
        agent.fallback_to_raw = True
        if name in ("stateact", "stateact-json"):
            agent.max_turns = 1
    elif benchmark == "textcraft" and name in ("stateact", "stateact-json"):
        agent.max_turns = 1
        agent.fallback_to_raw = True
    elif benchmark == "webshop":
        agent.max_turns = 1
        agent.fallback_to_raw = True
    return agent


def make_agent(name, llm, examples, prompt_order, keep_n_context,
               system_prompt="", format_instructions=None,
               history_format="labelled", stop=None):
    common = dict(
        llm=llm, example_trajectories=examples, prompt_order=prompt_order,
        keep_n_context=keep_n_context, system_prompt=system_prompt,
        history_format=history_format,
    )
    if format_instructions is not None:
        common["format_instructions"] = format_instructions
    if stop is not None:
        common["stop"] = stop
    if name == "react":
        return ReActAgent(**common)
    if name == "agentbench":
        return AgentBenchAgent(**common)
    if name == "stateact":
        return StateActAgent(format="string", **common)
    if name == "stateact-json":
        return StateActAgent(format="json", **common)
    raise ValueError(f"Unknown agent: {name}")


def warn_on_error(index, record):
    """Print episode failures; the loop keeps going."""
    if record.get("error"):
        print(f"warning: episode {index} ended early: {record['error'][:300]}")


def dump_episode(args, benchmark, index, agent, record):
    """Write the agent history for a failed episode, for debugging."""
    if not args.dump_history:
        return
    if record["success"] and not record.get("error"):
        return
    import json
    from pathlib import Path

    out_dir = Path(args.dump_history)
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "benchmark": benchmark,
        "agent": args.agent,
        "model": args.model,
        "env_idx": index,
        "record": {k: v for k, v in record.items() if k != "observation"},
        "last_observation": record.get("observation"),
        "history": getattr(agent, "history", []),
    }
    path = out_dir / f"{benchmark}_{args.agent}_{index:04d}.json"
    path.write_text(json.dumps(payload, indent=2))


def run_alfworld(args, llm):
    from prompt_builders import generate_prompt_from_example, get_prompt_example

    env = AlfworldEnv(
        args.split or "ood_test",
        config_path=args.config,
    )
    logger = RunLogger(
        "alfworld", agent=args.agent, model=args.model, trial=args.trial_name,
        results_folder=args.results_folder, split=args.split or "ood_test",
        num_envs=args.num_envs,
    )
    prompt_agent = (
        args.agent if args.agent in ("react", "agentbench") else "stateact"
    )
    prompt_order = (
        ["thought", "action"] if prompt_agent in ("react", "agentbench")
        else ALFWORLD_KEYS
    )

    for offset in range(args.num_envs):
        observation = env.reset()
        env_type = env.info.get("env_type", "put")
        _name, examples, base_prompt, count = get_prompt_example(
            prompt_agent, env_type, [1, 0], 1,
            generate_prompt=True,
            keys_to_use=ALFWORLD_KEYS if prompt_agent == "stateact" else [],
        )
        # Use the full paper prompt (base prompt + examples + task message) as
        # the agent's static context; the interaction history is appended after
        # it, exactly like the original ALFWorld runner.
        full_prompt = generate_prompt_from_example(
            examples, number_of_examples=count, base_prompt=base_prompt,
            return_raw_prompt=True,
        )
        agent = make_agent(
            args.agent, llm, "", prompt_order, args.keep_n_context,
            system_prompt=full_prompt, format_instructions="",
            history_format="raw",
        )
        configure_benchmark_agent(agent, "alfworld", args.agent)
        record = run_episode(
            agent, env, max_steps=args.max_steps,
            observation=observation, reset=False, verbose=args.verbose,
            action_transform=alfworld_action,
        )
        warn_on_error(args.start + offset, record)
        dump_episode(args, "alfworld", args.start + offset, agent, record)
        logger.log_episode(
            env_idx=args.start + offset, env_type=env_type,
            success=record["success"], reward=record["reward"],
            steps=record["steps"], error=record["error"] or "",
            done=record["done"], details={"env_type": env_type},
        )
    return logger.finish()


def run_webshop(args, llm):
    from benchmarks.webshop_runs.env import WebshopClient

    client = WebshopClient(args.webshop_url, session_prefix=args.trial_name)
    env = WebshopEnv(client)
    full_prompt = (
        webshop_prompts.REACT_EXAMPLES if args.agent in ("react", "agentbench")
        else webshop_prompts.STATEACT_EXAMPLES
    )
    prompt_order = ["thought", "action"] if args.agent in ("react", "agentbench") else WEBSHOP_KEYS
    logger = RunLogger(
        "webshop", agent=args.agent, model=args.model, trial=args.trial_name,
        results_folder=args.results_folder, split=args.webshop_url,
        num_envs=args.num_envs,
    )
    for offset in range(args.num_envs):
        observation = env.reset()
        agent = make_agent(
            args.agent, llm, "", prompt_order, args.keep_n_context,
            system_prompt=full_prompt, format_instructions="",
            history_format="turns", stop=["</turn>"],
        )
        configure_benchmark_agent(agent, "webshop", args.agent)
        record = run_episode(
            agent, env, max_steps=args.max_steps,
            observation=observation, reset=False, verbose=args.verbose,
        )
        warn_on_error(args.start + offset, record)
        dump_episode(args, "webshop", args.start + offset, agent, record)
        logger.log_episode(
            env_idx=args.start + offset,
            success=record["success"], reward=record["reward"],
            steps=record["steps"], error=record["error"] or "",
            done=record["done"],
        )
    return logger.finish()


def textcraft_prompt_order(agent, state_tracking=False):
    """Prompt keys for TextCraft; state tracking adds the inventory."""
    if agent in ("react", "agentbench"):
        return ["thought", "action"]
    if state_tracking:
        return TEXTCRAFT_STATEFUL_KEYS
    return TEXTCRAFT_KEYS


def textcraft_stop(agent, observation, env):
    """End the episode when the agent claims completion.

    The original TextCraft runner counted "Task Completed!" as success; the
    environment only signals done when the crafted item matches its goal, and
    some goals are reported by name, so the two disagree.
    """
    text = " ".join(getattr(agent, "last_step_responses", [])).lower()
    if "task completed" in text:
        env.success = True
        return True
    if "task failed" in text:
        env.success = False
        return True
    return False


def run_textcraft(args, llm):
    env = TextcraftEnv()
    full_prompt = (
        textcraft_prompts.REACT_EXAMPLES
        if args.agent in ("react", "agentbench")
        else textcraft_prompts.STATEACT_EXAMPLES
    )
    prompt_order = textcraft_prompt_order(
        args.agent, getattr(args, "state_tracking", False)
    )
    logger = RunLogger(
        "textcraft", agent=args.agent, model=args.model, trial=args.trial_name,
        results_folder=args.results_folder, split=f"depth={args.max_depth}",
        num_envs=args.num_envs,
    )
    for offset in range(args.num_envs):
        env_idx = args.start + offset
        observation = env.reset(seed=env_idx)
        agent = make_agent(
            args.agent, llm, "", prompt_order, args.keep_n_context,
            system_prompt=full_prompt, format_instructions="",
            history_format="raw",
        )
        configure_benchmark_agent(agent, "textcraft", args.agent)
        record = run_episode(
            agent, env, max_steps=args.max_steps,
            observation=observation, reset=False, verbose=args.verbose,
            stop_when=textcraft_stop,
        )
        warn_on_error(env_idx, record)
        dump_episode(args, "textcraft", env_idx, agent, record)
        logger.log_episode(
            env_idx=env_idx,
            success=record["success"], reward=record["reward"],
            steps=record["steps"], error=record["error"] or "",
            done=record["done"], details={"task": env.task[:500]},
        )
    return logger.finish()


SW_STATEFUL_KEYS = [
    "goal", "location", "inventory", "thought", "action",
]


def scienceworld_prompt(agent, state_tracking=False):
    """Return (base_prompt, prompt_order, format_instructions)."""
    from benchmarks.scienceworld_runs import prompts as scienceworld_prompts

    if agent in ("react", "agentbench"):
        return scienceworld_prompts.REACT_PROMPT, ["thought", "action"], ""
    prompt_order = (
        list(SW_STATEFUL_KEYS) if state_tracking
        else ["goal", "thought", "action"]
    )
    return scienceworld_prompts.STATEACT_PROMPT, prompt_order, None


def run_scienceworld(args, llm):
    from benchmarks.scienceworld_runs import splits as scienceworld_splits

    env = ScienceWorldEnv(
        env_step_limit=args.max_steps,
    )
    split = args.split or "all"
    available = set(env.env.get_task_names())
    tasks = [
        task for task in scienceworld_splits.tasks_for(split)
        if task in available
    ]
    if args.smoke:
        tasks = tasks[:1]
        variations = 1
    else:
        variations = args.scienceworld_variations

    logger = RunLogger(
        "scienceworld", agent=args.agent, model=args.model,
        trial=args.trial_name, results_folder=args.results_folder,
        split=f"{split},variations={variations}",
        num_envs=len(tasks) * variations,
    )
    episode_index = 0
    for task in tasks:
        for variation in range(variations):
            observation = env.reset(task_name=task, variation=variation)
            observation = env.describe(observation)
            base_prompt, prompt_order, format_instructions = (
                scienceworld_prompt(
                    args.agent,
                    state_tracking=getattr(args, "state_tracking", False),
                )
            )
            agent = make_agent(
                args.agent, llm, "", prompt_order, args.keep_n_context,
                system_prompt=base_prompt,
                format_instructions=format_instructions,
            )
            record = run_episode(
                agent, env, max_steps=args.max_steps,
                observation=observation, reset=False, verbose=args.verbose,
            )
            warn_on_error(episode_index, record)
            dump_episode(args, "scienceworld", episode_index, agent, record)
            logger.log_episode(
                env_idx=episode_index,
                env_type=task,
                success=record["success"], reward=record["reward"],
                steps=record["steps"], error=record["error"] or "",
                done=record["done"],
                details={"task": task, "variation": variation, "score": env.score},
            )
            episode_index += 1
    return logger.finish()


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", required=True,
                        choices=["alfworld", "webshop", "textcraft", "scienceworld"])
    parser.add_argument("--agent", required=True, choices=AGENTS)
    parser.add_argument("--model", required=True)
    parser.add_argument("--url", default=os.environ.get("STATEACT_LLM_URL"),
                        help="OpenAI-compatible base/full URL")
    parser.add_argument("--api-key-env", default=None)
    parser.add_argument("--keep-n-context", type=int, default=-1)
    parser.add_argument("--num-envs", type=int, default=None)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--max-steps", type=int, default=None)
    parser.add_argument("--max-depth", type=int, default=1,
                        help="TextCraft ADaPT depth (metadata only here)")
    parser.add_argument(
        "--split", default=None,
        help="ALFWorld split (ood_test, ...) or ScienceWorld split "
             "(train, test, all; default all)",
    )
    parser.add_argument("--config", default=None, help="ALFWorld config path")
    parser.add_argument("--webshop-url", default="http://127.0.0.1:3000")
    parser.add_argument("--scienceworld-variations", type=int, default=1)
    parser.add_argument("--smoke", action="store_true",
                        help="One ScienceWorld task/variation")
    parser.add_argument("--trial-name", required=True)
    parser.add_argument("--results-folder", default=None)
    parser.add_argument("--state-tracking", action="store_true",
                        help="StateAct tracks environment state: "
                             "goal/location/inventory on ScienceWorld or "
                             "goal/inventory on TextCraft")
    parser.add_argument("--dump-history", default=None,
                        help="Write failed episodes' histories to this folder")
    parser.add_argument("--verbose", action="store_true")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    defaults = {
        "alfworld": (134, 50),
        "webshop": (100, 15),
        "textcraft": (100, 40),
        "scienceworld": (0, 100),
    }
    default_envs, default_steps = defaults[args.benchmark]
    if args.num_envs is None:
        args.num_envs = default_envs
    if args.max_steps is None:
        args.max_steps = default_steps
    if args.results_folder is None:
        args.results_folder = str(
            REPO_ROOT / "benchmarks" / f"{args.benchmark}_runs" / "results"
        )

    llm = LLM(
        args.model, url=args.url, api_key_env=args.api_key_env,
        max_tokens=2000,
    )
    runners = {
        "alfworld": run_alfworld,
        "webshop": run_webshop,
        "textcraft": run_textcraft,
        "scienceworld": run_scienceworld,
    }
    result = runners[args.benchmark](args, llm)
    print(result)
    return result


if __name__ == "__main__":
    main()
