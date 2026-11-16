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

Success follows the original runner: an episode also ends (and counts as
success) when the model claims `Task Completed!`. The environment only signals
done when the crafted item matches its goal, and some goals are reported by
name, so the two disagree. Pass `stop_when=None` to `run_episode` for the
strict environment-scored variant.

Cluster job:

```bash
bash scripts/submit_library.sh textcraft
```
