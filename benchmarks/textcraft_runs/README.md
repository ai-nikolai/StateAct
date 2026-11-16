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

Cluster job:

```bash
bash scripts/submit_library.sh textcraft
```
