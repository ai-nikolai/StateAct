"""Zero-shot discovery experiments, for every benchmark.

Three variants per agent:

``zero-shot``
    No discovery. Evaluate the zero-shot agent on the benchmark's test set.
``simple``
    Run ``zero_shot.discover(..., strategy="simple")`` on the train split, then
    evaluate the agent seeded with the successful trajectories.
``bootstrap``
    Same, but the explorer is reseeded with each success while discovering.

Example::

    python benchmarks/run_zero_shot.py \
        --benchmark alfworld --agent stateact --variant bootstrap \
        --model Qwen/Qwen2.5-14B-Instruct --url http://127.0.0.1:8000/v1 \
        --trial-name zw_alfworld_bootstrap_stateact
"""

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from stateact import LLM, ReActAgent, StateActAgent, zero_shot  # noqa: E402
from stateact.envs import (  # noqa: E402
    AlfworldEnv,
    ScienceWorldEnv,
    TextcraftEnv,
    WebshopEnv,
)
from stateact.main_loop import run_episode  # noqa: E402
from stateact.results import RunLogger  # noqa: E402

from benchmarks.preambles import get_preamble  # noqa: E402
from benchmarks.scienceworld_runs import splits as scienceworld_splits  # noqa: E402

BENCHMARKS = ("alfworld", "webshop", "textcraft", "scienceworld")
AGENTS = ("react", "stateact")
VARIANTS = ("zero-shot", "simple", "bootstrap")

ALFWORLD_KEYS = [
    "goal", "current_location", "current_inventory", "locations_visited",
    "thought", "action",
]
WEBSHOP_KEYS = [
    "goal", "current_location", "current_selection", "thought", "action",
]
AGENT_KEYS = ["goal", "thought", "action"]
STATEFUL_KEYS = {
    "scienceworld": ["goal", "location", "inventory", "thought", "action"],
    "textcraft": ["goal", "inventory", "thought", "action"],
}

DEFAULTS = {
    "alfworld": {"max_steps": 50, "eval_envs": 134, "keep_n_context": 15},
    "webshop": {"max_steps": 15, "eval_envs": 100, "keep_n_context": 10},
    "textcraft": {"max_steps": 40, "eval_envs": 100, "keep_n_context": 15},
    "scienceworld": {"max_steps": 100, "eval_envs": 30, "keep_n_context": 15},
}

AGENT_CONFIG = {
    "alfworld": {
        "prompt_order": ALFWORLD_KEYS, "history_format": "raw",
    },
    "webshop": {
        "prompt_order": WEBSHOP_KEYS, "history_format": "turns",
        "stop": ["</turn>"],
    },
    "textcraft": {
        "prompt_order": AGENT_KEYS, "history_format": "raw",
    },
    "scienceworld": {
        "prompt_order": AGENT_KEYS, "history_format": "labelled",
    },
}

# TextCraft discovery seeds; the paper's evaluation uses 0-99.
TEXTCRAFT_DISCOVERY_SEED = 100


def make_agent(benchmark, name, llm, system_prompt, trajectories=None,
               zero_shot=False, state_tracking=False, keep_n_context=-1):
    """Build the benchmark agent used for exploration and evaluation."""
    config = AGENT_CONFIG[benchmark]
    prompt_order = config["prompt_order"]
    if state_tracking and name == "stateact":
        prompt_order = STATEFUL_KEYS.get(benchmark, prompt_order)
    common = {
        "llm": llm,
        "system_prompt": system_prompt,
        "trajectories": trajectories,
        "prompt_order": prompt_order,
        "history_format": config["history_format"],
        "keep_n_context": keep_n_context,
    }
    if config.get("stop"):
        common["stop"] = config["stop"]
    if zero_shot:
        common["mode"] = "zero-shot"
    if name == "react":
        common["prompt_order"] = ["thought", "action"]
        agent = ReActAgent(**common)
    elif name == "stateact":
        agent = StateActAgent(format="string", **common)
    else:
        raise ValueError(f"Unknown agent: {name}")
    from benchmarks.run import configure_benchmark_agent

    return configure_benchmark_agent(agent, benchmark, name)


def build_env(benchmark, args, split=None, prefix=None):
    """Build the environment used for discovery or evaluation."""
    if benchmark == "alfworld":
        return AlfworldEnv(split or args.train_split or "train")
    if benchmark == "webshop":
        from benchmarks.webshop_runs.env import WebshopClient

        client = WebshopClient(
            args.webshop_url,
            session_prefix=prefix or f"{args.trial_name}_eval",
        )
        return WebshopEnv(client)
    if benchmark == "textcraft":
        return TextcraftEnv()
    if benchmark == "scienceworld":
        return ScienceWorldEnv(env_step_limit=args.max_steps)
    raise ValueError(f"Unknown benchmark: {benchmark}")


def discovery_reset(benchmark, args):
    """Return the ``reset_env(env, index, attempt)`` hook for discovery."""
    if benchmark == "textcraft":
        def reset(env, index, attempt):
            seed = TEXTCRAFT_DISCOVERY_SEED + (index % args.train_envs)
            return env.reset(seed=seed)

        return reset

    if benchmark == "scienceworld":
        tasks = scienceworld_splits.discovery_tasks()[: args.train_envs]

        def reset(env, index, attempt):
            task = tasks[index % len(tasks)]
            variation = (attempt // len(tasks)) % args.discovery_variations
            observation = env.reset(task_name=task, variation=variation)
            return env.describe(observation)

        return reset

    def reset(env, index, attempt):
        return env.reset()

    return reset


def evaluation_episodes(benchmark, env, args):
    """Yield ``(env_idx, env_type, observation, details)`` for the test set."""
    if benchmark == "alfworld":
        for index in range(args.eval_envs):
            observation = env.reset()
            yield (
                index, env.info.get("env_type", "unknown"), observation,
                {"env_type": env.info.get("env_type", "unknown")},
            )
        return

    if benchmark == "webshop":
        for index in range(args.eval_envs):
            yield index, "", env.reset(), {}
        return

    if benchmark == "textcraft":
        for index in range(args.eval_envs):
            observation = env.reset(seed=index)
            yield index, "", observation, {"task": env.task[:500]}
        return

    if benchmark == "scienceworld":
        index = 0
        for task in scienceworld_splits.tasks_for("test"):
            for variation in range(args.variations):
                observation = env.reset(task_name=task, variation=variation)
                yield (
                    index, task, env.describe(observation),
                    {"task": task, "variation": variation},
                )
                index += 1
        return

    raise ValueError(f"Unknown benchmark: {benchmark}")


def evaluation_size(benchmark, args):
    if benchmark == "scienceworld":
        return len(scienceworld_splits.tasks_for("test")) * args.variations
    return args.eval_envs


def action_transform(benchmark):
    if benchmark != "alfworld":
        return None
    from benchmarks.run import alfworld_action

    return alfworld_action


def stop_hook(benchmark):
    # TextCraft success is environment-scored: the model's "Task Completed!"
    # claims fire on sub-goals and must not end the episode or count as wins.
    return None


def evaluate(agent_factory, env, benchmark, args, logger):
    """Evaluate ``agent_factory()`` on the benchmark's test set."""
    for index, env_type, observation, details in evaluation_episodes(
        benchmark, env, args
    ):
        agent = agent_factory()
        record = run_episode(
            agent, env, max_steps=args.max_steps, observation=observation,
            reset=False, verbose=args.verbose, stop_when=stop_hook(benchmark),
            action_transform=action_transform(benchmark),
        )
        if benchmark == "scienceworld":
            details["score"] = env.score
        logger.log_episode(
            env_idx=index,
            env_type=env_type,
            success=record["success"],
            reward=record["reward"],
            steps=record["steps"],
            error=record["error"] or "",
            done=record["done"],
            details=details,
        )


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", default="scienceworld", choices=BENCHMARKS)
    parser.add_argument("--agent", required=True, choices=AGENTS)
    parser.add_argument("--variant", required=True, choices=VARIANTS)
    parser.add_argument("--model", required=True)
    parser.add_argument("--url", default=os.environ.get("STATEACT_LLM_URL"))
    parser.add_argument("--api-key-env", default=None)
    parser.add_argument("--attempts", type=int, default=18)
    parser.add_argument("--train-envs", type=int, default=6)
    parser.add_argument("--discovery-variations", type=int, default=3)
    parser.add_argument("--variations", type=int, default=5)
    parser.add_argument("--eval-envs", type=int, default=None)
    parser.add_argument("--max-steps", type=int, default=None)
    parser.add_argument("--train-split", default=None)
    parser.add_argument("--eval-split", default=None)
    parser.add_argument("--webshop-url", default="http://127.0.0.1:3000")
    parser.add_argument("--keep-n-context", type=int, default=None,
                        help="Interaction pairs kept in the prompt (defaults "
                             "per benchmark to stay under the context limit)")
    parser.add_argument("--state-tracking", action="store_true",
                        help="Annotate trajectories with a state and ask "
                             "StateAct to track goal/location/inventory")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--trial-name", required=True)
    parser.add_argument("--results-folder", default=None)
    parser.add_argument("--verbose", action="store_true")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    defaults = DEFAULTS[args.benchmark]
    if args.eval_envs is None:
        args.eval_envs = defaults["eval_envs"]
    if args.max_steps is None:
        args.max_steps = defaults["max_steps"]
    if args.keep_n_context is None:
        args.keep_n_context = defaults["keep_n_context"]
    if args.results_folder is None:
        args.results_folder = str(
            REPO_ROOT / "benchmarks" / f"{args.benchmark}_runs" / "results"
            / "zero_shot"
        )

    llm = LLM(
        args.model, url=args.url, api_key_env=args.api_key_env,
        max_tokens=2000,
    )
    preamble = get_preamble(args.benchmark)

    successful = []
    if args.variant != "zero-shot":
        discovery_env = build_env(
            args.benchmark, args, prefix=f"{args.trial_name}_disc",
        )
        discovery_env.preamble = preamble
        explorer = make_agent(
            args.benchmark, args.agent, llm, preamble, zero_shot=True,
            state_tracking=args.state_tracking,
            keep_n_context=args.keep_n_context,
        )
        discovery = zero_shot.discover(
            explorer,
            discovery_env,
            total_attempts=args.attempts,
            total_envs=args.train_envs,
            strategy=args.variant,
            max_steps=args.max_steps,
            extract_state=True if args.state_tracking else "auto",
            action_transform=action_transform(args.benchmark),
            reset_env=discovery_reset(args.benchmark, args),
            verbose=args.verbose,
        )
        successful = discovery.successful
        out_dir = Path(args.results_folder) / args.trial_name
        out_dir.mkdir(parents=True, exist_ok=True)
        discovery.save(str(out_dir / "discovery.json"))
        print(
            f"discovery: {discovery['success_rate']:.2f} success, "
            f"{len(successful)}/{len(discovery.trajectories)} trajectories kept"
        )

    eval_split = args.eval_split or (
        "ood_test" if args.benchmark == "alfworld" else "test"
    )
    eval_env = build_env(
        args.benchmark, args, split=eval_split,
        prefix=f"{args.trial_name}_eval",
    )
    eval_env.preamble = preamble
    logger = RunLogger(
        args.benchmark,
        agent=f"{args.agent}-{args.variant}",
        model=args.model,
        trial=args.trial_name,
        results_folder=args.results_folder,
        split=eval_split,
        num_envs=evaluation_size(args.benchmark, args),
    )

    def agent_factory():
        return make_agent(
            args.benchmark, args.agent, llm, preamble,
            trajectories=successful or None,
            zero_shot=not successful,
            state_tracking=args.state_tracking,
            keep_n_context=args.keep_n_context,
        )

    evaluate(agent_factory, eval_env, args.benchmark, args, logger)
    result = logger.finish(
        details={
            "variant": args.variant,
            "seed": args.seed,
            "attempts": args.attempts if args.variant != "zero-shot" else 0,
            "train_envs": args.train_envs if args.variant != "zero-shot" else 0,
            "trajectories": len(successful),
            "state_tracking": bool(args.state_tracking),
        },
    )
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    main()
