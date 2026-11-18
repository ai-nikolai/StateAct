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


def _needs_state_extraction(trajectory):
    return any(
        not isinstance(step.get("state"), dict) or not step["state"]
        for step in trajectory.steps
    )


def discover(agent, env, total_attempts=10, total_envs=10, strategy="simple",
             max_steps=50, annotate="auto", extract_state="auto",
             use_env_preamble=True, reset_env=None, action_transform=None,
             save_path=None, verbose=False):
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
        ``"simple"`` or ``"bootstrap"`` (see the module docstring).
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
    save_path:
        Optional JSON output path.

    Returns
    -------
    DiscoveryResult
        Dict-like: ``result["trajectories"]`` (all), ``result["successful"]``,
        ``result["success_rate"]``, ``result["metadata"]``,
        ``result["attempts"]``.
    """
    if strategy not in ("simple", "bootstrap"):
        raise NotImplementedError(
            f"Unknown zero-shot strategy {strategy!r}; "
            "use 'simple' or 'bootstrap'."
        )
    total_attempts = int(total_attempts)
    total_envs = int(total_envs)
    if total_attempts < 1:
        raise ValueError("total_attempts must be >= 1")
    if total_envs < 1:
        raise ValueError("total_envs must be >= 1")
    if strategy == "bootstrap" and total_attempts < total_envs:
        raise ValueError(
            "bootstrap needs total_attempts >= total_envs"
        )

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

    started = time.time()
    attempts = []
    trajectories = []
    try:
        for attempt in range(total_attempts):
            env_index = (
                attempt % total_envs if strategy == "bootstrap" else attempt
            )
            if hasattr(agent, "reset"):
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
                }
            )
            trajectories.append(trajectory)

            if (
                strategy == "bootstrap"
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
        "successes": successes,
        "failures": total_attempts - successes,
        "steps": sum(item["steps"] for item in attempts),
        "tokens": sum(item["tokens"] for item in attempts),
        "duration_seconds": round(time.time() - started, 3),
    }
    result = DiscoveryResult(
        trajectories=trajectories,
        attempts=attempts,
        success_rate=successes / total_attempts,
        metadata=metadata,
    )
    if save_path:
        result.save(save_path)
    return result
