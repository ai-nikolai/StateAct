"""Lightweight retrieval for experience and guideline memory.

Pure standard library: TF-IDF cosine similarity over tokenised documents. It is
small enough for in-context RAG (retrieve the most similar past trajectories or
guidelines for the current observation) and has no external dependencies.
"""

import math
import re
from collections import Counter

__all__ = ["TfidfIndex", "ExperienceStore", "RuleStore"]

_WORD_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text):
    return _WORD_RE.findall(str(text or "").lower())


class TfidfIndex:
    """TF-IDF cosine index over a list of text documents."""

    def __init__(self, documents=None):
        self.documents = []
        self._term_counts = []
        self._df = Counter()
        for document in documents or []:
            self.add(document)

    def add(self, document):
        tokens = _tokenize(document)
        self.documents.append(document)
        self._term_counts.append(Counter(tokens))
        self._df.update(set(tokens))
        return len(self.documents) - 1

    def __len__(self):
        return len(self.documents)

    def _idf(self, term):
        n = len(self.documents)
        return math.log((1 + n) / (1 + self._df.get(term, 0))) + 1.0

    def _weights(self, counts):
        return {term: count * self._idf(term) for term, count in counts.items()}

    def scores(self, query):
        if not self.documents:
            return []
        query_counts = Counter(_tokenize(query))
        if not query_counts:
            return [0.0] * len(self.documents)
        query_weights = self._weights(query_counts)
        query_norm = math.sqrt(sum(v * v for v in query_weights.values())) or 1.0
        results = []
        for counts in self._term_counts:
            weights = self._weights(counts)
            dot = sum(
                query_weights.get(term, 0.0) * weight
                for term, weight in weights.items()
            )
            norm = math.sqrt(sum(v * v for v in weights.values())) or 1.0
            results.append(dot / (query_norm * norm))
        return results

    def nearest(self, query, k=3):
        """Return the top-``k`` documents with a positive similarity."""
        scores = self.scores(query)
        order = sorted(
            range(len(scores)), key=lambda index: scores[index], reverse=True
        )
        return [
            self.documents[index] for index in order[:k] if scores[index] > 0.0
        ]


def _trajectory_document(trajectory):
    """Text used to match a trajectory: its task/first observation."""
    if isinstance(trajectory, dict):
        task = trajectory.get("task", "")
        steps = trajectory.get("steps") or []
    else:
        task = getattr(trajectory, "task", "")
        steps = getattr(trajectory, "steps", None) or []
    first_observation = ""
    if steps and isinstance(steps[0], dict):
        first_observation = steps[0].get("observation", "")
    return f"{task}\n{first_observation}"


class ExperienceStore:
    """Retrieve the most similar past trajectories for the current task."""

    def __init__(self, trajectories=None):
        self.trajectories = []
        self.index = TfidfIndex()
        for trajectory in trajectories or []:
            self.add(trajectory)

    def __len__(self):
        return len(self.trajectories)

    def add(self, trajectory):
        self.index.add(_trajectory_document(trajectory))
        self.trajectories.append(trajectory)
        return trajectory

    def nearest(self, query, k=3):
        hits = self.index.nearest(query, k=k)
        by_document = {
            _trajectory_document(trajectory): trajectory
            for trajectory in self.trajectories
        }
        return [by_document[doc] for doc in hits if doc in by_document]


class RuleStore:
    """Retrieve the most relevant guidelines/hints for the current task."""

    def __init__(self, rules=None):
        self.rules = list(rules or [])
        self.index = TfidfIndex(self.rules)

    def __len__(self):
        return len(self.rules)

    def add(self, rule):
        self.rules.append(rule)
        self.index.add(rule)

    def nearest(self, query, k=3):
        return self.index.nearest(query, k=k)
