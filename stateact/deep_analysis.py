"""Deep analysis: structured post-mortems that distil reusable guidelines.

Reflexion writes one short reflection after a failed attempt. Deep analysis
goes further and runs a two-stage analysis on **every** discovery attempt
(successes and failures):

1. Diagnose the trajectory: critical decisions, turning points, root cause
   (failure) or success factors.
2. Critique that diagnosis against the existing guideline memory and distil
   new, concise, general, actionable rules that are not duplicates.

Distilled rules are stored in a :class:`~stateact.retrieval.RuleStore` and
retrieved by similarity to the current observation, so the explorer (and the
final evaluation agent) can condition on relevant insights without blowing
up the context window.
"""

import re

from stateact.retrieval import RuleStore

__all__ = [
    "DeepAnalyst",
    "DIAGNOSE_PROMPT",
    "SYNTHESIZE_PROMPT",
    "parse_rules",
    "merge_memory",
]


DIAGNOSE_PROMPT = """\
You are performing a deep post-mortem of one attempt by an agent in a
text-based environment.

Task:
{task}

Outcome: {outcome}

Transcript:
{transcript}

Analyse this attempt deeply. Be concrete and specific to what happened in the
transcript, not generic advice. Cover:
1. What happened (brief).
2. Critical decisions and turning points (what helped or hurt).
3. Root cause of the {outcome_phrase} (environment mechanics, missing
   subgoal, wrong object/location, wasted repeated actions, etc.).
4. Lessons that would generalise to other tasks of this kind.
Reply with short labelled sections."""


SYNTHESIZE_PROMPT = """\
You are refining a knowledge base of reusable guidelines for an agent solving
text-based tasks.

Task:
{task}

Outcome: {outcome}

Diagnosis of the latest attempt:
{diagnosis}

Existing guidelines (do not repeat these):
{existing}

Produce up to {max_new} new, concise, general, actionable guidelines for
future attempts. Think about deeper patterns: task decomposition, preconditions
(e.g. opening containers before taking, cleaning/heating before placing), how
to recover from invalid actions, and how to verify progress. Each guideline
must be on its own line starting with "- " and must not duplicate an existing
guideline. Reply with the guidelines only."""


def _format_steps(trajectory, max_chars=12000):
    """Render a trajectory transcript within a character budget."""
    lines = []
    steps = getattr(trajectory, "steps", None) or []
    for index, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            continue
        observation = str(step.get("observation", "") or "")
        action = str(step.get("action", "") or "")
        thought = str(
            step.get("thought")
            or (step.get("state") or {}).get("thought", "")
            or ""
        )
        lines.append(
            f"Step {index}:\n"
            f"Observation: {observation[:800]}\n"
            f"Thought: {thought[:800]}\n"
            f"Action: {action[:400]}"
        )
    text = "\n\n".join(lines)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n...[truncated]"
    return text


def parse_rules(text, limit=None):
    """Extract bullet/numbered guidelines from model output."""
    rules = []
    seen = set()
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        line = re.sub(r"^(?:[-*•]|\d+[.)])\s*", "", line).strip()
        line = line.strip('"').strip("'").strip()
        if not line:
            continue
        key = line.lower()
        if key in seen:
            continue
        seen.add(key)
        rules.append(line)
        if limit is not None and len(rules) >= limit:
            break
    return rules


def merge_memory(existing, rules_text):
    """Append a deep-analysis block to an agent's existing memory."""
    block = f"Deep analysis insights:\n{rules_text}".strip()
    existing = (existing or "").strip()
    if not existing:
        return block
    return f"{existing}\n{block}"


class DeepAnalyst:
    """Two-stage trajectory analyst with a persistent guideline memory."""

    def __init__(self, llm=None, top_k=6, max_rules=48, max_new_rules=4):
        self.llm = llm
        self.top_k = int(top_k)
        self.max_rules = int(max_rules)
        self.max_new_rules = int(max_new_rules)
        self.rules = []
        self.analyses = []
        self.store = RuleStore()
        self._seen = set()

    def __len__(self):
        return len(self.rules)

    def _ask(self, prompt):
        if self.llm is None:
            return ""
        try:
            return str(self.llm(prompt)).strip()
        except Exception:  # noqa: BLE001 - analysis must not break discovery
            return ""

    def retrieve(self, query, k=None):
        """Return guidelines most relevant to ``query`` (an observation/task)."""
        if not self.rules:
            return []
        return self.store.nearest(query, k=k or self.top_k)

    @staticmethod
    def format_rules(rules):
        return "\n".join(f"- {rule}" for rule in rules)

    def analyze(self, trajectory, outcome=None):
        """Diagnose a trajectory and add distilled rules to the store."""
        success = (
            bool(getattr(trajectory, "success", False))
            if outcome is None else bool(outcome)
        )
        task = str(getattr(trajectory, "task", "") or "")
        outcome_text = "success" if success else "failure"
        record = {
            "task": task,
            "success": success,
            "diagnosis": "",
            "new_rules": [],
        }
        if self.llm is None:
            self.analyses.append(record)
            return record

        transcript = _format_steps(trajectory)
        diagnosis = self._ask(
            DIAGNOSE_PROMPT.format(
                task=task,
                outcome=outcome_text,
                outcome_phrase="success" if success else "failure",
                transcript=transcript,
            )
        )
        record["diagnosis"] = diagnosis
        if not diagnosis:
            self.analyses.append(record)
            return record

        existing = self.retrieve(task, k=self.top_k)
        existing_text = "\n".join(f"- {rule}" for rule in existing) or "(none)"
        synthesized = self._ask(
            SYNTHESIZE_PROMPT.format(
                task=task,
                outcome=outcome_text,
                diagnosis=diagnosis,
                existing=existing_text,
                max_new=self.max_new_rules,
            )
        )
        candidates = parse_rules(synthesized, limit=self.max_new_rules)
        if not candidates:
            candidates = parse_rules(diagnosis, limit=self.max_new_rules)

        added = []
        for rule in candidates:
            key = rule.lower()
            if key in self._seen:
                continue
            if len(self.rules) >= self.max_rules:
                break
            self._seen.add(key)
            self.rules.append(rule)
            self.store.add(rule)
            added.append(rule)
        record["new_rules"] = added
        self.analyses.append(record)
        return record

    def to_dict(self):
        return {
            "rules": list(self.rules),
            "analyses": len(self.analyses),
        }
