# Policy runner (plan P6.8)

Exported sim policies on the Jetson: TensorRT engine, output equivalence against PyTorch, and a ROS 2 runner in
shadow mode (publishes under `/policy/<name>/` only). How it fits together: runbooks/sim2real.md.

| File | What |
|---|---|
| `policy_runner/trt_engine.py` | one-input/one-output TensorRT engine at batch 1; device buffers through libcudart (ctypes) |
| `policy_runner/equivalence.py` | the engine against `reference.npz` (atol 1e-4, rtol 1e-3); writes `equivalence.json` |
| `policy_runner/shadow.py` | the runner's logic without ROS: topics, the startup refusals, the governor shadow for twist policies |
| `policy_runner/node.py` | the ROS 2 node |
| `fetch_export.py` | download an export from MLflow and check its sha256 (on the Ansible controller) |
| `Dockerfile` | `homelab/policy-runner:kilted-1` (build context `robots/`): ROS 2 Kilted + rmw_zenoh + numpy; TensorRT is mounted from the host |

Deployed by `hosts/playbooks/policy-runner.yml` (role `policy_runner`). Tests (no ROS, no TensorRT):
`PYTHONPATH=.:../safety/governor python -m pytest -q tests`.
