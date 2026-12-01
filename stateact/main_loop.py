"""Run an agent against a :class:`stateact.envs.BaseEnv`."""

__all__ = ["run_episode", "main_loop"]


def _success(env, total_reward):
    explicit = getattr(env, "success", None)
    if explicit is not None:
        return bool(explicit)
    info = getattr(env, "info", None) or {}
    if isinstance(info, dict):
        won = info.get("won", info.get("success"))
        if isinstance(won, (list, tuple)):
            won = won[0] if won else False
        if won is not None:
            return bool(won)
    return total_reward >= 1.0


def run_episode(agent, env, max_steps=50, observation=None, reset=True,
                verbose=False, stop_when=None, action_transform=None):
    """Run one episode.

    ``reset=False`` is useful when the caller already reset the environment
    (for example ALFWorld needs the env type before building the agent).
    ``stop_when(agent, observation, env)`` is an optional benchmark hook that
    ends the episode early (TextCraft uses it for "Task Completed!" claims).
    ``action_transform(action)`` rewrites the action before it reaches the
    environment (ALFWorld's put-action grammar correction).
    """
    if reset:
        observation = env.reset()
    total_reward = 0.0
    done = False
    steps = 0
    last_action = ""
    error = None

    while not done and steps < max_steps:
        try:
            action, _state = agent.run_step(observation)
        except Exception as exc:  # noqa: BLE001 - one bad response must not
            # kill a long benchmark run; end the episode as a failure instead.
            error = f"agent: {type(exc).__name__}: {exc}"
            break
        if action_transform is not None:
            action = action_transform(action)
        last_action = action
        try:
            observation = env.step(action)
        except Exception as exc:  # noqa: BLE001 - same for an invalid action.
            error = f"env: {type(exc).__name__}: {exc}"
            break
        total_reward += float(getattr(env, "reward", 0.0) or 0.0)
        done = bool(getattr(env, "done", False))
        steps += 1
        if stop_when is not None and stop_when(agent, observation, env):
            done = True
            break
        if verbose:
            print(
                f"[step {steps}] action={action!r} "
                f"reward={getattr(env, 'reward', 0.0)} done={done}"
            )

    success = False if error else _success(env, total_reward)
    record = {
        "success": success,
        "reward": total_reward,
        "steps": steps,
        "done": done,
        "last_action": last_action,
        "observation": observation,
        "error": error,
    }
    if hasattr(agent, "finish_episode"):
        agent.finish_episode(
            observation=observation,
            action=last_action,
            reward=total_reward,
            done=done,
            info=getattr(env, "info", None),
            success=success,
        )
    return record


def main_loop(agent, env, num_runs=1, max_steps=50, preserve_context=False,
              verbose=False):
    """Run ``agent`` on ``env`` for ``num_runs`` episodes.

    Parameters
    ----------
    agent:
        Any object with ``run_step(observation) -> (action, state)`` and
        ``reset()``.
    env:
        A :class:`stateact.envs.BaseEnv` (``reset``, ``step``, ``done``,
        ``reward``, ``info``).
    num_runs:
        Number of episodes. Each episode resets the environment.
    preserve_context:
        When true, the agent is not reset between episodes. This is what
        Reflexion uses to carry reflections forward.
    """
    results = []
    for run in range(num_runs):
        if not preserve_context:
            agent.reset()
        record = run_episode(agent, env, max_steps=max_steps, verbose=verbose)
        record["run"] = run
        results.append(record)
    return results
