# ScienceWorld

ScienceWorld is optional and runs a JVM simulator.

```bash
pip install "stateact[scienceworld]"
module load Java/11.0.20   # on the cluster
```

Run a smoke test first:

```bash
python benchmarks/run.py \
  --benchmark scienceworld \
  --agent stateact \
  --model Qwen/Qwen2.5-14B-Instruct \
  --url http://localhost:8000/v1 \
  --smoke \
  --trial-name scienceworld_smoke \
  --results-folder benchmarks/scienceworld_runs/results
```

Official run (all tasks, one variation each):

```bash
python benchmarks/run.py \
  --benchmark scienceworld \
  --agent stateact \
  --model Qwen/Qwen2.5-14B-Instruct \
  --url http://localhost:8000/v1 \
  --scienceworld-variations 1 \
  --trial-name paper_repro_14b \
  --results-folder benchmarks/scienceworld_runs/results
```

Cluster jobs:

```bash
SMOKE=1 bash scripts/submit_library.sh scienceworld
bash scripts/submit_library.sh scienceworld
```

The environment wrapper is `stateact.envs.ScienceWorldEnv`.

## Train/test split

ScienceWorld has no official split, so we hold out 6 of the 30 tasks
(sorted, sampled with `random.Random(0)`); the remaining 24 are the train set:

| Split | Tasks |
| --- | --- |
| train (24) | see [`splits.py`](splits.py) |
| test (6) | `test-conductivity`, `identify-life-stages-1`, `mendelian-genetics-unknown-plant`, `identify-life-stages-2`, `change-the-state-of-matter-of`, `find-plant` |

The lists are pinned in [`splits.py`](splits.py). Pass `--split train`,
`--split test` or `--split all` (default) to the runner, e.g.

```bash
python benchmarks/run.py --benchmark scienceworld --agent stateact \
  --model Qwen/Qwen2.5-14B-Instruct --url http://localhost:8000/v1 \
  --split train --scienceworld-variations 1 \
  --trial-name sw_train --results-folder benchmarks/scienceworld_runs/results
```

## Prompts

ReAct uses the published ScienceWorld prompt from
[AgentBoard](https://github.com/hkust-nlp/AgentBoard): the command grammar
plus an expert `ACTION:`/`OBSERVATION:` trajectory.

> Ma et al., *AgentBoard: An Analytical Evaluation Board of Multi-turn LLM
> Agents*, NeurIPS 2024 Datasets & Benchmarks.

The prompt is vendored in [`prompts.py`](prompts.py); StateAct uses the same
command grammar with its `goal`/`thought`/`action` output format.
