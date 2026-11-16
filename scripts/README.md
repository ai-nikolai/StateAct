# Cluster run scripts

This directory runs the **new stateact library** (`stateact.agents` +
`stateact.envs` + `stateact.main_loop`) on one A100.

The job starts:

1. a local vLLM OpenAI-compatible server,
2. optionally the WebShop server container,
3. ReAct and StateAct via `benchmarks/run.py`.

## Submit

```bash
# ReAct + StateAct, Qwen2.5-14B-Instruct
bash scripts/submit_library.sh alfworld
bash scripts/submit_library.sh webshop
bash scripts/submit_library.sh textcraft

# ScienceWorld smoke first
SMOKE=1 bash scripts/submit_library.sh scienceworld

# ScienceWorld official run
bash scripts/submit_library.sh scienceworld
```

Logs: `logs/pbs/library_<benchmark>_<timestamp>.log`.

## Overrides

Variables are passed through the environment:

```bash
MODEL=Qwen/Qwen2.5-32B-Instruct \
AGENTS="react stateact" \
NUM_ENVS=20 \
KEEP_N_CONTEXT=-1 \
bash scripts/submit_library.sh alfworld
```

| Variable | Default | Notes |
| --- | --- | --- |
| `MODEL` | `Qwen/Qwen2.5-14B-Instruct` | local vLLM model |
| `AGENTS` | `react stateact` | space-separated |
| `KEEP_N_CONTEXT` | `-1` | full context |
| `NUM_ENVS` | 134 / 100 / 100 / 0 | ALFWorld / WebShop / TextCraft / ScienceWorld |
| `MAX_STEPS` | 50 / 15 / 40 / 100 | per benchmark |
| `MAX_MODEL_LEN` | 16000 | vLLM context |
| `SEED` | `42` ALFWorld, `-1` WebShop/TextCraft | `-1` omits `--seed` (paper protocol) |
| `SPLIT` | `ood_test` | ALFWorld |
| `SMOKE` | `0` | ScienceWorld one task |
| `SCIENCEWORLD_VARIATIONS` | `1` | variations per task |
| `RESULTS_FOLDER` | `benchmarks/<benchmark>_runs/results` | output root |
| `WEBSHOP_SIMG` | `benchmarks/webshop_runs/webshop.simg` | WebShop |
| `CONDA_ENV` | per benchmark | ALFWorld/WebShop/TextCraft/ScienceWorld |

All jobs write the unified result format:

```text
<results_folder>/<trial>/
  summary.csv
  episodes.csv
```

## SLURM

The body is scheduler-independent. Replace the `#PBS` header with the
equivalent `#SBATCH` header and submit with `sbatch`.

## Zero-shot experiments (ScienceWorld)

`submit_zero_shot.sh` runs one of six experiments (3 variants x 2 agents):

```bash
bash scripts/submit_zero_shot.sh react     zero-shot
bash scripts/submit_zero_shot.sh react     simple
bash scripts/submit_zero_shot.sh react     bootstrap
bash scripts/submit_zero_shot.sh stateact  zero-shot
bash scripts/submit_zero_shot.sh stateact  simple
bash scripts/submit_zero_shot.sh stateact  bootstrap
```

- `zero-shot`: evaluate the zero-shot agent on the 6 held-out test tasks.
- `simple`: discover on 6 fixed train tasks with 18 attempts, then evaluate.
- `bootstrap`: same, but the explorer is reseeded with each success.

Defaults: `ATTEMPTS=18`, `TRAIN_ENVS=6`, `DISCOVERY_VARIATIONS=3`,
`VARIATIONS=5` (test evaluation), `SEED=42` (vLLM and discovery selection).
The discovery tasks are pinned in
`benchmarks/scienceworld_runs/splits.py` (`DISCOVERY_SEED=1`).

Logs: `logs/pbs/zero_shot_<agent>_<variant>_<timestamp>.log`.
Results: `benchmarks/scienceworld_runs/results/zero_shot/<trial>/`
(`summary.csv`, `episodes.csv`, and `discovery.json`).
