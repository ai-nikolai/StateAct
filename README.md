# StateAct

Official implementation of **StateAct: Enhancing LLM Base Agents via
Self-prompting and State-tracking**
[arXiv:2410.02810](https://arxiv.org/abs/2410.02810)

StateAct is a state-tracking base agent for LLM agents. This repository runs it
on three benchmarks:

- **ALFWorld** — household text environments
- **WebShop** — simulated online shopping
- **TextCraft** — text-based crafting
- **ScienceWorld** — interactive science experiments (optional wrapper)

The current `v2` layout keeps the benchmark environments separate but shares
the agent, result format, analysis and cluster tooling.

---

## Install

Agent library (includes `requests`):

```bash
pip install stateact
# optional ScienceWorld wrapper:
pip install "stateact[scienceworld]"

# from a checkout, with development tools:
pip install -e ".[dev]"
```

Benchmark environments are installed separately because their dependencies
differ:

```bash
pip install -r benchmarks/alfworld_runs/requirements.txt    # env_alfworld
pip install -r benchmarks/webshop_runs/requirements.txt     # env_webshop
pip install -r benchmarks/textcraft_runs/requirements.txt   # env_textcraft
```

The agent library only needs `requests`. Benchmark scripts that use an
in-process local model additionally need `vllm` + `transformers`; those stay
in the per-benchmark requirements files.

---

## Standalone agent library

`stateact` is also a small agent library that is independent of the benchmark
runners.

```python
from stateact import (
    LLM, ReActAgent, AgentBenchAgent, StateActAgent,
    ReflexionAgent, AdaptAgent,
    BaseEnv, AlfworldEnv, TextcraftEnv, ScienceWorldEnv, WebshopEnv,
    main_loop,
)

llm = LLM(
    "Qwen/Qwen2.5-14B-Instruct",
    url="http://localhost:8000/v1",   # local vLLM server or remote API
    api_key_env="OPENAI_API_KEY",     # omit for a local server
)

agent = StateActAgent(
    llm=llm,
    example_trajectories="",          # string or list of dicts
    format="string",                  # "string" or "json"
    prompt_order=["goal", "thought", "action"],
)

env = AlfworldEnv("ood_test")         # BaseEnv wrapper
results = main_loop(agent, env, num_runs=1, preserve_context=False)
```

### Agents

| Agent | Response format |
| --- | --- |
| `ReActAgent` | `think: ...` / `action: ...` (auto `OK.` turn) |
| `AgentBenchAgent` | `THOUGHT: ...` / `ACTION: ...` |
| `StateActAgent(format="string")` | key/value lines, e.g. `goal: ...` |
| `StateActAgent(format="json")` | one JSON object with the same keys |
| `ReflexionAgent(base_agent)` | base agent + reflections after failures |
| `AdaptAgent(base_agent)` | base agent + plan/decompose retry (ADaPT-style) |

### Zero-shot discovery

`zero_shot.discover` samples an environment with a zero-shot agent, returns
every attempt as a trajectory, and lets you seed the next agent with the ones
that worked:

```python
from stateact import LLM, StateActAgent, zero_shot, main_loop

llm = LLM("Qwen/Qwen2.5-14B-Instruct", url="http://localhost:8000/v1")
train_env = AlfworldEnv("train")
train_env.preamble = "You are in a text-based household... commands: go to X, ..."

explorer = StateActAgent(llm=llm, mode="zero-shot",
                         system_prompt=train_env.preamble)
found = zero_shot.discover(
    explorer, train_env,
    total_attempts=20,      # episodes to try
    total_envs=10,          # env indices for bootstrap; metadata for simple
    strategy="bootstrap",   # or "simple"
    max_steps=50,
    annotate="auto",        # fill thoughts the agent did not produce
    extract_state="auto",   # batched JSON state when the agent has none
)

agent = StateActAgent(llm=llm, trajectories=found.successful)
results = main_loop(agent, train_env, num_runs=10)
# then evaluate `agent` on the test split
```

Strategies:

| Strategy | Behaviour |
| --- | --- |
| `simple` | `total_attempts` fresh `env.reset()` episodes; nothing fed back |
| `bootstrap` | `total_attempts` episodes over `total_envs` indices; every success is immediately added to the explorer's own examples (needs `total_attempts >= total_envs`) |
| `reflexion` | bootstrap loop + short verbal reflection after each failure |
| `adapt` | round-robin attempts wrapped in an ADaPT decompose-on-stall agent |
| `rag` | successes go into a TF-IDF `ExperienceStore` retrieved in-context |
| `deep-analysis` | every attempt gets a two-stage post-mortem (diagnose turning points/root cause, then distil non-duplicate general guidelines into a `RuleStore`); relevant guidelines are retrieved per observation, and distilled rules are stored in `metadata["deep_analysis_rules"]` and reused by the evaluation agent |

`DeepAnalyst` (in `stateact.deep_analysis`) can also be used directly:
`analyst = DeepAnalyst(llm); analyst.analyze(trajectory)` returns the
diagnosis and new rules; `analyst.retrieve(observation)` returns the
guidelines most relevant to the current step.

`found` is a `DiscoveryResult` and behaves like a dict:

```python
found["trajectories"]   # all attempts, each with task/steps/success/reward
found["successful"]     # only the successful ones (used for seeding)
found["success_rate"]   # successes / total_attempts
found["metadata"]       # domain, agent, steps, tokens, duration, successes, ...
found["attempts"]       # per-attempt rows, including errors
found.save("discovery.json")
```

`Trajectory.steps` holds `observation`, `action`, `thought` and `state`.
Agents render trajectories in their own format (`goal`/`thought`/`action` for
StateAct, `think`/`action` for ReAct), so one discovery can seed any agent.

**State extraction.** StateAct already emits a state every turn, so nothing
extra happens. ReAct/AgentBench do not, so `extract_state="auto"` asks the
model for a compact JSON state after each trajectory (one batched call per
trajectory, not per step) whenever some step has no state. Set it to `False`
to skip those calls.

`mode="zero-shot"` disables examples, and `env.preamble` is prepended to the
exploring agent's system prompt and restored afterwards. Benchmark preambles
live in `benchmarks/preambles.py`.

StateAct tracks state by default. Pass `--no-state-tracking` to
`benchmarks/run.py` or `benchmarks/run_zero_shot.py` to opt out. ScienceWorld
uses `goal/location/inventory/thought/action` and TextCraft uses
`goal/inventory/thought/action`; every discovered step also gets the batched
state annotation, so the seeded agent learns to track the environment state
instead of only goal/thought/action.

Every agent implements:

```python
action, state = agent.run_step(observation)
agent.reset()
```

### Context window

All agents (StateAct, ReAct, AgentBench) support `keep_n_context`:

```python
StateActAgent(llm=llm, keep_n_context=-1)  # keep everything (default)
StateActAgent(llm=llm, keep_n_context=0)   # only the current observation
StateActAgent(llm=llm, keep_n_context=1)   # last observation/response pair
StateActAgent(llm=llm, keep_n_context=3)   # last 3 interaction pairs
```

The original system prompt, format instructions and few-shot
`example_trajectories` are **always kept**. Only the interaction history is
truncated.

### Environments

`BaseEnv` defines:

```python
observation = env.reset()
observation = env.step(action)
env.done     # bool
env.reward   # float
env.info     # dict
```

Wrappers: `AlfworldEnv`, `TextcraftEnv`, `ScienceWorldEnv`, and `WebshopEnv`
(adapts a WebShop server client).

### Main loop

```python
from stateact import ScienceWorldEnv, main_loop

# ScienceWorld (optional; needs
#   pip install "stateact[scienceworld]")
sci = ScienceWorldEnv("boil", variation=0, simplification="easy")
main_loop(agent, sci, num_runs=1)

# fresh agent each episode
main_loop(agent, env, num_runs=5, preserve_context=False)

# keep agent memory/reflections (Reflexion style)
main_loop(agent, env, num_runs=5, preserve_context=True)
```

### Reflexion, ADaPT, RAG and SFT traces

```python
from stateact import ReflexionAgent, AdaptAgent
from stateact.retrieval import ExperienceStore

reflexive = ReflexionAgent(agent)          # reflections after failed attempts
adaptive = AdaptAgent(agent, max_depth=2)  # plan/decompose on stall markers

store = ExperienceStore(found["successful"])  # TF-IDF retrieval over trajectories
agent.retriever = store
```

- `ReflexionAgent` remembers one short reflection per failed attempt in the
  base agent's static memory. Retries use the same task
  (`reset(same_task=True)` on ALFWorld and WebShop).
- `AdaptAgent` asks the model for a short plan when the observation shows a
  failure marker, injecting it into static memory (not the observation) so
  the agent's output format is preserved.
- `ExperienceStore` is a dependency-free TF-IDF index; the agent injects
  its nearest discovered trajectories into the prompt.

Every run also writes `traces.jsonl` next to `episodes.csv`: one SFT-ready
record per episode with `task`, `domain`, outcome fields and a `messages`
list (`system` / `user` / `assistant`). Helpers live in `stateact.sft`
(`TraceRecorder`, `messages_from_agent`, `sft_pairs`). Recording only — no
training is performed.

Runner flags (`benchmarks/run.py`):

```bash
--adapt --adapt-depth 2            # wrap the agent with ADaPT
--reflexion-trials 3               # Reflexion trials per environment
--retrieval-memory discovery.json  # seed a RAG ExperienceStore
--no-state-tracking                # StateAct without state tracking
```

### Model providers

Only OpenAI-compatible HTTP endpoints are supported by the library:

```bash
# local vLLM server
python -m vllm.entrypoints.openai.api_server \
  --model Qwen/Qwen2.5-14B-Instruct --port 8000
```

```python
llm = LLM("Qwen/Qwen2.5-14B-Instruct", url="http://localhost:8000/v1")
```

Remote APIs use the same interface; pass `api_key_env` or
`STATEACT_LLM_API_KEY`. Environment variables supported by
`LLM.from_env(...)` are `STATEACT_LLM_URL`, `STATEACT_LLM_API_KEY`,
`STATEACT_LLM_API_KEY_ENV` and `STATEACT_LLM_MODE`.

The benchmark scripts still have the older in-process `VLLMChat` backend for
exact paper reproduction; that is separate from the library's `LLM` client.

---

## Reproduction results (paper Table 2)

Paper settings: StateAct, Qwen2.5-14B-Instruct, greedy decoding.

| Benchmark | Paper | Seed 42 | No seed | Exact setting |
| --- | --- | --- | --- | --- |
| ALFWorld | **0.78** | **0.776119** (104/134) | — | `--seed 42` |
| WebShop | **0.33** | 0.29 (29/100) | **0.34** (34/100) | `--seed -1` |
| TextCraft | **0.37** | 0.41 (41/100) | **0.36** (36/100) | `--seed -1` |

Notes:

- ALFWorld matches the paper at two-decimal precision (0.78).
- WebShop no-seed and TextCraft no-seed are each within one environment of the
  paper (34 vs 33 and 36 vs 37).
- vLLM is not bit-deterministic at temperature 0; a single run can move by a
  few environments. The no-seed setting matches the original paper scripts.
- Seed-42 runs are shown for comparison and are not the paper setting.

Full ALFWorld log:

```text
Overall (mean) Score: 0.776119 with 104 successful envs and a total of 134 envs.
```

---

## Run everything on the A100 cluster (PBS)

One job starts a local vLLM server and runs both ReAct and StateAct:

```bash
# ALFWorld
bash scripts/submit_library.sh alfworld

# WebShop (starts the WebShop container too)
WEBSHOP_SIMG=/path/to/webshop.simg bash scripts/submit_library.sh webshop

# TextCraft
bash scripts/submit_library.sh textcraft

# ScienceWorld: smoke first, then official
SMOKE=1 bash scripts/submit_library.sh scienceworld
bash scripts/submit_library.sh scienceworld
```

Override the model or run settings through the environment:

```bash
MODEL=Qwen/Qwen2.5-32B-Instruct \
AGENTS="react stateact" \
NUM_ENVS=20 \
KEEP_N_CONTEXT=-1 \
bash scripts/submit_library.sh alfworld
```

Logs: `logs/pbs/library_<benchmark>_<timestamp>.log`.

---

## Run locally

Start an OpenAI-compatible vLLM server once:

```bash
python -m vllm.entrypoints.openai.api_server \
  --model Qwen/Qwen2.5-14B-Instruct --port 8000
```

Then use the generic runner:

```bash
# ALFWorld
python benchmarks/run.py \
  --benchmark alfworld --agent stateact \
  --model Qwen/Qwen2.5-14B-Instruct \
  --url http://localhost:8000/v1 \
  --split ood_test --num-envs 134 \
  --trial-name paper_repro_14b \
  --results-folder benchmarks/alfworld_runs/results

# WebShop (server must be running)
python benchmarks/run.py \
  --benchmark webshop --agent stateact \
  --model Qwen/Qwen2.5-14B-Instruct \
  --url http://localhost:8000/v1 \
  --webshop-url ./benchmarks/webshop_runs/tmp/webshop.sock \
  --num-envs 100 --trial-name paper_repro_14b \
  --results-folder benchmarks/webshop_runs/results

# TextCraft
python benchmarks/run.py \
  --benchmark textcraft --agent stateact \
  --model Qwen/Qwen2.5-14B-Instruct \
  --url http://localhost:8000/v1 \
  --num-envs 100 --trial-name paper_repro_14b \
  --results-folder benchmarks/textcraft_runs/results

# ScienceWorld (optional)
python benchmarks/run.py \
  --benchmark scienceworld --agent stateact \
  --model Qwen/Qwen2.5-14B-Instruct \
  --url http://localhost:8000/v1 \
  --smoke --trial-name scienceworld_smoke \
  --results-folder benchmarks/scienceworld_runs/results
```

Use `--agent react`, `--agent agentbench` or `--agent stateact-json` for the
other agents. `--keep-n-context -1` is the default.

### API / URL models

The library only uses OpenAI-compatible endpoints, so a remote API needs no
extra code:

```bash
python benchmarks/run.py \
  --benchmark alfworld --agent stateact \
  --model my-model \
  --url https://api.example.com/v1 \
  --api-key-env MY_API_KEY \
  --trial-name api_test
```

---

## Results

Every benchmark writes the same files:

```text
<results_folder>/<trial>/
  summary.csv    # one row per agent/run
  episodes.csv   # one row per environment episode
  traces.jsonl   # SFT-ready per-episode traces (messages)
```

Common summary columns:

```text
run_id, benchmark, agent, model, trial, split, num_envs, score,
success_rate, failure_rate, avg_reward, avg_steps,
started_at, finished_at, details
```

Common episode columns:

```text
run_id, benchmark, agent, model, trial, env_idx, env_type,
success, done, reward, steps, error, early_stop, details
```

Benchmark-specific values live in the `details` JSON column. There is no
legacy result loader: the old branch contains the old formats.

---

## Analysis

Notebooks are in [`analysis/`](analysis):

- [`analysis/alfworld.ipynb`](analysis/alfworld.ipynb)
- [`analysis/webshop.ipynb`](analysis/webshop.ipynb)
- [`analysis/textcraft.ipynb`](analysis/textcraft.ipynb)

CLI:

```bash
python -m stateact.analysis alfworld --trial-name paper_repro_14b_fixed
python -m stateact.analysis webshop  benchmarks/webshop_runs/results/paper_repro_14b --best
python -m stateact.analysis textcraft benchmarks/textcraft_runs/results/paper_repro_14b
```

Python:

```python
from stateact.analysis import load_summary, load_episodes, summarise

episodes = load_episodes("benchmarks/alfworld_runs/results/paper_repro_14b_fixed")
runs = summarise("benchmarks/webshop_runs/results/paper_repro_14b")
```

---

## Repository layout

```text
stateact/
  agents.py       # ReAct, AgentBench, StateAct (string/JSON), Reflexion, ADaPT
  llms.py         # OpenAI-compatible LLM client (requests)
  envs/           # BaseEnv + ALFWorld/TextCraft/ScienceWorld/WebShop wrappers
  main_loop.py    # run an agent on an environment
  zero_shot.py    # discover trajectories by zero-shot exploration
  parsing.py      # action extraction / observation normalisation
  results.py      # unified summary.csv / episodes.csv + RunLogger
  scoring.py      # score one run
  analysis/       # loaders for the unified format

benchmarks/
  run.py                 # generic library runner
  alfworld_runs/         # ALFWorld prompts/config
  webshop_runs/          # WebShop prompts + server client
  textcraft_runs/        # TextCraft prompts
  scienceworld_runs/     # ScienceWorld docs/requirements

analysis/         # unified analysis notebooks
examples/         # standalone library examples
scripts/          # library-based PBS jobs
tests/            # unit tests (no benchmark install required)
```

---

## Development

```bash
make test     # pytest
make lint     # ruff + PBS syntax
make build    # wheel + sdist
make compile  # byte-compile all entry points
```

CI runs the same checks on Python 3.9–3.12.

---

## Citation

A machine-readable citation is in [`CITATION.cff`](CITATION.cff).

```bibtex
@article{rozanov2024stateactstatetrackingreasoning,
  title={StateAct: State Tracking and Reasoning for Acting and Planning with Large Language Models},
  author={Nikolai Rozanov and Marek Rei},
  year={2024},
  eprint={2410.02810},
  archivePrefix={arXiv},
  primaryClass={cs.AI},
  url={https://arxiv.org/abs/2410.02810}
}
```

---

(C) Nikolai Rozanov 2024–Present
