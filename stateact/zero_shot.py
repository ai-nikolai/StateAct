"""Discover trajectories by letting a zero-shot agent explore an environment.

The usual experiment loop is::

    train_env = ...                      # e.g. the ALFWorld "train" split
    explorer = StateActAgent(llm, mode="zero-shot",
                             system_prompt=train_env.preamble)
    found = zero_shot.discover(explorer, train_env, total_attempts=20,
                               total_envs=10, strategy="bootstrap")
    agent = StateActAgent(llm, trajectories=found.successful)
    main_loop(agent, train_env, num_runs=10)
    # ... evaluate ``agent`` on the test split

Strategies
----------
``simple``
    Run ``total_attempts`` episodes, each from a fresh ``env.reset()``. Nothing
    is fed back into the agent, so ``total_envs`` is only metadata.
``bootstrap``
    Run ``total_attempts`` episodes over ``total_envs`` environment indices
    (``attempt % total_envs``). Every successful trajectory is immediately
    added to the explorer's own examples, so later attempts are conditioned on
    what worked earlier (STaR-style bootstrapping). Requires
    ``total_attempts >= total_envs``.
``reflexion``
    Like bootstrap (round-robin envs), but failed attempts trigger a verbal
    reflection (Reflexion) that is carried in the agent's memory instead of
    being appended to the observation.
``adapt``
    Round-robin attempts with an ADaPT wrapper: when an observation signals a
    failed action, the model decomposes the remaining task and the attempt is
    retried with the plan (up to ``adapt_depth``).
``rag``
    Round-robin attempts with a TF-IDF experience store: every success is added
    to the store, and the explorer retrieves the most similar past trajectories
    for the current observation (in-context RAG).
``deep-analysis`` (alias ``deep_analysis``)
    Like bootstrap (successes condition the explorer), but every attempt is
    also given a deep two-stage post-mortem: diagnose the trajectory, then
    distil new general guidelines into a guideline store. Relevant guidelines
    are retrieved for each observation and injected into the explorer's
    memory. Distilled rules are recorded in ``result.metadata``.

``discover`` returns *all* trajectories (successes and failures); use
``result.successful`` to seed the next agent.
"""

import json
import time
from dataclasses import dataclass, field

from stateact.main_loop import _success

__all__ = ["Trajectory", "DiscoveryResult", "discover"]


ANNOTATE_PROMPT = """\
You are annotating one step of an agent's attempt in a text-based environment.

Task:
{task}

Observation before the action:
{observation}

Action taken:
{action}

The attempt ended with: {outcome}.

Write one short sentence explaining why this action is a sensible response to
the observation and the task. Reply with only that sentence."""

EXTRACT_STATE_PROMPT = """\
Extract a compact state after each step of this trajectory. Reply with only a
JSON array of {count} objects, one per step, in order. Use short string values
and keys such as "location", "inventory" and "progress"; omit unknown keys.

Task:
{task}

{steps}"""


@dataclass
class Trajectory:
    """One episode discovered in an environment."""

    task: str
    steps: list
    success: bool = False
    reward: float = 0.0
    env_index: int = 0
    domain: str = ""
    metadata: dict = field(default_factory=dict)

    def to_dict(self):
        return {
            "task": self.task,
            "steps": self.steps,
            "success": self.success,
            "reward": self.reward,
            "env_index": self.env_index,
            "domain": self.domain,
            "metadata": self.metadata,
        }

    def __getitem__(self, key):
        return self.to_dict()[key]

    def __len__(self):
        return len(self.steps)


@dataclass
class DiscoveryResult:
    """Trajectories plus per-attempt metadata from :func:`discover`."""

    trajectories: list
    attempts: list
    success_rate: float
    metadata: dict

    @property
    def successful(self):
        """Only the successful trajectories (the usual seeding set)."""
        return [item for item in self.trajectories if item.success]

    def to_dict(self):
        return {
            "trajectories": [item.to_dict() for item in self.trajectories],
            "successful": [item.to_dict() for item in self.successful],
            "attempts": self.attempts,
            "success_rate": self.success_rate,
            "metadata": self.metadata,
        }

    def save(self, path):
        """Write the result as JSON and return the path."""
        with open(path, "w") as handle:
            json.dump(self.to_dict(), handle, indent=2)
        return path

    def __getitem__(self, key):
        if key == "successful":
            return self.successful
        if key not in {"trajectories", "attempts", "success_rate", "metadata"}:
            raise KeyError(key)
        return getattr(self, key)

    def __len__(self):
        return len(self.trajectories)

    def __iter__(self):
        return iter(self.trajectories)


def _call_llm(agent, prompt):
    llm = getattr(agent, "llm", None)
    if llm is None:
        return ""
    try:
        return str(llm(prompt))
    except TypeError:
        return ""


def _estimate_tokens(*texts):
    return max(1, sum(len(text or "") for text in texts) // 4)


def _annotate(agent, trajectory):
    """Fill missing thoughts retrospectively."""
    for step in trajectory.steps:
        if step.get("thought"):
            continue
        prompt = ANNOTATE_PROMPT.format(
            task=trajectory.task,
            observation=step.get("observation", ""),
            action=step.get("action", ""),
            outcome="success" if trajectory.success else "failure",
        )
        step["thought"] = _call_llm(agent, prompt).strip()


def _format_steps_for_state(trajectory):
    lines = []
    for index, step in enumerate(trajectory.steps, start=1):
        lines.append(
            f"Step {index}:\nObservation: {step.get('observation', '')}\n"
            f"Action: {step.get('action', '')}"
        )
    return "\n\n".join(lines)


def _extract_states(agent, trajectory):
    """Ask for a batched JSON state per step; merge whatever parses."""
    if not trajectory.steps:
        return
    prompt = EXTRACT_STATE_PROMPT.format(
        count=len(trajectory.steps),
        task=trajectory.task,
        steps=_format_steps_for_state(trajectory),
    )
    response = _call_llm(agent, prompt)
    states = _parse_json_array(response)
    for step, state in zip(trajectory.steps, states):
        if not isinstance(state, dict):
            continue
        current = step.get("state")
        current = dict(current) if isinstance(current, dict) else {}
        current.update(state)
        step["state"] = current


def _parse_json_array(text):
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        value = json.loads(text[start:end + 1])
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def _root_agent(agent):
    """Return the innermost base agent (unwrap Reflexion/ADaPT wrappers)."""
    seen = set()
    while hasattr(agent, "base_agent") and agent.base_agent is not None:
        if id(agent) in seen:
            break
        seen.add(id(agent))
        agent = agent.base_agent
    return agent


def _attach_retriever(agent, store):
    """Attach a retriever to the innermost base agent."""
    seen = set()
    while hasattr(agent, "base_agent") and agent.base_agent is not None:
        if id(agent) in seen:
            break
        seen.add(id(agent))
        agent = agent.base_agent
    agent.retriever = store
    return store


def _needs_state_extraction(trajectory):
    return any(
        not isinstance(step.get("state"), dict) or not step["state"]
        for step in trajectory.steps
    )


def discover(agent, env, total_attempts=10, total_envs=10, strategy="simple",
             max_steps=50, annotate="auto", extract_state="auto",
             use_env_preamble=True, reset_env=None, action_transform=None,
             adapt_depth=2, deep_analysis_top_k=6, save_path=None,
             verbose=False):
    """Explore ``env`` with ``agent`` and collect trajectories.

    Parameters
    ----------
    agent:
        Any object with ``run_step(observation) -> (action, state)`` and
        ``reset()``. Use ``mode="zero-shot"`` to disable examples.
    env:
        A :class:`stateact.envs.BaseEnv`. ``env.preamble`` is prepended to the
        agent's system prompt for the exploration (restored afterwards).
    total_attempts, total_envs:
        ``simple`` runs ``total_attempts`` episodes. ``bootstrap`` spreads them
        over ``total_envs`` indices and reseeds the agent after each success,
        so it needs ``total_attempts >= total_envs``.
    strategy:
        ``"simple"``, ``"bootstrap"``, ``"reflexion"``, ``"adapt"`` or
        ``"rag"`` (see the module docstring).
    max_steps:
        Step limit per attempt.
    annotate:
        ``"auto"`` (default) fills thoughts the agent did not produce,
        ``True`` always asks, ``False`` keeps only the agent's own thoughts.
    extract_state:
        ``"auto"`` (default) asks for a batched JSON state per trajectory
        whenever some step has no state (always the case for ReAct/AgentBench;
        StateAct already returns one). ``False`` disables it.
    use_env_preamble:
        Prepend ``env.preamble`` to the agent's system prompt.
    reset_env:
        Optional ``callable(env, index, attempt) -> observation`` for
        environments that need a task/seed argument in ``reset``.
    action_transform:
        Optional ``callable(action) -> action`` applied before ``env.step``
        (ALFWorld's put-action grammar correction).
    adapt_depth:
        Decomposition depth for the ``"adapt"`` strategy.
    deep_analysis_top_k:
        Number of retrieved guidelines injected per observation for the
        ``"deep-analysis"`` strategy.
    save_path:
        Optional JSON output path.

    Returns
    -------
    DiscoveryResult
        Dict-like: ``result["trajectories"]`` (all), ``result["successful"]``,
        ``result["success_rate"]``, ``result["metadata"]``,
        ``result["attempts"]``.
    """
    strategies = (
        "simple", "bootstrap", "reflexion", "adapt", "rag",
        "deep-analysis", "deep_analysis",
    )
    if strategy not in strategies:
        raise NotImplementedError(
            f"Unknown zero-shot strategy {strategy!r}; use one of {strategies}."
        )
    total_attempts = int(total_attempts)
    total_envs = int(total_envs)
    if total_attempts < 1:
        raise ValueError("total_attempts must be >= 1")
    if total_envs < 1:
        raise ValueError("total_envs must be >= 1")
    if strategy != "simple" and total_attempts < total_envs:
        raise ValueError(
            f"{strategy} needs total_attempts >= total_envs"
        )

    experience_store = None
    deep_analyst = None
    base_agent = _root_agent(agent)
    if strategy in ("deep-analysis", "deep_analysis"):
        from stateact.deep_analysis import DeepAnalyst

        deep_analyst = DeepAnalyst(
            llm=getattr(base_agent, "llm", None) or getattr(agent, "llm", None),
            top_k=deep_analysis_top_k,
        )
    if strategy == "adapt":
        from stateact.agents import AdaptAgent

        agent = AdaptAgent(
            agent, llm=getattr(agent, "llm", None), max_depth=adapt_depth
        )
    elif strategy == "rag":
        from stateact.retrieval import ExperienceStore

        experience_store = ExperienceStore()
        _attach_retriever(agent, experience_store)

    domain = (
        getattr(env, "domain", "")
        or getattr(env, "name", "")
        or type(env).__name__
    )
    preamble = getattr(env, "preamble", "") or ""
    original_prompt = getattr(agent, "system_prompt", None)
    original_trajectories = getattr(agent, "trajectories", None)
    original_zero_shot = getattr(agent, "zero_shot", None)
    if use_env_preamble and preamble and original_prompt is not None:
        if preamble not in original_prompt:
            agent.system_prompt = f"{preamble}\n\n{original_prompt}".strip()

    deep_original_memory = getattr(base_agent, "memory", None)
    started = time.time()
    attempts = []
    trajectories = []
    try:
        for attempt in range(total_attempts):
            env_index = (
                attempt % total_envs if strategy != "simple" else attempt
            )
            if hasattr(agent, "reset"):
                if strategy == "reflexion":
                    try:
                        agent.reset(preserve_memory=True)
                    except TypeError:
                        agent.reset()
                else:
                    agent.reset()
            observation = (
                reset_env(env, env_index, attempt) if reset_env else env.reset()
            )
            task = observation
            total_reward = 0.0
            done = False
            error = None
            steps = []

            for _ in range(max_steps):
                if deep_analyst is not None and deep_original_memory is not None:
                    rules = deep_analyst.retrieve(observation)
                    if rules and hasattr(base_agent, "set_memory"):
                        from stateact.deep_analysis import merge_memory

                        base_agent.set_memory(
                            merge_memory(
                                deep_original_memory,
                                deep_analyst.format_rules(rules),
                            )
                        )
                try:
                    action, state = agent.run_step(observation)
                except Exception as exc:  # noqa: BLE001 - keep discovering
                    error = f"agent: {type(exc).__name__}: {exc}"
                    break
                if action_transform is not None:
                    action = action_transform(action)
                state_dict = state if isinstance(state, dict) else {}
                thought = (
                    state if isinstance(state, str)
                    else state_dict.get("thought", "") or ""
                )
                steps.append(
                    {
                        "observation": observation,
                        "action": action,
                        "state": state_dict,
                        "thought": thought,
                    }
                )
                try:
                    observation = env.step(action)
                except Exception as exc:  # noqa: BLE001 - keep discovering
                    error = f"env: {type(exc).__name__}: {exc}"
                    break
                total_reward += float(getattr(env, "reward", 0.0) or 0.0)
                done = bool(getattr(env, "done", False))
                if done:
                    break

            if deep_analyst is not None and deep_original_memory is not None:
                if hasattr(base_agent, "set_memory"):
                    base_agent.set_memory(deep_original_memory)
            success = False if error else _success(env, total_reward)
            trajectory = Trajectory(
                task=task,
                steps=steps,
                success=success,
                reward=total_reward,
                env_index=env_index,
                domain=domain,
                metadata={"agent": type(agent).__name__, "error": error},
            )
            if annotate is not False and (annotate is True or annotate == "auto"):
                _annotate(agent, trajectory)
            if extract_state is not False and (
                extract_state is True or extract_state == "auto"
            ):
                if extract_state is True or _needs_state_extraction(trajectory):
                    _extract_states(agent, trajectory)
            analysis = None
            if deep_analyst is not None:
                analysis = deep_analyst.analyze(trajectory)
                trajectory.metadata["deep_analysis_new_rules"] = (
                    analysis.get("new_rules", [])
                )

            tokens = sum(
                _estimate_tokens(
                    step.get("observation", ""), step.get("action", ""),
                    step.get("thought", ""),
                )
                for step in steps
            )
            attempts.append(
                {
                    "env_index": env_index,
                    "success": success,
                    "reward": total_reward,
                    "steps": len(steps),
                    "done": done,
                    "error": error,
                    "tokens": tokens,
                    "trajectory": trajectory.to_dict(),
                    **(
                        {"deep_analysis_new_rules": analysis.get("new_rules", [])}
                        if analysis is not None else {}
                    ),
                }
            )
            trajectories.append(trajectory)

            if strategy == "reflexion" and not success:
                if hasattr(agent, "reflect_trajectory"):
                    agent.reflect_trajectory(trajectory)
            if strategy == "rag" and success and experience_store is not None:
                experience_store.add(trajectory)
            if (
                strategy in ("bootstrap", "deep-analysis", "deep_analysis")
                and success
                and original_zero_shot is not None
            ):
                # Condition the explorer on what has worked so far.
                agent.zero_shot = False
                agent.trajectories = [item for item in trajectories if item.success]

            if verbose:
                print(
                    f"[discover {attempt + 1}/{total_attempts}] env={env_index} "
                    f"success={success} steps={len(steps)}"
                )
    finally:
        if use_env_preamble and original_prompt is not None:
            agent.system_prompt = original_prompt
        if original_zero_shot is not None:
            agent.zero_shot = original_zero_shot
            agent.trajectories = original_trajectories

    successes = sum(1 for item in attempts if item["success"])
    metadata = {
        "strategy": strategy,
        "domain": domain,
        "agent": type(agent).__name__,
        "total_attempts": total_attempts,
        "total_envs": total_envs,
        "adapt_depth": adapt_depth if strategy == "adapt" else 0,
        "successes": successes,
        "failures": total_attempts - successes,
        "steps": sum(item["steps"] for item in attempts),
        "tokens": sum(item["tokens"] for item in attempts),
        "duration_seconds": round(time.time() - started, 3),
    }
    if deep_analyst is not None:
        metadata["deep_analysis_rules"] = list(deep_analyst.rules)
        metadata["deep_analysis_analyses"] = len(deep_analyst.analyses)
        metadata["deep_analysis_top_k"] = deep_analysis_top_k
    result = DiscoveryResult(
        trajectories=trajectories,
        attempts=attempts,
        success_rate=successes / total_attempts,
        metadata=metadata,
    )
    if save_path:
        result.save(save_path)
    return result
