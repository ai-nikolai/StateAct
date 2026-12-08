"""StateAct ``BaseEnv`` wrapper for a WebShop client.

The WebShop server client lives in ``benchmarks/webshop_runs/env.py``
because it is tied to the environment image and HTTP helpers. This wrapper
adapts any client that exposes ``reset()`` and ``step(action)``.
"""

from stateact.envs.base import BaseEnv

__all__ = ["WebshopEnv"]


class WebshopEnv(BaseEnv):
    domain = "webshop"
    """Wrap a WebShop client object.

    ``client`` must implement ``reset()`` and ``step(action)`` returning
    ``(observation, reward, done, info)`` or ``(observation, info)`` on reset.
    """

    def __init__(self, client=None):
        super().__init__()
        if client is None:
            raise ValueError(
                "WebshopEnv needs a client. Use the client from "
                "benchmarks/webshop_runs/env.py, or construct "
                "WebshopEnv(client=...) after starting the WebShop server."
            )
        self.client = client

    def reset(self, same_task=False):
        try:
            result = self.client.reset(same_task=same_task)
        except TypeError:
            result = self.client.reset()
        if isinstance(result, tuple) and len(result) == 2:
            observation, info = result
        else:
            observation, info = result, {}
        self.reward = 0.0
        self.done = False
        self.success = False
        self.info = info or {}
        return observation

    def step(self, action):
        observation, reward, done, info = self.client.step(action)
        self.reward = float(reward)
        self.done = bool(done)
        self.success = bool(self.done and self.reward >= 1.0)
        self.info = info
        return observation
