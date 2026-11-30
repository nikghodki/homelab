# Sim to real: export, TensorRT on the Jetson, shadow runner (plan P6.8)

A policy trained in simulation goes to the Jetson in checked steps. No robot is connected yet, so the last step runs
in **shadow mode only**: the policy sees observations and publishes what it would do on its own topics; nothing it
publishes moves anything.

```
MLflow model version --export (dgx-2)--> policy.onnx + reference.npz + manifest.json   (run artifacts export/<model>-v<version>/)
  --fetch (controller, sha256 checked)--> Jetson --trtexec--> policy.plan --equivalence (must pass)--> ROS 2 shadow runner
```

| Step | Where | What |
|---|---|---|
| Export | dgx-2: `robots/sim/export/export_policy.py`, compose service `policy-export` (Playground 1.x image), or `simq submit ... --export` | Rebuilds the actor from the registered version's checkpoint as Playground's deploy code does, exports it with RSL-RL (observation normalizer + MLP + deterministic action, opset 18, one self-contained file) and writes 512 reference inputs (the normalizer's running mean ± std, plus all zeros) with PyTorch's actions |
| Fetch | the Ansible controller: `robots/policy_runner/fetch_export.py` | Downloads the three files from MLflow; fails unless `policy.onnx` matches the manifest's sha256 |
| Engine | the Jetson: `trtexec --noTF32` | FP32 TensorRT engine, built on the device that runs it (engines are tied to the GPU and the TensorRT version) |
| Equivalence | the Jetson: `python3 -m policy_runner.equivalence` | Every action component within 1e-4 + 1e-3·\|reference\| of PyTorch for every reference input; writes `equivalence.json`; the playbook stops if it fails |
| Shadow runner | the Jetson: systemd `policy-runner-<name>`, image `homelab/policy-runner:kilted-1` (`robots/policy_runner`) | ROS 2 Kilted over Zenoh, JetPack's TensorRT mounted read-only; refuses to start without a passed equivalence check for this exact ONNX file |

Only Playground 1.x policies export for now (the script rebuilds the actor through Playground's own registry).

## Run it

On dgx-2, as part of a queued job (train → evaluate → register → export; runbooks/sim-queue.md):

```bash
simq submit playground1 --min-reward 1 --register so101-pick-cube --export -- --env SO101PickCube --overrides '{"max_iterations": 300}'
```

or for a version that exists already:

```bash
docker compose -f /srv/simq/repo/hosts/stacks/sim/compose.yaml --profile jobs run --rm policy-export --model so101-pick-cube --version 1
```

Then on dgx-1, with the version in `policy_runner_policies` (role `policy_runner`, defaults):

```bash
source ~/.venvs/ansible/bin/activate && export PATH=$HOME/.local/bin:$PATH && cd ~/homelab/hosts
ansible-playbook playbooks/policy-runner.yml --check --diff
ansible-playbook playbooks/policy-runner.yml
```

The playbook builds the engine and runs the check again only when the export files change.

## The shadow runner

| Topic | Type | |
|---|---|---|
| `/policy/<name>/obs` | `std_msgs/Float32MultiArray` | in: the policy's observation vector (wrong length: counted, not run) |
| `/policy/<name>/action` | `std_msgs/Float32MultiArray` | out: what the policy would do |
| `/policy/<name>/status` | `std_msgs/String` (JSON, 1 Hz) | out: `mode: shadow`, inferences, rejected observations, latency, model, version, ONNX sha256 |
| `/policy/<name>/cmd_vel_proposed`, `.../cmd_vel_governed` | `geometry_msgs/Twist` | out, `kind: twist` only: the action as a velocity, and what the safety governor's logic (`safety_governor.core` with `robots/safety/limits.yaml`, fed `/scan`) would let through |

In topic names `<name>` has every character but letters and digits replaced by `_` (ROS allows no `-`):
`so101-pick-cube` → `/policy/so101_pick_cube/`. Startup refuses an output outside `/policy/<name>/` or on the
actuator topics (`/cmd_vel`, `/cmd_vel_in`, `/safety/*`). There is no live mode; going live will be its own change,
behind the governor on the robot.

Try it on the Jetson (`ros2-kilted` runs the ROS CLI in the Zenoh router's container):

```bash
ros2-kilted topic echo --once /policy/so101_pick_cube/action &
ros2-kilted topic pub --times 3 --rate 2 /policy/so101_pick_cube/obs std_msgs/msg/Float32MultiArray "{data: [0.0, ... 24 values]}"
ros2-kilted topic echo --once /policy/so101_pick_cube/status
```

## Checked 2026-11-29

- `so101-pick-cube` v1 (Playground 1.x `SO101PickCube`, 300 iterations): 24 observations → 6 joint actions; ONNX 724 KB.
- Jetson Orin Nano Super (L4T R39.2, TensorRT 10.16.2): engine built in 10 s, GPU compute 0.04 ms; equivalence over
  512 inputs: max abs error 2.4e-6, 0 violations; 0.15 ms per call from Python. The same inside the runner container
  with the mounted TensorRT.
- Over ROS 2: the all-zero observation on `/policy/so101_pick_cube/obs` came back on `.../action` within 5e-6 of
  PyTorch's reference; status `mode: shadow`, 0.84 ms per inference.
- The whole chain from the queue: `simq submit playground1 ... --register so101-pick-cube --export` (60 iterations)
  registered and exported v3 in 134 s; v3 fetched (sha256 ok), built and passed on the Jetson (max abs error 1.9e-6).

## Not done yet

A robot: the SO-101 arm (Playground 1.x ships its real-robot driver) or the mobile base (a `twist` policy from P6.7);
observations from real sensors; a live mode behind the governor; an FP16 engine (looser tolerance).
