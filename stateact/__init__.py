"""StateAct — state tracking and reasoning for acting and planning with LLMs.

Reference implementation for https://arxiv.org/abs/2410.02810

This package factors out the parts of the original per-environment scripts
that are shared between ALFWorld, WebShop and TextCraft:

:mod:`stateact.parsing`
    Extraction of an action from a raw LLM response, plus observation
    normalisation.  Standard library only.
:mod:`stateact.agents`
    Reasoning agents: ReAct, AgentBench, StateAct (string/JSON), Reflexion
    and ADaPT.
:mod:`stateact.llms`
    The standalone OpenAI-compatible ``LLM`` client used by the agents.
:mod:`stateact.envs`
    ``BaseEnv`` plus ALFWorld, WebShop and TextCraft wrappers.
:mod:`stateact.main_loop`
    Run an agent on an environment for one or more episodes.
:mod:`stateact.results`
    The unified ``summary.csv`` / ``episodes.csv`` format and ``RunLogger``.
:mod:`stateact.scoring`
    Reading and aggregating run logs.
:mod:`stateact.analysis`
    Loaders and summaries for the unified ``summary.csv`` / ``episodes.csv``
    format.

Benchmark-specific code lives under ``benchmarks/`` and uses this package
through the public API::

    from stateact import LLM, StateActAgent, AlfworldEnv, main_loop

    python -m benchmarks.run --benchmark alfworld --agent stateact ...
"""

__version__ = "2.2.0"

from stateact.agents import (  # noqa: E402
    AdaptAgent,
    AgentBenchAgent,
    BaseAgent,
    ReActAgent,
    ReflexionAgent,
    StateActAgent,
)
from stateact.envs import (  # noqa: E402
    AlfworldEnv,
    BaseEnv,
    ScienceWorldEnv,
    TextcraftEnv,
    WebshopEnv,
)
from stateact.llms import LLM  # noqa: E402
from stateact.main_loop import main_loop  # noqa: E402
from stateact import zero_shot  # noqa: E402
from stateact.deep_analysis import DeepAnalyst  # noqa: E402
from stateact.retrieval import ExperienceStore, RuleStore, TfidfIndex  # noqa: E402
from stateact.sft import TraceRecorder  # noqa: E402
from stateact.zero_shot import DiscoveryResult, Trajectory  # noqa: E402

__all__ = [
    "add_repo_root_to_path",
    "__version__",
    "LLM",
    "BaseAgent",
    "ReActAgent",
    "AgentBenchAgent",
    "StateActAgent",
    "ReflexionAgent",
    "AdaptAgent",
    "BaseEnv",
    "AlfworldEnv",
    "ScienceWorldEnv",
    "TextcraftEnv",
    "WebshopEnv",
    "main_loop",
    "zero_shot",
    "DeepAnalyst",
    "Trajectory",
    "DiscoveryResult",
    "TfidfIndex",
    "ExperienceStore",
    "RuleStore",
    "TraceRecorder",
]


def add_repo_root_to_path():
    """Put the repository root on ``sys.path`` so ``import stateact`` works.

    Legacy benchmark scripts were executed as plain files, which makes
    ``sys.path[0]`` their own directory. This helper keeps that layout working
    while also allowing ``python -m benchmarks.run``.

    Returns the repository root path that was (or already is) importable.
    """
    import os
    import sys

    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    return repo_root
