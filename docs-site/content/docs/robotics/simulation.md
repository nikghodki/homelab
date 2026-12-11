---
title: "Simulation (Isaac Lab, MuJoCo, Isaac Sim)"
description: "On-demand simulation: training jobs on dgx-2, Isaac Sim RTX sensors and the livestreamed UI on dgx-1; images, how to run them, measured throughput and memory, MLflow logging."
---

Isaac Lab 3.0 and MuJoCo Playground run as on-demand training containers on **dgx-2**; Isaac Sim 6.2 runs on
**dgx-1**. Plan P6.2–P6.4; `hosts/stacks/sim/compose.yaml`; runbooks/simulation.md.

## Jobs

Both services are in the compose profile `jobs`: they never start on their own (`restart: "no"`), are capped at
16 GiB cgroup memory (`mem_limit` and `memswap_limit`), drop all capabilities, `no-new-privileges`, bridge network,
2 GiB shm, all GPUs, and are removed when they exit.

| Service | Image | What |
|---|---|---|
| `isaaclab` | `homelab/isaaclab:3.0.0-kitless-mlflow3.18.0-moviepy1.0.3`, built locally from `robots/sim/isaaclab/Dockerfile`: NVIDIA's `nvcr.io/nvidia/isaac-lab:3.0.0-kitless` (NGC, multi-arch, pinned by digest) plus only `mlflow-skinny` 3.18.0 (every existing package held at its version; the build fails if one changes) | Isaac Lab 3.0.0, Newton physics, headless, no Isaac Sim (no EULA, no RTX rendering). Ubuntu 24.04, Python 3.12, PyTorch 2.11 cu130, RSL-RL 5.5.1, skrl 2.1.0. Entrypoint `robots/sim/isaaclab/train_mlflow.py` (mounted read-only, takes the `isaaclab` command's arguments). Logs in volume `sim_isaaclab-logs` |
| `playground1` | `homelab/mujoco-playground:1.1.0-torch2.11.0-mlflow3.18.0`, built locally from `robots/sim/playground1` | MuJoCo 4.0 + MuJoCo Warp 4.0 + Playground 1.1.0, PyTorch 2.11 cu130, RSL-RL 5.4.2. Other tasks than 0.2.0: SO-101/Trossen pick-cube (state and pixels), Cartpole, G1 motion tracking. Menagerie assets in the image (no egress). SO-101 pick-cube, 300 iterations: 661 s, 89.5 k steps/s, final reward 189 |
| `mujoco` | `homelab/mujoco-playground:0.2.0-jax0.9.2-mlflow3.18.0-ffmpeg0.6.0`, built locally from `robots/sim/mujoco` | MuJoCo 3.6 + MJX + Playground 0.2.0, JAX 0.9.2 on CUDA 13, Brax 0.14.2 PPO, warp-lang 1.12.0, mlflow-skinny 3.18.0. `XLA_PYTHON_CLIENT_PREALLOCATE=false`, `XLA_PYTHON_CLIENT_MEM_FRACTION=0.15` |

Both images live only in dgx-2's local Docker (MuJoCo isn't built in CI: about 12 GB of CUDA wheels). Compose builds
only when a tag is missing: bump the tag when a Dockerfile changes.


## Isaac Sim (dgx-1)

Isaac Sim 6.2.0 from NGC (`nvcr.io/nvidia/isaac-sim:6.2.0`, pinned by digest) is the full simulator: RTX cameras
(RGB, depth) and RTX LiDAR, which Isaac Lab's kit-less image can't render, plus the Kit UI. It runs on dgx-1 because
dgx-1 has ~100 GiB free and dgx-2 ~27 GiB with DGXMM loaded. Its own stack, `hosts/stacks/isaacsim`, deployed by
`playbooks/isaacsim.yml` to `/opt/homelab/isaacsim`. Starting Isaac Sim accepts NVIDIA's Isaac Sim license
(`ACCEPT_EULA=Y`); usage data collection stays off (`PRIVACY_CONSENT` unset).

| Service | What |
|---|---|
| `gate` | Always on. Caddy on `192.168.86.44:8211`: 403 without the front door's `X-Edge-Origin` token; `/sign_in*` (the WebRTC signaling WebSocket) to Kit on loopback, the rest to the viewer; 503 "Isaac Sim isn't running" when it's stopped |
| `isaacsim` | On demand (profile `isaacsim`). The full Isaac Sim app streamed over WebRTC (host network). 3.5 GiB + 2.2 GB GPU idle |
| `viewer` | On demand. NVIDIA's browser WebRTC client (from the image's `isaac-sim-web-viewer` skill), on `127.0.0.1:8210`, built for signaling through `wss://isaac.nghodki.ai` |
| `smoke` | On demand. `robots/sim/isaacsim/sensor_smoke.py`, headless: one RTX camera frame (RGB + depth) and one RTX LiDAR scan of an asset-free scene, to volume `isaacsim_out`; exit 1 on a blank image, no points or an error. 26 s warm, ~3 min cold |
| `init` | Hands the cache volumes to the image's user 1234 before the others start |

**The UI: https://isaac.nghodki.ai.** Start Isaac Sim on dgx-1 with
`sudo docker compose -f /opt/homelab/isaacsim/compose.yaml --profile isaacsim up -d viewer`, then open the URL in a
Chromium browser on the home LAN and sign in (Pocket ID, admins). One tab at a time; stop it with
`... stop viewer isaacsim`. The page and the signaling go through the front door; the video goes from the browser
to dgx-1 over UDP (`47998`), so it works on the LAN, not over Tailscale. Kit binds its signaling port on every
interface, so an nftables table (`isaacsim_signal_guard`) keeps it to loopback, which only the gate uses.

**MuJoCo** has no web UI (its viewer is a desktop window); watch MuJoCo and Isaac Lab policies as the MLflow videos
below.

## Job queue

Training jobs can go through Temporal instead of a shell (P6.6; runbooks/sim-queue.md): on dgx-2,
`simq submit <mujoco|isaaclab> [--min-reward R] [--register NAME] -- <args>` starts workflow `SimJob` in namespace
`sim`. The worker (systemd `simq-worker`, `robots/sim/queue`) runs one job at a time: it waits until MemAvailable
covers dgx-2's 18 GiB reserve plus the job's footprint, runs it through `measure.sh` (samples, watchdog, MLflow),
checks the run's reward metric against the gate, and registers the policy/checkpoint as a new MLflow model version.
`simq list`, `show`, `cancel` (stops the container). A 3 M-step Go1 run went through end to end in 108 s.

## Sim to real (shadow mode)

A registered Playground 1.x policy goes to the Jetson (P6.8; runbooks/sim2real.md): `simq submit ... --export` (or the
`policy-export` service) writes an ONNX file with 512 reference inputs/outputs to the MLflow run; `playbooks/policy-runner.yml`
fetches it (sha256 checked), builds an FP32 TensorRT engine on the Jetson, requires the outputs to match PyTorch
(SO-101 pick-cube: max error 2.4e-6, 0.15 ms per call) and runs a ROS 2 node that publishes what the policy would do on
`/policy/<name>/action`, never on a topic that moves anything. Velocity policies also get what the safety governor's
logic would let through.

## Policy videos

Each run logs a video to MLflow (P6.5), rendered headless on the GB10 GPU with EGL (the services set the driver's
`graphics` capability). MuJoCo: the trained policy, rolled out for `--video-steps` (default 500) and rendered with
MuJoCo's `Renderer`, as `video/policy.mp4`. Isaac Lab: `--video --video_length N --video_interval M` clips from the
Newton GL visualizer (the wrapper adds `--viz newton`; there's no Kit visualizer in the kit-less image), as
`video/clip_*.mp4`. Details in runbooks/simulation.md, "Policy videos".
## Run

```bash
# from dgx-1: copy the two folders (compose builds from ../../../robots/sim/mujoco)
cd ~/homelab && git pull
rsync -aR --delete ./hosts/stacks/sim ./robots/sim nikghodki-dgx-2@192.168.86.36:sim-repo/
ssh nikghodki-dgx-2@192.168.86.36
cd ~/sim-repo && df -h /                                       # keep at least 15% free
docker compose -f hosts/stacks/sim/compose.yaml --profile jobs build isaaclab   # pulls NVIDIA's image (5.3 GB), adds ~0.1 GB
docker compose -f hosts/stacks/sim/compose.yaml --profile jobs build mujoco     # ~6 min, 12.4 GB on disk
robots/sim/measure.sh isaaclab train --rl_library rsl_rl --task Isaac-Cartpole-Direct --max_iterations 1000 physics=newton_mjwarp
robots/sim/measure.sh mujoco                                   # Go1JoystickFlatTerrain, MJX warp, ~26M steps
```

`robots/sim/measure.sh` runs one job and samples every 2 s: GPU utilisation, the job's GPU memory, cgroup memory and
host MemAvailable. Its watchdog **stops the job if MemAvailable drops under `SIM_MIN_AVAIL_GIB` (default 8)**. Logs and
samples go to `/tmp/sim-<service>-<epoch>.{log,samples.csv}`.

## Measured (2026-11-15, dgx-2, a DGXMM engine loaded and idle)

| Run | Envs | Steps | Time | Throughput | GPU util mean/max | Job GPU mem | cgroup peak | MemAvailable min |
|---|---|---|---|---|---|---|---|---|
| Isaac Lab Cartpole-Direct, RSL-RL PPO, 1000 it | 4096 | 65.5 M | 137 s | 487 k steps/s | 17% / 39% | 371 MiB | 3.1 GiB | 25.1 GiB |
| Isaac Lab Velocity-Flat-AnymalD, 200 it | 4096 | 19.7 M | 221 s | 98 k steps/s | 63% / 92% | 1.2 GiB | 3.2 GiB | 24.2 GiB |
| Playground Go1JoystickFlatTerrain, MJX warp | 8192 | 26.2 M | 164 s (20 s JIT) | 183 k overall, 224 k steady | 68% / 96% | 2.5 GiB | 2.5 GiB | 23.1 GiB |
| Playground Go1, MJX jax | 8192 | 13.1 M | 205 s (53 s JIT) | 180 k steady | 35% / 96% | 2.4 GiB | 3.1 GiB | 22.5 GiB |

Learning is real: Cartpole reaches success 1.0; Go1's eval reward goes 0 → 19.6 in 20 M steps.

## Memory

GB10 memory is unified: CUDA allocations are **not** charged to the container's cgroup. So each job is capped twice:
`mem_limit: 16g` on the CPU side, and per framework on the GPU side (JAX 15% ≈ 18 GiB; Isaac Lab via `--num_envs`).
Run one job at a time, only when `free -g` shows room above dgx-2's 15–23 GiB service reserve. Bigger runs need a DGXMM
budget entry first (P6.6).

## MLflow logging

When `/etc/homelab/mlflow-client.env` exists on dgx-2 (written by `playbooks/ml.yml`), both services load it
(`env_file`, `required: false`):

- **MuJoCo** (`train_ppo.py`, experiment `sim-mujoco`): hyperparameters, `eval/*` metrics, steps/s, `final/*`,
  `summary.json`, the policy params (`policy/policy_params.pkl`).
- **Isaac Lab RSL-RL** (`train_mlflow.py`, experiment `sim-isaaclab`, run name `<task>-<iterations>it`): the runner and
  env config as params and JSON artifacts; every iteration's `Train/mean_reward`, episode length, `Perf/total_fps`,
  losses and task metrics; `final/*`, `summary.json` and the final checkpoint. TensorBoard files stay in the volume.
  skrl, rl_games and sb3 runs aren't hooked.
- **`measure.sh`** adds its numbers to the **same run** after the job exits, when the job printed
  `mlflow: run <id> in experiment <id>`: `measure/gpu_util_mean_pct`, `measure/gpu_util_max_pct`,
  `measure/job_gpu_mem_peak_mib`, `measure/container_mem_peak_mib`, `measure/host_mem_available_min_gib`, `measure/wall_s`,
  tags `measure.*` (host, job, exit code, whether the watchdog stopped it) and `measure/samples.csv`.

`-e MLFLOW_TRACKING_URI=` turns logging off for one run. A failed MLflow call disables logging; training continues. A
run stopped by `docker stop` or the watchdog ends `KILLED`. See [MLflow](../services/mlflow.md).

Test runs with measure.sh logging (2026-11-15, about 114 GiB available before each job): Isaac Lab Cartpole 300 it,
19.7 M steps in 60 s, 508 k steps/s median, success rate 1.0, cgroup peak 3.7 GiB; MuJoCo Go1 10 M, 13.1 M steps in
112 s, 202 k steady steps/s, cgroup peak 3.5 GiB, job GPU 2.5 GiB.

## Notes

- Isaac Lab 3.0 has no `--headless` flag (kit-less is headless unless `--viz`), and ships no wheeled-robot task; Anymal-D
  stands in until our own robot task (P6.1, P6.7).
- XLA prints `xtile_compiler.cc` autotune errors on GB10; training continues.
- DGX Spark is the only aarch64 system Isaac Sim supports (no cuRobo/cuMotion).
- Disk: 16.3 GB + 12.4 GB of images plus the BuildKit cache (`docker builder prune` frees it).
- Playground 1.x (Nov 2026) is a rewrite with other tasks (no quadruped locomotion), so 0.2.0 stays for Go1/Spot next
  to the 1.1.0 image. In the 0.2.0 image warp-lang stays at 1.12.0
  (1.19 dropped an API MJX 3.6 imports).
- Isaac Lab fetches task assets from NVIDIA's Omniverse content at run time (relevant for P6.12, no-egress jobs).
