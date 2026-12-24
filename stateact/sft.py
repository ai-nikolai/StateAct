"""SFT-ready trace recording.

Every benchmark run writes ``traces.jsonl`` next to ``summary.csv`` and
``episodes.csv``: one JSON object per episode with the full chat trace
(system prompt + observation/response turns) and the outcome. This is the
data-recording half of the RAG + fine-tuning extension — no training happens
here, but the traces can be turned into SFT examples later.
"""

import json
from pathlib import Path

__all__ = ["TraceRecorder", "messages_from_agent", "sft_pairs"]


def _unwrap(agent):
    """Follow Reflexion/ADaPT wrappers down to the base agent."""
    seen = set()
    while hasattr(agent, "base_agent") and agent.base_agent is not None:
        if id(agent) in seen:
            break
        seen.add(id(agent))
        agent = agent.base_agent
    return agent


def messages_from_agent(agent):
    """Return the agent's prompt as OpenAI-style chat messages."""
    base = _unwrap(agent)
    system = getattr(base, "system_prompt", "") or ""
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    for entry in getattr(base, "history", []) or []:
        if not isinstance(entry, dict):
            continue
        messages.append(
            {
                "role": entry.get("role", "user"),
                "content": entry.get("content", ""),
            }
        )
    return messages


def sft_pairs(messages):
    """Split a trace into (prompt, completion) pairs at user boundaries."""
    pairs = []
    history = []
    for message in messages:
        if message["role"] == "assistant" and history:
            pairs.append(
                {
                    "prompt": list(history),
                    "completion": message["content"],
                }
            )
        history.append(message)
    return pairs


class TraceRecorder:
    """Append episodes to a JSONL trace file."""

    def __init__(self, path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)

    def record(self, agent, record, task="", domain="", metadata=None):
        payload = {
            "task": task,
            "domain": domain,
            "success": bool(record.get("success", False)),
            "reward": float(record.get("reward", 0.0) or 0.0),
            "steps": int(record.get("steps", 0) or 0),
            "done": bool(record.get("done", False)),
            "error": record.get("error"),
            "messages": messages_from_agent(agent),
            "metadata": metadata or {},
        }
        with open(self.path, "a") as handle:
            handle.write(json.dumps(payload) + "\n")
        return payload
