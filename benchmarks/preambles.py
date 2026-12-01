"""Environment preambles for zero-shot discovery.

The text lives in each benchmark folder; the library itself stays free of
benchmark wording.
"""


def get_preamble(benchmark):
    """Return the zero-shot preamble for ``benchmark``."""
    if benchmark == "alfworld":
        from benchmarks.alfworld_runs.preamble import PREAMBLE
    elif benchmark == "webshop":
        from benchmarks.webshop_runs.prompts import PREAMBLE
    elif benchmark == "textcraft":
        from benchmarks.textcraft_runs.prompts import PREAMBLE
    elif benchmark == "scienceworld":
        from benchmarks.scienceworld_runs.prompts import PREAMBLE
    else:
        raise ValueError(f"Unknown benchmark: {benchmark}")
    return PREAMBLE


def apply_preamble(env, benchmark):
    """Set ``env.preamble`` for ``benchmark`` and return the environment."""
    env.preamble = get_preamble(benchmark)
    return env
