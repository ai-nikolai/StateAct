# WebShop

## Start the server

```bash
mkdir -p benchmarks/webshop_runs/tmp
docker run --rm -v ./benchmarks/webshop_runs/tmp:/tmp \
  ainikolai/webshop:latest "unix:///tmp/webshop.sock"
```

Or on a cluster, use the Singularity image:

```bash
bash scripts/submit_library.sh webshop
```

## Run through the new library

```bash
python -m vllm.entrypoints.openai.api_server \
  --model Qwen/Qwen2.5-14B-Instruct --port 8000
```

```bash
python benchmarks/run.py \
  --benchmark webshop \
  --agent stateact \
  --model Qwen/Qwen2.5-14B-Instruct \
  --url http://localhost:8000/v1 \
  --webshop-url ./tmp/webshop.sock \
  --num-envs 100 \
  --trial-name paper_repro_14b \
  --results-folder benchmarks/webshop_runs/results
```

The server client is in [`env.py`](env.py); few-shot prompts are in
[`prompts.py`](prompts.py).

Cluster job:

```bash
WEBSHOP_SIMG=/path/to/webshop.simg bash scripts/submit_library.sh webshop
```
