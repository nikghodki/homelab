# Sim job queue (plan P6.6)

Temporal workflow `SimJob` (namespace `sim`, task queue `sim-dgx-2`): wait for memory and train (through
`../measure.sh`), evaluate the MLflow run against a reward gate, register the policy in the MLflow model registry. The
worker runs on dgx-2 (role `sim_queue`); `simq` is the CLI. How to use and deploy it: runbooks/sim-queue.md.

| File | What |
|---|---|
| `simq/workflows.py` | `SimJob` and its data (`JobSpec`, results) |
| `simq/activities.py` | `train` (memory wait + `measure.sh`, heartbeats, `docker stop` on cancel), `evaluate`, `register` |
| `simq/worker.py` | the worker: one activity at a time |
| `simq/cli.py` | `simq submit / list / show / cancel` |
| `simq/config.py` | settings from the environment, the per-service reward metric and artifact, the mTLS client |
| `requirements.in`, `requirements.txt` | `temporalio`, compiled with hashes (`uv pip compile --universal --python-version 3.12 --generate-hashes`) |

Tests (stub activities in Temporal's time-skipping server, the gate, the CLI):
`pip install --require-hashes --no-deps --target /tmp/simq-deps -r requirements.txt && PYTHONPATH=.:/tmp/simq-deps python -m pytest -q tests`.
