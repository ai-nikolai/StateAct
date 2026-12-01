# ALFWorld

Install the environment:

```bash
pip install -r benchmarks/alfworld_runs/requirements.txt
alfworld-download
```

Start an OpenAI-compatible vLLM server:

```bash
python -m vllm.entrypoints.openai.api_server \
  --model Qwen/Qwen2.5-14B-Instruct --port 8000
```

Run through the new library:

```bash
python benchmarks/run.py \
  --benchmark alfworld \
  --agent stateact \
  --model Qwen/Qwen2.5-14B-Instruct \
  --url http://localhost:8000/v1 \
  --split ood_test \
  --num-envs 134 \
  --trial-name paper_repro_14b \
  --results-folder benchmarks/alfworld_runs/results
```

Score it:

```bash
python benchmarks/alfworld_runs/get_score.py --trial_name paper_repro_14b
```

The config is [`base_config.yaml`](base_config.yaml). Prompt builders live in
[`prompt_builders.py`](prompt_builders.py) and [`prompts/`](prompts/).

The cluster job is:

```bash
bash scripts/submit_library.sh alfworld
```
