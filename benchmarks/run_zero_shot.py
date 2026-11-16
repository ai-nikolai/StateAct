"""Zero-shot discovery experiments on ScienceWorld.

Three variants, each run for ReAct and StateAct:

``zero-shot``
    No discovery. Evaluate the zero-shot agent on the test split.
``simple``
    ``zero_shot.discover(..., strategy="simple")`` on the fixed six train
    tasks, then evaluate the agent seeded with the successful trajectories.
``bootstrap``
    Same, but the explorer is reseeded with each success while discovering.

Example::

    python benchmarks/run_zero_shot.py \
        --agent stateact --variant bootstrap \
        --model Qwen/Qwen2.5-14B-Instruct --url http://127.0.0.1:8000/v1 \
        --trial-name sw_bootstrap_stateact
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
from stateact.envs import ScienceWorldEnv  # noqa: E402
from stateact.main_loop import run_episode  # noqa: E402
from stateact.results import RunLogger  # noqa: E402

from benchmarks.preambles import get_preamble  # noqa: E402
from benchmarks.scienceworld_runs import splits  # noqa: E402

AGENTS = ("react", "stateact")
VARIANTS = ("zero-shot", "simple", "bootstrap")

STATEACT_KEYS = ["goal", "thought", "action"]


def make_agent(name, llm, system_prompt, trajectories=None, zero_shot=False):
    """Build the benchmark agent used for exploration and evaluation."""
    common = {
        "llm": llm,
        "system_prompt": system_prompt,
        "trajectories": trajectories,
    }
    if zero_shot:
        common["mode"] = "zero-shot"
    if name == "react":
        return ReActAgent(**common)
    if name == "stateact":
        return StateActAgent(
            format="string", prompt_order=STATEACT_KEYS, **common
        )
    raise ValueError(f"Unknown agent: {name}")


def discovery_reset(tasks, variations):
    """Reset over the fixed discovery tasks and rotate variations by pass."""

    def reset(env, index, attempt):
        task = tasks[index % len(tasks)]
        variation = (attempt // len(tasks)) % variations
        observation = env.reset(task_name=task, variation=variation)
        return env.describe(observation)

    return reset


def evaluate(agent_factory, env, tasks, variations, logger, max_steps,
             verbose=False):
    """Evaluate ``agent_factory()`` on every task/variation."""
    index = 0
    for task in tasks:
        for variation in range(variations):
            observation = env.reset(task_name=task, variation=variation)
            observation = env.describe(observation)
            agent = agent_factory()
            record = run_episode(
                agent, env, max_steps=max_steps, observation=observation,
                reset=False, verbose=verbose,
            )
            logger.log_episode(
                env_idx=index,
                env_type=task,
                success=record["success"],
                reward=record["reward"],
                steps=record["steps"],
                error=record["error"] or "",
                done=record["done"],
                details={
                    "task": task,
                    "variation": variation,
                    "score": env.score,
                },
            )
            index += 1


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", required=True, choices=AGENTS)
    parser.add_argument("--variant", required=True, choices=VARIANTS)
    parser.add_argument("--model", required=True)
    parser.add_argument("--url", default=os.environ.get("STATEACT_LLM_URL"))
    parser.add_argument("--api-key-env", default=None)
    parser.add_argument("--attempts", type=int, default=18)
    parser.add_argument("--train-envs", type=int, default=6)
    parser.add_argument("--discovery-variations", type=int, default=3)
    parser.add_argument("--variations", type=int, default=5)
    parser.add_argument("--max-steps", type=int, default=100)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--trial-name", required=True)
    parser.add_argument("--results-folder", default=None)
    parser.add_argument("--verbose", action="store_true")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.results_folder is None:
        args.results_folder = str(
            REPO_ROOT / "benchmarks" / "scienceworld_runs" / "results"
            / "zero_shot"
        )

    llm = LLM(
        args.model, url=args.url, api_key_env=args.api_key_env,
        max_tokens=2000,
    )
    env = ScienceWorldEnv(env_step_limit=args.max_steps)
    env.preamble = get_preamble("scienceworld")

    successful = []
    discovery = None
    if args.variant != "zero-shot":
        discovery_tasks = splits.discovery_tasks()[: args.train_envs]
        explorer = make_agent(
            args.agent, llm, env.preamble, zero_shot=True,
        )
        discovery = zero_shot.discover(
            explorer,
            env,
            total_attempts=args.attempts,
            total_envs=args.train_envs,
            strategy=args.variant,
            max_steps=args.max_steps,
            reset_env=discovery_reset(
                discovery_tasks, args.discovery_variations
            ),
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

    test_tasks = splits.tasks_for("test")
    logger = RunLogger(
        "scienceworld",
        agent=f"{args.agent}-{args.variant}",
        model=args.model,
        trial=args.trial_name,
        results_folder=args.results_folder,
        split=f"test,variations={args.variations}",
        num_envs=len(test_tasks) * args.variations,
    )

    def agent_factory():
        return make_agent(
            args.agent, llm, env.preamble,
            trajectories=successful or None,
            zero_shot=not successful,
        )

    evaluate(
        agent_factory, env, test_tasks, args.variations, logger,
        args.max_steps, verbose=args.verbose,
    )
    result = logger.finish(
        details={
            "variant": args.variant,
            "seed": args.seed,
            "attempts": args.attempts if args.variant != "zero-shot" else 0,
            "train_envs": args.train_envs if args.variant != "zero-shot" else 0,
            "discovery_tasks": (
                splits.discovery_tasks()[: args.train_envs]
                if args.variant != "zero-shot" else []
            ),
            "trajectories": len(successful),
        },
    )
    print(json.dumps(result, indent=2))
    env.close()
    return result


if __name__ == "__main__":
    main()
