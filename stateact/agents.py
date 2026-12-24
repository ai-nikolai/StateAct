"""Reasoning agents: ReAct, AgentBench, StateAct, Reflexion and ADaPT.

An agent only needs one method::

    action, state = agent.run_step(observation)

The model is any callable ``llm(prompt, stop=None) -> str``. The
:class:`stateact.llms.LLM` client is the standard implementation and talks to
any OpenAI-compatible endpoint.

Benchmark-specific prompt examples are passed in as
``example_trajectories``; the agents themselves contain no ALFWorld,
WebShop or TextCraft logic.

``keep_n_context`` controls interaction-history truncation: ``-1`` keeps all,
``0`` keeps only the current observation, and ``n`` keeps the last ``n``
observation/response pairs. The original prompt and examples are always kept.
"""

import json
import re

__all__ = [
    "BaseAgent",
    "ReActAgent",
    "AgentBenchAgent",
    "StateActAgent",
    "ReflexionAgent",
    "AdaptAgent",
]

ACTION_RE = re.compile(r"(?im)^\s*action\s*:\s*(.+?)\s*$")
THOUGHT_RE = re.compile(r"(?im)^\s*(?:think|thought)\s*:\s*(.+?)\s*$")
AGENTBENCH_ACTION_RE = re.compile(r"(?im)^\s*ACTION\s*:\s*(.+?)\s*$")
AGENTBENCH_THOUGHT_RE = re.compile(r"(?im)^\s*THOUGHT\s*:\s*(.+?)\s*$")
KEY_VALUE_RE = re.compile(r"(?m)^\s*([A-Za-z][A-Za-z0-9_ -]*)\s*:\s*(.*)$")


class BaseAgent:
    """Shared prompt/history/parsing machinery for all agents."""

    default_prompt_order = ("thought", "action")
    default_stop = ["\n\n"]
    continue_message = "OK."

    def __init__(self, llm, example_trajectories="", prompt_order=None,
                 system_prompt="", format_instructions="", stop=None,
                 max_turns=3, verbose=False, keep_n_context=-1,
                 history_format="labelled", turn_start="<turn>",
                 turn_end="</turn>", mode="few-shot", trajectories=None,
                 trailing_prompt=">", fallback_to_raw=False,
                 turn_observation_prefix="", max_history_chars=None,
                 assistant_prefix=">", history_separator="\n",
                 memory="", retriever=None, retrieval_k=3,
                 raw_concat=False, raw_user_suffix="\n",
                 raw_assistant_suffix="\n", max_examples_chars=None):
        self.llm = llm
        self.mode = mode
        self.zero_shot = str(mode).lower().replace("_", "-") in (
            "zero-shot", "zeroshot", "zero"
        )
        self.trajectories = trajectories
        self.example_trajectories = example_trajectories or ""
        if prompt_order is None:
            prompt_order = self.default_prompt_order
        self.prompt_order = list(prompt_order)
        if not self.prompt_order:
            raise ValueError("prompt_order must not be empty")
        if len(set(self.prompt_order)) != len(self.prompt_order):
            raise ValueError(
                f"prompt_order has duplicates: {self.prompt_order}"
            )
        self.system_prompt = system_prompt
        self.format_instructions = format_instructions
        self.stop = self.default_stop if stop is None else stop
        self.max_turns = max_turns
        self.verbose = verbose
        self.keep_n_context = keep_n_context
        if history_format not in ("labelled", "raw", "turns"):
            raise ValueError(
                "history_format must be 'labelled', 'raw' or 'turns', "
                f"got {history_format!r}"
            )
        # "raw" reproduces the ALFWorld/TextCraft paper prompts: observations
        # and ">"-prefixed responses. "turns" reproduces the WebShop prompt:
        # every message is wrapped in <turn>...</turn> and the model continues
        # from a final <turn>.
        self.history_format = history_format
        self.turn_start = turn_start
        self.turn_end = turn_end
        # Text prompts end with this cue (the paper's ALFWorld prompt does not
        # use one; set it to "" to end with the observation + newline).
        self.trailing_prompt = trailing_prompt
        # Prefix for user turns after the first in "turns" mode (the WebShop
        # prompt writes "Observation: ..."; the library default is plain).
        self.turn_observation_prefix = turn_observation_prefix
        # Hard character budget for the interaction history (the static prompt
        # and the current step are always kept). Prevents 16k context errors
        # when model responses are long.
        self.max_history_chars = max_history_chars
        # Prefix for assistant turns in raw/labelled history (TextCraft's
        # examples write "> goal:", ALFWorld's write ">goal:").
        self.assistant_prefix = assistant_prefix
        # Separator between history parts in raw/labelled mode. TextCraft's
        # demonstrations use blank lines between turns.
        self.history_separator = history_separator
        # Exact paper-runner raw rendering: append per-role suffixes to each
        # entry and concatenate them after the prompt header instead of
        # joining every block with one separator. This reproduces ALFWorld's
        # StateAct prompt, where assistant turns end with a blank line and
        # observations with a single newline (ReAct uses one newline for both).
        self.raw_concat = raw_concat
        self.raw_user_suffix = raw_user_suffix
        self.raw_assistant_suffix = raw_assistant_suffix
        # Optional hard budget for rendered examples/trajectories (discovered
        # successes can grow during long discovery and overflow the context).
        self.max_examples_chars = max_examples_chars
        # Optional static memory (e.g. Reflexion reflections) and an in-context
        # retriever (RAG) that is queried with the current observation.
        self.memory = memory
        self.retriever = retriever
        self.retrieval_k = retrieval_k
        self.last_retrieved = []
        # When the model never produces an action, the original benchmark
        # runners sent the raw response to the environment and continued.
        self.fallback_to_raw = fallback_to_raw
        self.history = []
        self.state = {}
        self.last_response = ""
        self.last_step_responses = []

    # -- model / prompt -------------------------------------------------
    def _call_llm(self, prompt):
        try:
            return self.llm(prompt, stop=self.stop)
        except TypeError:
            return self.llm(prompt)

    def format_state(self, state):
        if not isinstance(state, dict):
            return str(state)
        return "\n".join(
            f"{key}: {state.get(key, 'None')}" for key in self.prompt_order
        )

    # -- trajectories ---------------------------------------------------
    @staticmethod
    def _trajectory_steps(trajectory):
        if isinstance(trajectory, dict):
            steps = trajectory.get("steps") or trajectory.get("interactions")
        else:
            steps = (
                getattr(trajectory, "steps", None)
                or getattr(trajectory, "interactions", None)
            )
        return list(steps or [])

    def format_trajectory(self, trajectory):
        """Render one discovered trajectory in this agent's output format."""
        blocks = []
        for step in self._trajectory_steps(trajectory):
            if not isinstance(step, dict):
                continue
            raw_state = step.get("state")
            state = dict(raw_state) if isinstance(raw_state, dict) else {}
            thought = step.get("thought") or state.get("thought")
            if thought:
                state.setdefault("thought", thought)
            if step.get("goal"):
                state.setdefault("goal", step["goal"])
            state["action"] = step.get("action", "")
            observation = step.get("observation", "")
            blocks.append(
                f"Observation: {observation}\n>" + self.format_state(state)
            )
        return "\n\n".join(blocks)

    def format_trajectories(self, trajectories):
        """Render a list of trajectories (or a DiscoveryResult)."""
        if hasattr(trajectories, "trajectories"):
            trajectories = trajectories.trajectories
        if isinstance(trajectories, (str, bytes)):
            return trajectories.decode() if isinstance(trajectories, bytes) else trajectories
        rendered = [self.format_trajectory(item) for item in trajectories]
        blocks = [block for block in rendered if block]
        if self.max_examples_chars:
            kept = []
            total = 0
            for block in blocks:
                if kept and total + len(block) + 2 > self.max_examples_chars:
                    break
                kept.append(block)
                total += len(block) + 2
            blocks = kept
        return "\n\n".join(blocks)

    def set_memory(self, memory):
        """Set/replace the static memory block (Reflexion reflections, ...)."""
        self.memory = memory or ""
        return self.memory

    def _current_observation(self, current_step_start=None):
        if not self.history:
            return ""
        if current_step_start is not None and current_step_start < len(self.history):
            entry = self.history[current_step_start]
            return entry["content"] if entry["role"] == "user" else ""
        entry = self.history[-1]
        return entry["content"] if entry["role"] == "user" else ""

    def _retrieval_text(self, current_step_start=None):
        if self.retriever is None:
            return ""
        query = self._current_observation(current_step_start)
        try:
            hits = self.retriever.nearest(query, k=self.retrieval_k)
        except Exception:  # noqa: BLE001 - retrieval must never break a run
            return ""
        self.last_retrieved = list(hits)
        if not hits:
            return ""
        return self.format_trajectories(hits)

    def _examples_text(self):
        if self.zero_shot:
            return ""
        if self.trajectories:
            discovered = self.format_trajectories(self.trajectories)
            if discovered:
                return discovered
        examples = self.example_trajectories
        if not examples:
            return ""
        if isinstance(examples, str):
            return examples
        return "\n\n".join(self.format_state(example) for example in examples)

    def _context_start(self, history):
        """Index where the visible interaction context starts.

        ``keep_n_context=-1`` keeps everything. ``0`` keeps no previous
        interaction, ``1`` keeps the last observation/response pair, etc.
        The original prompt/examples are always added separately.
        """
        if self.keep_n_context is None or self.keep_n_context < 0:
            return 0
        if self.keep_n_context == 0:
            return len(history)
        user_indices = [
            index for index, entry in enumerate(history)
            if entry["role"] == "user"
        ]
        if len(user_indices) <= self.keep_n_context:
            return 0
        return user_indices[-self.keep_n_context]

    def _limited_history(self, entries, keep_last=0):
        """Drop the oldest interaction pairs to fit ``max_history_chars``."""
        if not self.max_history_chars:
            return entries
        total = sum(len(entry["content"]) + 1 for entry in entries)
        if total <= self.max_history_chars:
            return entries
        fixed = entries[len(entries) - keep_last:] if keep_last else []
        adjustable = entries[:len(entries) - keep_last] if keep_last else list(entries)
        while adjustable and total > self.max_history_chars:
            drop = 2 if len(adjustable) >= 2 else 1
            for entry in adjustable[:drop]:
                total -= len(entry["content"]) + 1
            adjustable = adjustable[drop:]
        return adjustable + fixed

    def _visible_history(self, current_step_start=None):
        if current_step_start is not None:
            previous = self.history[:current_step_start]
            entries = (
                previous[self._context_start(previous):]
                + self.history[current_step_start:]
            )
            return self._limited_history(
                entries,
                keep_last=len(self.history) - current_step_start,
            )
        entries = self.history[self._context_start(self.history):]
        return self._limited_history(entries)

    def build_prompt(self, current_step_start=None):
        parts = []
        if self.system_prompt:
            parts.append(self.system_prompt)
        examples = self._examples_text()
        if examples:
            parts.append("Examples:\n" + examples)
        retrieved = self._retrieval_text(current_step_start)
        if retrieved:
            parts.append("Relevant past experiences:\n" + retrieved)
        if self.memory:
            parts.append("Memory / reflections:\n" + self.memory)
        if self.format_instructions:
            parts.append(self.format_instructions)

        if self.history_format == "turns":
            seen_observation = False
            for entry in self._visible_history(current_step_start):
                content = entry["content"]
                if entry["role"] == "user":
                    if seen_observation and self.turn_observation_prefix:
                        content = self.turn_observation_prefix + content
                    seen_observation = True
                parts.append(f"{self.turn_start}\n{content}\n{self.turn_end}")
            parts.append(self.turn_start)
            return "\n".join(parts)

        labelled = self.history_format == "labelled"
        if self.raw_concat and not labelled:
            header = "\n".join(part for part in parts if part)
            if header and not header.endswith("\n"):
                header += "\n"
            body = []
            for entry in self._visible_history(current_step_start):
                if entry["role"] == "user":
                    body.append(
                        entry["content"].rstrip("\n") + self.raw_user_suffix
                    )
                else:
                    body.append(
                        self.assistant_prefix
                        + entry["content"].strip()
                        + self.raw_assistant_suffix
                    )
            tail = (
                self.trailing_prompt
                if self.trailing_prompt is not None else ""
            )
            return header + "".join(body) + tail

        if labelled:
            parts.append("Interaction:")
        for entry in self._visible_history(current_step_start):
            if entry["role"] == "user":
                content = entry["content"]
                parts.append(f"Observation: {content}" if labelled else content)
            else:
                parts.append(self.assistant_prefix + entry["content"])
        if self.trailing_prompt is not None:
            parts.append(self.trailing_prompt)
        return self.history_separator.join(parts)

    # -- parsing --------------------------------------------------------
    def parse_response(self, response):
        raise NotImplementedError

    def _parse_labelled(self, response):
        thought = THOUGHT_RE.search(response)
        action = ACTION_RE.search(response)
        state = ""
        if thought:
            state = {"thought": thought.group(1).strip()}
        return {
            "action": action.group(1).strip() if action else "",
            "state": state,
            "thought": thought.group(1).strip() if thought else "",
        }

    @staticmethod
    def _strip_prompt_marker(response):
        """Drop a leading ``>`` the model may echo from the prompt.

        The paper prompts end with ``>``; models occasionally continue with
        another ``>``, which would accumulate as ``>>`` in the history.
        """
        stripped = response.lstrip()
        return re.sub(r"(?m)^\s*>\s?", "", stripped)

    # -- agent loop -----------------------------------------------------
    def reset(self):
        self.history = []
        self.state = {}
        self.last_response = ""
        self.last_step_responses = []

    def run_step(self, observation):
        current_step_start = len(self.history)
        self.history.append({"role": "user", "content": observation})
        self.last_step_responses = []
        for _ in range(self.max_turns):
            prompt = self.build_prompt(current_step_start=current_step_start)
            response = self._call_llm(prompt)
            self.last_response = response
            self.last_step_responses.append(response)
            if self.verbose:
                print(response)
            response = self._strip_prompt_marker(response)
            parsed = self.parse_response(response)
            parsed_state = parsed.get("state", "")
            if isinstance(parsed_state, dict):
                self.state.update(parsed_state)
            elif parsed_state:
                self.state = parsed_state
            self.history.append({"role": "assistant", "content": response})

            action = parsed.get("action", "")
            if action:
                return action, self.state
            # ReAct-style thought turn: feed the environment's "OK." and ask
            # for the actual action on the next model call.
            self.history.append(
                {"role": "user", "content": self.continue_message}
            )
        if self.fallback_to_raw and response.strip():
            return self._strip_prompt_marker(response).strip(), self.state
        raise RuntimeError(
            "Agent did not produce an action after "
            f"{self.max_turns} turns. Last response:\n{response}"
        )


class ReActAgent(BaseAgent):
    """ReAct baseline: ``think: ...`` then ``action: ...``."""

    default_prompt_order = ("thought", "action")
    default_stop = ["\n"]

    def __init__(self, *args, **kwargs):
        kwargs.setdefault(
            "format_instructions",
            "Respond with a thought line, then an action line:\n"
            "think: <reasoning>\naction: <single environment action>",
        )
        super().__init__(*args, **kwargs)

    def parse_response(self, response):
        parsed = self._parse_labelled(response)
        if not parsed["action"] and not parsed["thought"]:
            # Some models return a bare action.
            stripped = response.strip()
            if stripped and "\n" not in stripped:
                parsed["action"] = stripped
        return parsed


class AgentBenchAgent(BaseAgent):
    """AgentBench baseline using ``THOUGHT:`` / ``ACTION:`` labels."""

    default_prompt_order = ("thought", "action")
    default_stop = ["\n"]

    def __init__(self, *args, **kwargs):
        kwargs.setdefault(
            "format_instructions",
            "Respond with:\nTHOUGHT: <reasoning>\nACTION: <single environment action>",
        )
        super().__init__(*args, **kwargs)

    def parse_response(self, response):
        thought = AGENTBENCH_THOUGHT_RE.search(response)
        action = AGENTBENCH_ACTION_RE.search(response)
        return {
            "action": action.group(1).strip() if action else "",
            "state": {"thought": thought.group(1).strip()} if thought else "",
            "thought": thought.group(1).strip() if thought else "",
        }


class StateActAgent(BaseAgent):
    """StateAct with either a string or JSON response format.

    Parameters
    ----------
    format:
        ``"string"`` / ``"text"`` for ``goal: ...`` lines, or ``"json"`` for
        a JSON object with the same keys.
    prompt_order:
        Keys the model should produce, e.g.
        ``["goal", "thought", "action"]``.
    """

    def __init__(self, *args, format="string", prompt_order=None, **kwargs):
        self.format = "json" if str(format).lower() == "json" else "string"
        if prompt_order is None:
            prompt_order = ["goal", "thought", "action"]
        prompt_order = list(prompt_order)
        kwargs.setdefault("prompt_order", prompt_order)
        if self.format == "json":
            keys = ", ".join(f'"{key}"' for key in prompt_order)
            kwargs.setdefault(
                "format_instructions",
                f"Respond with a single JSON object containing the keys: {keys}.",
            )
        else:
            lines = "\n".join(f"{key}: <value>" for key in prompt_order)
            kwargs.setdefault(
                "format_instructions",
                "Respond with one line per key:\n" + lines,
            )
        super().__init__(*args, **kwargs)

    def format_state(self, state):
        if not isinstance(state, dict):
            return str(state)
        if self.format == "json":
            return json.dumps(state, indent=2, sort_keys=False)
        return "\n".join(
            f"{key}: {state.get(key, 'None')}" for key in self.prompt_order
        )

    def _parse_string(self, response):
        state = {}
        for key, value in KEY_VALUE_RE.findall(response):
            key = key.strip().lower().replace(" ", "_")
            state[key] = value.strip()
        action = state.pop("action", "")
        return {"action": action, "state": state, "thought": state.get("thought", "")}

    def parse_response(self, response):
        if self.format == "json":
            try:
                start = response.find("{")
                end = response.rfind("}")
                if start >= 0 and end > start:
                    data = json.loads(response[start:end + 1])
                    if isinstance(data, dict):
                        action = data.get("action", "")
                        state = {
                            key: value for key, value in data.items()
                            if key != "action"
                        }
                        return {
                            "action": action,
                            "state": state,
                            "thought": state.get("thought", ""),
                        }
            except (TypeError, ValueError):
                pass
        parsed = self._parse_string(response)
        if not parsed["action"]:
            # Fall back to a bare action line.
            match = ACTION_RE.search(response)
            if match:
                parsed["action"] = match.group(1).strip()
        return parsed


class ReflexionAgent:
    """Reflexion wrapper: verbal reflections across attempts (Shinn et al.).

    After a failed episode the wrapper asks the model for a short reflection,
    keeps the last ``max_reflections`` of them, and exposes them to the base
    agent as a static memory block (so the main prompt and trajectories always
    keep the original demonstrations).
    """

    def __init__(self, base_agent, llm=None, max_reflections=5):
        self.base_agent = base_agent
        self.llm = llm or getattr(base_agent, "llm", None)
        self.max_reflections = max_reflections
        self.reflections = []
        self._sync_memory()

    # -- plumbing -------------------------------------------------------
    def _root(self):
        return getattr(self.base_agent, "base_agent", self.base_agent)

    def _sync_memory(self):
        root = self._root()
        if hasattr(root, "set_memory"):
            root.set_memory(
                "\n".join(f"- {item}" for item in self.reflections)
            )

    def reset(self, preserve_memory=False):
        self.base_agent.reset()
        if not preserve_memory:
            self.reflections = []
        self._sync_memory()

    def run_step(self, observation):
        return self.base_agent.run_step(observation)

    # -- reflection -----------------------------------------------------
    @staticmethod
    def _trajectory_summary(trajectory):
        task = trajectory.get("task", "") if isinstance(trajectory, dict) else getattr(trajectory, "task", "")
        steps = trajectory.get("steps", []) if isinstance(trajectory, dict) else getattr(trajectory, "steps", [])
        success = trajectory.get("success", False) if isinstance(trajectory, dict) else getattr(trajectory, "success", False)
        lines = [f"Task: {task}", "Attempt:"]
        for index, step in enumerate(steps or [], start=1):
            if not isinstance(step, dict):
                continue
            observation = str(step.get("observation", "")).strip().replace("\n", " ")
            action = step.get("action", "")
            lines.append(f"{index}. observation: {observation[:300]}")
            lines.append(f"   action: {action}")
        lines.append(f"Outcome: {'success' if success else 'failure'}")
        return "\n".join(lines)

    def reflect(self, observation="", action="", reward=0.0, done=True,
                info=None, trajectory=None, task=""):
        if self.llm is None:
            return None
        if trajectory is not None:
            context = self._trajectory_summary(trajectory)
        else:
            context = (
                f"Task: {task}\nLast observation:\n"
                f"{str(observation)[:2000]}\n"
                f"Action taken: {action}\nReward: {reward}"
            )
        prompt = (
            "You are reflecting on a failed agent attempt in a text-based "
            "environment.\n\n"
            f"{context}\n\n"
            "Write one short, concrete reflection: what went wrong and what to "
            "do differently next time. Reply with only the reflection."
        )
        reflection = str(self.llm(prompt)).strip()
        if reflection:
            self.reflections.append(reflection)
            self.reflections = self.reflections[-self.max_reflections:]
            self._sync_memory()
        return reflection

    def reflect_trajectory(self, trajectory):
        return self.reflect(trajectory=trajectory)

    def finish_episode(self, observation="", action="", reward=0.0, done=True,
                       info=None, success=None, trajectory=None):
        if success is None:
            success = reward >= 1.0
        if success:
            return None
        return self.reflect(
            observation, action, reward, done, info, trajectory=trajectory,
            task=str(getattr(self, "task", "") or "")[:1000],
        )


class AdaptAgent:
    """ADaPT-style wrapper: decompose when the agent stalls (Prasad et al.).

    The base agent is tried first. When the previous observation signals a
    failed action (``Nothing happens``, ``Could not ...``, ``Invalid action``,
    ...), the model is asked for a short decomposition and the base agent is
    retried with the plan appended. Depth increases on repeated stalls and is
    reset once the agent makes progress.
    """

    FAILURE_MARKERS = (
        "nothing happens",
        "could not execute",
        "could not find",
        "could not ",
        "invalid action",
        "no known action matches",
        "ambiguous request",
        "is not open",
        "not recognized",
    )

    def __init__(self, base_agent, llm=None, max_depth=2, max_subtasks=6):
        self.base_agent = base_agent
        self.llm = llm or getattr(base_agent, "llm", None)
        self.max_depth = max_depth
        self.max_subtasks = max_subtasks
        self.depth = 0
        self.plan = ""

    def reset(self):
        self.base_agent.reset()
        self.depth = 0
        self.plan = ""

    def _root(self):
        agent = self.base_agent
        while hasattr(agent, "base_agent") and agent.base_agent is not None:
            agent = agent.base_agent
        return agent

    def _task_hint(self):
        for entry in getattr(self._root(), "history", None) or []:
            if entry.get("role") == "user":
                return str(entry.get("content", ""))[:1200]
        return ""

    def _currently_stalled(self, observation):
        text = str(observation or "").lower()
        return any(marker in text for marker in self.FAILURE_MARKERS)

    def _decompose(self, observation):
        prompt = (
            "A text-based agent is stuck part-way through a task. Break the "
            f"remaining work into a short ordered list of at most "
            f"{self.max_subtasks} concrete next actions.\n\n"
            f"Task:\n{self._task_hint()}\n\n"
            f"Current observation:\n{str(observation)[:1200]}\n\n"
            "Reply with a numbered list of subtasks only."
        )
        return str(self.llm(prompt)).strip()

    def _plan_memory(self):
        return f"Suggested plan (depth {self.depth}):\n{self.plan}"

    def _run_with_plan(self, observation):
        """Run the base agent with the plan in its static memory.

        The plan must not be appended to the observation: that changes the
        prompt tail and makes ReAct-style agents answer in prose instead of
        emitting an action (observed as 0/134 on ALFWorld). Static memory is
        rendered before the interaction history, so the prompt still ends with
        the observation.
        """
        root = self._root()
        has_memory = hasattr(root, "set_memory")
        if not has_memory:
            # Plain custom agents have nowhere else to put the plan.
            return self.base_agent.run_step(
                f"{observation}\n\n{self._plan_memory()}"
            )
        prior = getattr(root, "memory", "") if has_memory else ""
        if has_memory:
            merged = (
                f"{prior}\n{self._plan_memory()}"
                if prior else self._plan_memory()
            )
            root.set_memory(merged)
        try:
            return self.base_agent.run_step(observation)
        finally:
            if has_memory:
                root.set_memory(prior)

    def run_step(self, observation):
        stalled = self._currently_stalled(observation)
        if stalled and self.llm is not None and self.depth < self.max_depth:
            self.depth += 1
            self.plan = self._decompose(observation)
            return self._run_with_plan(observation)
        if not stalled:
            self.depth = 0
        try:
            return self.base_agent.run_step(observation)
        except RuntimeError:
            if self.llm is None or self.depth >= self.max_depth:
                raise
            self.depth += 1
            self.plan = self._decompose(observation)
            return self._run_with_plan(observation)
