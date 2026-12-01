# TextCraft

Install the environment:

```bash
pip install -r benchmarks/textcraft_runs/requirements.txt
```

Start an OpenAI-compatible vLLM server, then:

```bash
python benchmarks/run.py \
  --benchmark textcraft \
  --agent stateact \
  --model Qwen/Qwen2.5-14B-Instruct \
  --url http://localhost:8000/v1 \
  --num-envs 100 \
  --max-steps 40 \
  --trial-name paper_repro_14b \
  --results-folder benchmarks/textcraft_runs/results
```

Few-shot prompt artefacts are in [`prompts.py`](prompts.py).

Success is environment-scored: the episode counts only when the environment
reports the goal crafted (`reward == 1`). The model's `Task Completed!` claims
are not trusted — models emit them after sub-goals (e.g. after crafting paper),
which previously produced episodes with reward 0 counted as wins.

Cluster job:

```bash
bash scripts/submit_library.sh textcraft
```
