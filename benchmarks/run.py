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
import json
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

AGENTS = ("react", "agentbench", "stateact", "stateact-json")


def benchmark_agent_module(benchmark):
    """The benchmark's prompt/agent configuration module."""
    import importlib

    return importlib.import_module(f"benchmarks.{benchmark}_runs.agent")


def make_agent(name, llm, examples, prompt_order, keep_n_context,
               system_prompt="", format_instructions=None,
               history_format="labelled", stop=None,
               turn_observation_prefix=""):
    common = dict(
        llm=llm, example_trajectories=examples, prompt_order=prompt_order,
        keep_n_context=keep_n_context, system_prompt=system_prompt,
        history_format=history_format,
        turn_observation_prefix=turn_observation_prefix,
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


def wants_state(args, default_for_stateact=True):
    """StateAct tracks state by default; ``--no-state-tracking`` opts out.

    ALFWorld and WebShop already carry the paper's state keys in their
    default prompts, so their prompt-based runners pass
    ``default_for_stateact=False``: the paper prompt is the default and the
    generic-key ablation is opt-in via ``--state-tracking``.
    """
    if getattr(args, "no_state_tracking", False):
        return False
    if getattr(args, "state_tracking", False):
        return True
    if not default_for_stateact:
        return False
    return getattr(args, "agent", "") in ("stateact", "stateact-json")


def reflexion_trials(args):
    return max(1, int(getattr(args, "reflexion_trials", 1) or 1))


def _reset_attempt(reset, same_task=False):
    """Reset the env, asking for the same task when the env supports it."""
    if same_task:
        try:
            return reset(same_task=True)
        except TypeError:
            pass
    return reset()


def run_with_reflexion(build_agent, env, reset, max_steps, trials, args,
                       action_transform=None):
    """Run up to ``trials`` attempts carrying reflections between them.

    The agent is rebuilt per attempt (so ALFWorld's per-task prompt stays
    matched); reflections are injected into its memory.
    """
    from stateact.agents import ReflexionAgent

    reflections = []
    agent = None
    record = None
    observation = ""
    for attempt in range(trials):
        observation = _reset_attempt(reset, same_task=attempt > 0)
        agent = build_agent(observation)
        if trials > 1:
            wrapper = ReflexionAgent(
                agent, llm=getattr(agent, "llm", None)
            )
            wrapper.reflections = list(reflections)
            # The first observation carries the task description; keep it for
            # the reflection prompt instead of reflecting on the last one only.
            wrapper.task = str(observation)
            wrapper._sync_memory()
            agent = wrapper
        record = run_episode(
            agent, env, max_steps=max_steps, observation=observation,
            reset=False, verbose=args.verbose,
            action_transform=action_transform,
        )
        # ``run_episode`` calls ``finish_episode`` on the wrapper, which already
        # writes a reflection for a failed attempt. Reflecting again here would
        # duplicate entries (and previously crashed on the ``success`` kwarg).
        reflections = list(getattr(agent, "reflections", reflections))
        if record["success"] or attempt == trials - 1:
            break
    return agent, record, observation, reflections


def prepare_agent(agent, llm, args):
    """Wrap with ADaPT and/or attach a retrieval memory when requested."""
    from stateact.agents import AdaptAgent

    if getattr(args, "adapt", False):
        agent = AdaptAgent(
            agent, llm=llm, max_depth=getattr(args, "adapt_depth", 2)
        )
    store = getattr(args, "_retrieval_store", None)
    if store is not None:
        base = agent
        while hasattr(base, "base_agent") and base.base_agent is not None:
            base = base.base_agent
        base.retriever = store
    return agent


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
    from benchmarks.alfworld_runs import agent as alfworld_agent

    env = AlfworldEnv(
        args.split or "ood_test",
        config_path=args.config,
    )
    logger = RunLogger(
        "alfworld", agent=args.agent, model=args.model, trial=args.trial_name,
        results_folder=args.results_folder, split=args.split or "ood_test",
        num_envs=args.num_envs,
    )
    state_tracking = wants_state(args, default_for_stateact=False)
    prompt_order = alfworld_agent.prompt_order(args.agent, state_tracking)
    trials = reflexion_trials(args)

    for offset in range(args.num_envs):
        def build_agent(observation):
            env_type = env.info.get("env_type", "put")
            full_prompt = alfworld_agent.build_prompt(
                env_type, args.agent, state_tracking=state_tracking,
            )
            candidate = make_agent(
                args.agent, llm, "", prompt_order, args.keep_n_context,
                system_prompt=full_prompt, format_instructions="",
                history_format=alfworld_agent.HISTORY_FORMAT,
            )
            alfworld_agent.configure(candidate, args.agent)
            alfworld_agent.configure_prompt_format(candidate, args.agent)
            return prepare_agent(candidate, llm, args)

        agent, record, task, _reflections = run_with_reflexion(
            build_agent, env, env.reset, args.max_steps, trials, args,
            action_transform=alfworld_agent.action_transform,
        )
        env_type = env.info.get("env_type", "put")
        warn_on_error(args.start + offset, record)
        dump_episode(args, "alfworld", args.start + offset, agent, record)
        logger.log_trace(agent, record, task=task,
                         metadata={"env_type": env_type})
        logger.log_episode(
            env_idx=args.start + offset, env_type=env_type,
            success=record["success"], reward=record["reward"],
            steps=record["steps"], error=record["error"] or "",
            done=record["done"], details={"env_type": env_type},
        )
    return logger.finish()


def run_webshop(args, llm):
    from benchmarks.webshop_runs import agent as webshop_agent
    from benchmarks.webshop_runs.env import WebshopClient

    # The paper runner used ``fixed_<env_idx>`` session ids, which make the
    # WebShop server pick goal ``env_idx`` deterministically (paired across
    # agents and runs). Without "fixed" the goal is random per reset.
    client = WebshopClient(
        args.webshop_url, session_prefix=f"{args.trial_name}_fixed"
    )
    env = WebshopEnv(client)
    state_tracking = wants_state(args, default_for_stateact=False)
    full_prompt = webshop_agent.system_prompt(args.agent, state_tracking)
    prompt_order = webshop_agent.prompt_order(args.agent, state_tracking)
    trials = reflexion_trials(args)
    logger = RunLogger(
        "webshop", agent=args.agent, model=args.model, trial=args.trial_name,
        results_folder=args.results_folder, split=args.webshop_url,
        num_envs=args.num_envs,
    )
    for offset in range(args.num_envs):
        def build_agent(observation):
            candidate = make_agent(
                args.agent, llm, "", prompt_order, args.keep_n_context,
                system_prompt=full_prompt, format_instructions="",
                history_format=webshop_agent.HISTORY_FORMAT,
                stop=webshop_agent.STOP,
                turn_observation_prefix=(
                    webshop_agent.TURN_OBSERVATION_PREFIX
                ),
            )
            webshop_agent.configure(candidate, args.agent)
            return prepare_agent(candidate, llm, args)

        agent, record, task, _reflections = run_with_reflexion(
            build_agent, env, env.reset, args.max_steps, trials, args,
        )
        warn_on_error(args.start + offset, record)
        dump_episode(args, "webshop", args.start + offset, agent, record)
        logger.log_trace(agent, record, task=task)
        logger.log_episode(
            env_idx=args.start + offset,
            success=record["success"], reward=record["reward"],
            steps=record["steps"], error=record["error"] or "",
            done=record["done"],
        )
    return logger.finish()


def run_textcraft(args, llm):
    from benchmarks.textcraft_runs import agent as textcraft_agent

    env = TextcraftEnv()
    state_tracking = wants_state(args)
    full_prompt = textcraft_agent.system_prompt(args.agent)
    prompt_order = textcraft_agent.prompt_order(args.agent, state_tracking)
    trials = reflexion_trials(args)
    logger = RunLogger(
        "textcraft", agent=args.agent, model=args.model, trial=args.trial_name,
        results_folder=args.results_folder, split=f"depth={args.max_depth}",
        num_envs=args.num_envs,
    )
    for offset in range(args.num_envs):
        env_idx = args.start + offset

        def build_agent(observation):
            candidate = make_agent(
                args.agent, llm, "", prompt_order, args.keep_n_context,
                system_prompt=full_prompt, format_instructions="",
                history_format=textcraft_agent.HISTORY_FORMAT,
            )
            textcraft_agent.configure(candidate, args.agent)
            return prepare_agent(candidate, llm, args)

        def reset():
            observation = env.reset(seed=env_idx)
            return observation

        agent, record, task, _reflections = run_with_reflexion(
            build_agent, env, reset, args.max_steps, trials, args,
        )
        task = env.task
        warn_on_error(env_idx, record)
        dump_episode(args, "textcraft", env_idx, agent, record)
        logger.log_trace(agent, record, task=task)
        logger.log_episode(
            env_idx=env_idx,
            success=record["success"], reward=record["reward"],
            steps=record["steps"], error=record["error"] or "",
            done=record["done"], details={"task": env.task[:500]},
        )
    return logger.finish()


def run_scienceworld(args, llm):
    from benchmarks.scienceworld_runs import agent as scienceworld_agent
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
    state_tracking = wants_state(args)
    trials = reflexion_trials(args)
    base_prompt, prompt_order, format_instructions = (
        scienceworld_agent.system_prompt(
            args.agent, state_tracking=state_tracking,
        )
    )

    def build_agent(observation):
        candidate = make_agent(
            args.agent, llm, "", prompt_order, args.keep_n_context,
            system_prompt=base_prompt,
            format_instructions=format_instructions,
        )
        return prepare_agent(candidate, llm, args)

    episode_index = 0
    for task in tasks:
        for variation in range(variations):
            def reset(task=task, variation=variation):
                observation = env.reset(
                    task_name=task, variation=variation
                )
                return env.describe(observation)

            agent, record, observation, _reflections = run_with_reflexion(
                build_agent, env, reset, args.max_steps, trials, args,
            )
            warn_on_error(episode_index, record)
            dump_episode(args, "scienceworld", episode_index, agent, record)
            logger.log_trace(agent, record, task=observation,
                             metadata={"task": task, "variation": variation})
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
    parser.add_argument("--reflexion-trials", type=int, default=1,
                        help="Attempts per environment for Reflexion")
    parser.add_argument("--no-state-tracking", action="store_true",
                        help="Disable StateAct's default state tracking")
    parser.add_argument("--adapt", action="store_true",
                        help="Wrap the agent in ADaPT (decompose on stalls)")
    parser.add_argument("--adapt-depth", type=int, default=2)
    parser.add_argument("--retrieval-memory", default=None,
                        help="Discovery JSON whose successful trajectories "
                             "seed an in-context RAG store")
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

    args._retrieval_store = None
    if args.retrieval_memory:
        from stateact.retrieval import ExperienceStore

        with open(args.retrieval_memory) as handle:
            memory = json.load(handle)
        trajectories = (
            memory.get("successful") or memory.get("trajectories") or []
        )
        args._retrieval_store = ExperienceStore(trajectories)

    agent_config = benchmark_agent_module(args.benchmark)
    llm = LLM(
        args.model, url=args.url, api_key_env=args.api_key_env,
        mode=agent_config.LLM_MODE,
        max_tokens=agent_config.LLM_MAX_TOKENS,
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
