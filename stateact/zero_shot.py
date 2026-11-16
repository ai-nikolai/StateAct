"""Discover trajectories by letting a zero-shot agent explore an environment.

The usual experiment loop is::

    train_env = ...                      # e.g. the ALFWorld "train" split
    explorer = StateActAgent(llm, mode="zero-shot",
                             system_prompt=train_env.preamble)
    found = zero_shot.discover(explorer, train_env, total_attempts=20,
                               total_envs=10)
    agent = StateActAgent(llm, trajectories=found.trajectories)
    main_loop(agent, train_env, num_runs=10)

``discover`` runs ``total_attempts`` episodes over at most ``total_envs``
distinct environments, keeps the successful ones as trajectories, and can
retrospectively annotate each step with a thought (and optionally an extracted
state) when the agent did not produce one itself.

Only the ``"simple"`` strategy exists so far: let the agent try, and keep what
worked.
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
Extract the agent's state after this step as a flat JSON object with short
string values. Use keys such as "location", "inventory" and "progress" when
they apply; omit anything unknown.

Task:
{task}

Observation:
{observation}

Action taken:
{action}

Reply with only the JSON object."""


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

    def to_dict(self):
        return {
            "trajectories": [item.to_dict() for item in self.trajectories],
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
        if key not in {"trajectories", "attempts", "success_rate", "metadata"}:
            raise KeyError(key)
        return getattr(self, key)

    def __len__(self):
        return len(self.trajectories)

    def __iter__(self):
        return iter(self.trajectories)


def _call_llm(agent, prompt, stop=None):
    llm = getattr(agent, "llm", None)
    if llm is None:
        return ""
    try:
        return str(llm(prompt, stop=stop) if stop is not None else llm(prompt))
    except TypeError:
        return str(llm(prompt))


def _estimate_tokens(*texts):
    chars = sum(len(text or "") for text in texts)
    return max(1, chars // 4)


def _annotate(agent, trajectory, extract_state=False):
    """Fill missing thoughts (and optionally states) retrospectively."""
    for step in trajectory.steps:
        if not step.get("thought"):
            prompt = ANNOTATE_PROMPT.format(
                task=trajectory.task,
                observation=step.get("observation", ""),
                action=step.get("action", ""),
                outcome="success" if trajectory.success else "failure",
            )
            step["thought"] = _call_llm(agent, prompt).strip()
        if extract_state:
            prompt = EXTRACT_STATE_PROMPT.format(
                task=trajectory.task,
                observation=step.get("observation", ""),
                action=step.get("action", ""),
            )
            response = _call_llm(agent, prompt).strip()
            extracted = _parse_json_object(response)
            if extracted:
                state = step.get("state")
                state = dict(state) if isinstance(state, dict) else {}
                state.update(extracted)
                step["state"] = state


def _parse_json_object(text):
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        value = json.loads(text[start:end + 1])
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def discover(agent, env, total_attempts=10, total_envs=10, strategy="simple",
             max_steps=50, annotate="auto", extract_state=False,
             keep="successful", use_env_preamble=True, reset_env=None,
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
        ``total_attempts`` episodes over ``total_envs`` distinct environment
        indices (``attempt % total_envs``). Must satisfy
        ``1 <= total_envs <= total_attempts``.
    strategy:
        Only ``"simple"``: try, then keep the successful attempts.
    max_steps:
        Step limit per attempt.
    annotate:
        ``"auto"`` (default) fills missing thoughts, ``True`` always asks for
        a thought per step, ``False`` keeps only what the agent produced.
    extract_state:
        Also ask the model for a compact JSON state per step when the agent
        does not provide one.
    keep:
        ``"successful"`` (default) or ``"all"``.
    use_env_preamble:
        Prepend ``env.preamble`` to the agent's system prompt.
    reset_env:
        Optional ``callable(env, index) -> observation`` for environments that
        need a task/seed argument in ``reset``.
    save_path:
        Optional JSON output path.

    Returns
    -------
    DiscoveryResult
        Dict-like: ``result["trajectories"]``, ``result["success_rate"]``,
        ``result["metadata"]``, ``result["attempts"]``.
    """
    if strategy != "simple":
        raise NotImplementedError(
            f"Unknown zero-shot strategy {strategy!r}; only 'simple' exists."
        )
    total_attempts = int(total_attempts)
    total_envs = int(total_envs)
    if total_envs < 1:
        raise ValueError("total_envs must be >= 1")
    if total_attempts < total_envs:
        raise ValueError("total_attempts must be >= total_envs")
    if keep not in ("successful", "all"):
        raise ValueError("keep must be 'successful' or 'all'")

    domain = (
        getattr(env, "domain", "")
        or getattr(env, "name", "")
        or type(env).__name__
    )
    preamble = getattr(env, "preamble", "") or ""
    original_prompt = getattr(agent, "system_prompt", None)
    if use_env_preamble and preamble and original_prompt is not None:
        if preamble not in original_prompt:
            agent.system_prompt = f"{preamble}\n\n{original_prompt}".strip()

    started = time.time()
    attempts = []
    trajectories = []
    try:
        for attempt in range(total_attempts):
            env_index = attempt % total_envs
            if hasattr(agent, "reset"):
                agent.reset()
            observation = (
                reset_env(env, env_index) if reset_env else env.reset()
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
                thought = ""
                state_dict = state if isinstance(state, dict) else {}
                if isinstance(state, str):
                    thought = state
                else:
                    thought = state_dict.get("thought", "") or ""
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
                _annotate(agent, trajectory, extract_state=extract_state)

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
            if keep == "all" or success:
                trajectories.append(trajectory)
            if verbose:
                print(
                    f"[discover {attempt + 1}/{total_attempts}] env={env_index} "
                    f"success={success} steps={len(steps)}"
                )
    finally:
        if use_env_preamble and original_prompt is not None:
            agent.system_prompt = original_prompt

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
        success_rate=successes / total_attempts if total_attempts else 0.0,
        metadata=metadata,
    )
    if save_path:
        result.save(save_path)
    return result
