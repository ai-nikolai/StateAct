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

Zero-shot discovery experiments (ScienceWorld: zero-shot vs simple vs
bootstrap, ReAct and StateAct) run through
[`run_zero_shot.py`](run_zero_shot.py); see
[`../scripts/README.md`](../scripts/README.md).

## Layout

```text
benchmarks/
  run.py                 # generic library runner
  alfworld_runs/         # config, prompts, prompt builders
  webshop_runs/          # prompt artefacts + server client
  textcraft_runs/        # prompt artefacts
  scienceworld_runs/     # docs/requirements
```

## Cluster

`scripts/submit_library.sh <benchmark>` starts a vLLM server and runs both
ReAct and StateAct. ScienceWorld supports `SMOKE=1` for one task/variation.

See [`../scripts/README.md`](../scripts/README.md) for overrides.
