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
