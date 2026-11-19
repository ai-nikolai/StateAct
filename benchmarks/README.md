# Benchmarks

Every benchmark now uses the standalone `stateact` library:

```text
stateact.LLM
stateact.ReActAgent / StateActAgent / AgentBenchAgent
stateact.envs.*Env
stateact.main_loop
```

The generic runner is [`run.py`](run.py):

```bash
python benchmarks/run.py --benchmark <alfworld|webshop|textcraft|scienceworld> \
  --agent <react|agentbench|stateact|stateact-json> \
  --model Qwen/Qwen2.5-14B-Instruct \
  --url http://localhost:8000/v1 \
  --trial-name <name>
```

The model URL must be an OpenAI-compatible server (local vLLM or remote).

Each benchmark owns its prompt/history/parsing quirks in
`<bench>_runs/agent.py` (output keys, history format, stop tokens, action
correction, single-call fallback), so `run.py` and `run_zero_shot.py` stay
generic.

Zero-shot discovery experiments (ScienceWorld: zero-shot vs simple vs
bootstrap, ReAct and StateAct) run through
[`run_zero_shot.py`](run_zero_shot.py); see
[`../scripts/README.md`](../scripts/README.md).

## Layout

```text
benchmarks/
  run.py                 # generic library runner
  run_zero_shot.py       # discovery experiments (all benchmarks)
  preambles.py           # zero-shot environment preambles
  alfworld_runs/         # config, prompts, agent.py (keys, correction)
  webshop_runs/          # prompt artefacts, agent.py, server client
  textcraft_runs/        # prompt artefacts, agent.py
  scienceworld_runs/     # prompts, agent.py, splits, requirements
```

## Cluster

`scripts/submit_library.sh <benchmark>` starts a vLLM server and runs both
ReAct and StateAct. ScienceWorld supports `SMOKE=1` for one task/variation.

See [`../scripts/README.md`](../scripts/README.md) for overrides.
