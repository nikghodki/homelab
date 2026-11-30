# Simulation (plan P6.2–P6.4)

Isaac Lab 3.0 and MuJoCo Playground run as on-demand training containers on **dgx-2**; Isaac Sim 6.2 (RTX sensors and
the livestreamed UI) on **dgx-1**, see [Isaac Sim](#isaac-sim-rtx-camera-and-lidar-on-dgx-1). The jobs
are services of `hosts/stacks/sim/compose.yaml` in the `jobs` profile: they never start on their own
(`restart: "no"`), are capped at 16 GiB of cgroup memory, drop all capabilities and are removed when they exit.

| Service | Image | What |
|---|---|---|
| `isaaclab` | `homelab/isaaclab:3.0.0-kitless-mlflow3.18.0-moviepy1.0.3`, built locally from `robots/sim/isaaclab`: NVIDIA's `nvcr.io/nvidia/isaac-lab:3.0.0-kitless@sha256:d47169952b55effb46dba8f79761d381532b521561ecba38a3019adc7648884b` (NGC, multi-arch) plus only the MLflow client and moviepy (videos) | Isaac Lab 3.0.0, Newton physics, headless, no Isaac Sim ([README](../robots/sim/isaaclab/README.md)) |
| `mujoco` | `homelab/mujoco-playground:0.2.0-jax0.9.2-mlflow3.18.0-ffmpeg0.6.0`, built locally from `robots/sim/mujoco` ([README](../robots/sim/mujoco/README.md)) | MuJoCo 3.6 + MJX + Playground 0.2.0, JAX 0.9.2 on CUDA 13, Brax PPO |
| `playground1` | `homelab/mujoco-playground:1.1.0-torch2.11.0-mlflow3.18.0`, built locally from `robots/sim/playground1` ([README](../robots/sim/playground1/README.md)) | MuJoCo 4.0 + MuJoCo Warp 4.0 + Playground 1.1.0, PyTorch 2.11 cu130, RSL-RL 5.4.2: arm manipulation, Cartpole, G1 motion tracking |

Images live only in dgx-2's local Docker; nothing is pushed. Local image ID of the build measured below:
`homelab/mujoco-playground:0.2.0-jax0.9.2` = `sha256:e094ad5add01c7365722508a2467b0afa50cedcdabd71b114e48850bc61a038e`.
The current tag adds the MLflow client (`mlflow-skinny` 3.18.0, its own layer on top; only additions in `pip freeze`):
`homelab/mujoco-playground:0.2.0-jax0.9.2-mlflow3.18.0` = `sha256:65713a88e6ca8f9dfc961107c3f921665af1e8f74dd7a35e4f9f821a22c99719`;
with `imageio-ffmpeg` 0.6.0 for policy videos (its own layer, 2026-11-29):
`homelab/mujoco-playground:0.2.0-jax0.9.2-mlflow3.18.0-ffmpeg0.6.0` = `sha256:a56ffd0140165a84930845f3ae2e0d0d46a10d708deee1788cb54896fcd1c772`
(base `python:3.12.16-slim-trixie@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b`; the full
`pip freeze` is in the image at `/opt/pip-freeze.txt`). Pip resolves unpinned transitive dependencies at build time,
so a rebuild can produce a different ID; compare `/opt/pip-freeze.txt` if results change.

`homelab/isaaclab:3.0.0-kitless-mlflow3.18.0` = `sha256:1615575841a0d3eec7fc9f3c15df5093c65351efed1abf66f75143e485eecef2`
(2026-11-15): one layer on NVIDIA's image adding `mlflow-skinny` 3.18.0 and its 21 dependencies (pydantic 2.14.3,
fastapi 0.163.1, opentelemetry 1.45.2, databricks-sdk 0.156.0, ...). Every package already in NVIDIA's venv is held
at its version by a constraints file made from its `pip freeze`, and the build fails if any of them changed (NVIDIA's
image already fails `pip check`, so that can't be the guard); the result is in `/opt/isaaclab-venv/pip-freeze.txt`.
With moviepy 1.0.3 (and imageio-ffmpeg 0.8.2) added the same way, for `--video` (2026-11-29):
`homelab/isaaclab:3.0.0-kitless-mlflow3.18.0-moviepy1.0.3` = `sha256:c980cdb92f0fd50c179eda2b73ed3c89663685d4e81a06376ec310cfc034e4b9`.
The training wrapper `robots/sim/isaaclab/train_mlflow.py` is mounted read-only, not copied, so it changes without a
rebuild.

## Run

From dgx-1, copy the two folders to dgx-2 (the compose file builds from `../../../robots/sim/mujoco`):

```bash
cd ~/homelab && git pull
rsync -aR --delete ./hosts/stacks/sim ./robots/sim nikghodki-dgx-2@192.168.86.36:sim-repo/
ssh nikghodki-dgx-2@192.168.86.36
cd ~/sim-repo
df -h /                                    # keep at least 15% free
docker compose -f hosts/stacks/sim/compose.yaml --profile jobs build isaaclab   # pulls NVIDIA's image (5.3 GB download, 16.3 GB on disk), adds ~0.1 GB
docker compose -f hosts/stacks/sim/compose.yaml --profile jobs build mujoco     # ~6 min, 12.4 GB on disk
```

Smoke tests (each a few minutes; `measure.sh` prints GPU utilisation, GPU memory, cgroup peak and the lowest host
MemAvailable, and stops the job if MemAvailable drops below `SIM_MIN_AVAIL_GIB`, default 8):

```bash
robots/sim/measure.sh isaaclab train --rl_library rsl_rl --task Isaac-Cartpole-Direct --max_iterations 1000 physics=newton_mjwarp
robots/sim/measure.sh isaaclab train --rl_library rsl_rl --task Isaac-Velocity-Flat-AnymalD --max_iterations 200 physics=newton_mjwarp
robots/sim/measure.sh mujoco                                   # Go1JoystickFlatTerrain, MJX warp backend, ~26M steps
robots/sim/measure.sh mujoco --impl jax --timesteps 10000000   # same task, pure-JAX MJX
```

Both jobs log to MLflow when `/etc/homelab/mlflow-client.env` exists on dgx-2, which `playbooks/ml.yml` writes: MuJoCo
to experiment `sim-mujoco` (params, eval reward, steps/s, the policy), Isaac Lab RSL-RL to `sim-isaaclab` (params,
every iteration's reward, episode length, losses and steps/s, the final checkpoint). `measure.sh` then adds its GPU and
memory numbers to the same run (`measure/*`). Details in [mlflow.md](mlflow.md). `-e MLFLOW_TRACKING_URI=` on
`docker compose ... run` turns it off for one run (Isaac Lab then writes TensorBoard files only, as before).

Logs and 2-second samples go to `/tmp/sim-<service>-<epoch>.{log,samples.csv}`. Isaac Lab checkpoints are in the
`sim_isaaclab-logs` volume. Without `measure.sh`:
`docker compose -f hosts/stacks/sim/compose.yaml --profile jobs run --rm isaaclab [isaaclab args]`.

## Results (2026-11-15, dgx-2, DGXMM's Qwen3.8 engine loaded and idle)

GPU utilisation is the whole GB10 (`nvidia-smi`, 2 s samples, startup included in the mean). GPU memory is the
job's own processes in `nvidia-smi --query-compute-apps`; on the GB10 it comes out of the same unified memory but is
not charged to the container's cgroup.

| Run | Envs | Steps | Train time | Throughput | GPU util mean / max | Job GPU mem | cgroup peak | Host MemAvailable min |
|---|---|---|---|---|---|---|---|---|
| Isaac Lab `Isaac-Cartpole-Direct`, RSL-RL PPO, 1000 iterations | 4096 | 65.5 M | 137 s | 487 k steps/s (median) | 17% / 39% | 371 MiB | 3.1 GiB | 25.1 GiB (from 27.5) |
| Isaac Lab `Isaac-Velocity-Flat-AnymalD`, RSL-RL PPO, 200 iterations | 4096 | 19.7 M | 221 s | 98 k steps/s (median) | 63% / 92% | 1.2 GiB | 3.2 GiB | 24.2 GiB |
| Playground `Go1JoystickFlatTerrain`, Brax PPO, MJX `warp` | 8192 | 26.2 M | 164 s (20 s JIT) | 183 k steps/s overall, 224 k steady | 68% / 96% | 2.5 GiB | 2.5 GiB | 23.1 GiB |
| Playground `Go1JoystickFlatTerrain`, Brax PPO, MJX `jax` | 8192 | 13.1 M | 205 s (53 s JIT) | 180 k steps/s steady | 35% / 96% | 2.4 GiB | 3.1 GiB | 22.5 GiB |

Learning is real, not just stepping: Cartpole ends at success rate 1.0 and the full 300-step episode length; Go1's eval
reward goes 0 → 19.6 in 20 M steps. Cartpole is too small to load the GPU (kernel-launch bound).

Notes:
- Isaac Lab 3.0 has no `--headless` flag (kit-less runs are headless unless `--viz` is given). Isaac Lab 3.0 ships
  no wheeled-robot task (no Jetbot/Leatherback in `isaaclab list_envs`); Anymal-D flat locomotion stands in as the
  ground-robot example until our own robot task (P6.1, P6.7) exists.
- XLA prints `xtile_compiler.cc` errors while autotuning GEMM fusions on the GB10; they are failed autotune
  candidates, training continues.
- Isaac Sim (P6.3) runs on dgx-1: see [Isaac Sim](#isaac-sim-rtx-camera-and-lidar-on-dgx-1). NVIDIA's requirements
  page lists DGX Spark as the only supported aarch64 system (cuRobo/cuMotion not supported).

## MuJoCo Playground 1.x

Playground 1.x is a rewrite on MuJoCo Warp + PyTorch + RSL-RL with **other tasks** than 0.2.0, so both images are
kept: 0.2.0 (`mujoco`) for the MJX/JAX locomotion suite (Go1, Spot, G1 joystick), 1.1.0 (`playground1`) for

| Task (`--env`) | What |
|---|---|
| `SO101PickCube`, `SO101PickCubeVision` | pick a cube with the SO-101 arm (state / pixels); 1.x ships the SO-101 real-robot driver and deploy code |
| `TrossenPickCube`, `TrossenPickCubeVision` | the same with the Trossen WidowX AI arm |
| `CartpoleBalance`, `CartpoleSwingUp`, `CartpoleBalanceVision` | DM Control Cartpole |
| `G1WholeBodyTracking` | Unitree G1 humanoid motion tracking |

```bash
docker compose -f hosts/stacks/sim/compose.yaml --profile jobs run --rm playground1 \
  --env SO101PickCube --overrides '{"max_iterations": 300}'
simq submit playground1 --min-reward 1 --register so101-pick-cube -- --env SO101PickCube --overrides '{"max_iterations": 300}'
```

Arguments are those of `python -m mujoco_playground.rl.rsl_rl.train` (`--env`, `--overrides` for the runner config,
`--env_overrides`, `--seed`). `robots/sim/playground1/train_mlflow.py` runs it in-process and tees RSL-RL's TensorBoard
scalars into MLflow (experiment `sim-playground1`): per-iteration metrics, `final/mean_reward`, `final/steps_per_s_median`
and the last checkpoint as `checkpoint/model_<it>.pt`. The image carries the MuJoCo Menagerie folders the tasks load
(at the commit Playground 1.1.0 pins), so jobs need no egress; checked with `--network none`. Warp's compiled kernels
are kept in volume `sim_playground1-warp`.

Image `homelab/mujoco-playground:1.1.0-torch2.11.0-mlflow3.18.0` = `sha256:162c52f63e174775af29a408276a1e4f37a0a7764f7abae268aab5384a022099`
(PyTorch 2.11.0 from PyTorch's cu130 index; `pip check` allows only the known "nvidia-cusparselt-cu13 is not supported
on this platform" line, a CUDA wheel without a linux-aarch64 build).

Checked 2026-11-29 on dgx-2, through the job queue: `SO101PickCube`, 300 iterations (196 608 environment steps each): 661 s,
median 89.5 k steps/s, GPU 82% mean, container peak 3.0 GiB + 4.7 GiB GPU, final mean reward 189 (from −0.2 at the
start); `so101-pick-cube` version 1 registered from `checkpoint/model_299.pt`.

## Isaac Sim (RTX camera and LiDAR, on dgx-1)

Isaac Sim 6.2.0 (`nvcr.io/nvidia/isaac-sim:6.2.0`, pinned by digest `sha256:a025b65a…`, 9.3 GB download, 17–27 GB on
disk) is the full simulator with the RTX renderer: RTX cameras (RGB, depth, segmentation) and RTX LiDAR/radar, plus
the Kit UI. Isaac Lab's kit-less image (above) cannot render those sensors. It runs on **dgx-1**: dgx-2 has
~27 GiB available with DGXMM's engine loaded, dgx-1 ~100 GiB. Starting Isaac Sim accepts the
[NVIDIA Isaac Sim license](https://www.nvidia.com/en-us/agreements/enterprise-software/isaac-sim-additional-software-and-materials-license/)
(`ACCEPT_EULA=Y` in compose). `PRIVACY_CONSENT` is unset, so NVIDIA's usage data collection stays off.

It is its own stack, `hosts/stacks/isaacsim`, deployed to `/opt/homelab/isaacsim` on dgx-1 by
`playbooks/isaacsim.yml` (from `hosts/`: `ansible-playbook playbooks/isaacsim.yml --check --diff`, then without
`--check`). The playbook starts only the gate; Isaac Sim is the compose profile `isaacsim`, started on demand:

```bash
C="sudo docker compose -f /opt/homelab/isaacsim/compose.yaml --profile isaacsim"
$C run --rm smoke        # headless RTX camera + LiDAR check, exit 0 = ok (~25 s; first run ~3 min)
$C up -d viewer          # Isaac Sim with the WebRTC livestream, and the browser viewer (builds it the first time)
$C stop viewer isaacsim  # stop Isaac Sim (frees ~4 GiB + ~2 GB GPU); the gate stays up
```

- `init` (run automatically) gives the cache volumes to the image's user 1234: none of those paths exist in the
  image, so new volumes would be root's. The volumes keep compiled RTX shaders; the first start spends ~150 s on them.
- `smoke` (`robots/sim/isaacsim/sensor_smoke.py`, copied into the stack by the playbook) builds a scene without
  downloading assets (dome light, ground, three cubes), renders one 640×480 RGB + depth frame with an RTX camera and
  one scan with the `Example_Rotary` RTX LiDAR, and writes `camera_rgb.png`, `camera_depth.npy`, `lidar_points.npy` and
  `summary.json` to the `isaacsim_out` volume. It fails (exit 1) on a blank image, no depth, no LiDAR points or a
  Python error (Kit itself exits 0 after an uncaught exception, so the script exits explicitly).

### Watching Isaac Sim live (the UI): https://isaac.nghodki.ai

`isaacsim` runs the full Isaac Sim app (`runheadless.sh`, the "Isaac Sim Full Streaming" experience: stage, viewport,
property panels, play/stop) and streams it over WebRTC. `viewer` is NVIDIA's browser client (`hosts/stacks/isaacsim/viewer`,
from the image's `isaac-sim-web-viewer` skill), so no desktop app is needed.

1. On dgx-1: `$C up -d viewer`. `isaacsim` turns healthy when its signaling port listens (~35 s with a warm cache).
2. On a device on the home LAN, open **https://isaac.nghodki.ai** in Chrome, Edge or another Chromium browser and
   sign in (Pocket ID, `admins`). One tab at a time. With Isaac Sim stopped the page says so (503).
3. Stop it when done (`$C stop viewer isaacsim`): Isaac Sim keeps the GPU busy while it runs.

How the pieces connect:

| Hop | Path |
|---|---|
| page and signaling | browser → front door (`isaac.nghodki.ai`, `signed_in`, adds `X-Edge-Origin`) → the stack's **gate** (Caddy, `192.168.86.44:8211`, 403 without the token) → `/sign_in*` (a WebSocket) to Kit on `127.0.0.1:49100`, the rest to the viewer on `127.0.0.1:8210` |
| video, audio, input | browser ↔ dgx-1 `192.168.86.44:47998/udp` directly (WebRTC; Caddy can't carry it) |

The viewer is built with signaling at `wss://isaac.nghodki.ai:443` and media at `192.168.86.44` (build args in the
compose file; two small homelab changes to NVIDIA's patch script, marked in it). Kit binds signaling on every
interface and has no setting for the address, so the `isaacsim_signal_guard` nftables table (role of the same name, in
the playbook) drops 49100/tcp for everything but loopback. The media port stays open: a browser gets there only after
signaling. Because the media goes to the LAN address, the stream works from the LAN, not over Tailscale.

MuJoCo has no web UI of its own: its interactive viewer (`python -m mujoco.viewer`) is a desktop GLFW window. The
homelab way to see MuJoCo (and Isaac Lab) policies is the [policy videos](#policy-videos) in MLflow.

Checked 2026-11-29 on dgx-1:

- Smoke: RGB 640×480 (mean 133, std 39), depth 12.4–58.7 m, LiDAR 286 125 points; 180 s on a cold cache, 26 s warm;
  exit 1 when it times out.
- Livestream: healthy in 36 s, 3.5 GiB memory + 2.2 GB GPU idle, MemAvailable stayed at ~102 GiB. A headless
  Playwright Chromium on dgx-1 started a session (ICE connected, ~100 KB/s of video arriving) but decoded no frames:
  Playwright's Chromium has no H.264 decoder. Desktop Chrome is the real check.

## Memory budget

dgx-2 has 121 GiB of unified memory. With DGXMM's engine loaded it had ~27 GiB MemAvailable before any job. Plan
P2.7 keeps 15–23 GiB for dgx-2's services (observe, console, gpu, Temporal); these smoke tests used at most ~5 GiB
(cgroup + GPU) and never took MemAvailable below 22.5 GiB.

- Every job: `mem_limit: 16g` (CPU side). CUDA memory is outside the cgroup, so cap it per framework: JAX
  `XLA_PYTHON_CLIENT_MEM_FRACTION=0.15` (~18 GiB; never leave JAX's default 75% preallocation on a shared Spark),
  Isaac Lab via `--num_envs`.
- Run one job at a time, and only when `free -g` shows room above the reserve. `measure.sh`'s watchdog
  (`SIM_MIN_AVAIL_GIB`) is the backstop; raise it if DGXMM changes what it keeps loaded.
- Bigger runs (more envs) need a DGXMM budget entry first (P6.6). Isaac Sim runs on dgx-1 (see above).

## Policy videos

Every run can leave a video in its MLflow run (P6.5), rendered headless on the GB10 GPU through EGL. The compose
services set `NVIDIA_DRIVER_CAPABILITIES=compute,utility,graphics`, which mounts the driver's EGL/GL libraries; without
`graphics` the renderers fail.

| | How | In MLflow |
|---|---|---|
| MuJoCo (`train_ppo.py`) | After training, the deterministic policy is rolled out for `--video-steps` control steps (default 500; `0` = none) and rendered with MuJoCo's `Renderer` (`MUJOCO_GL=egl`, camera `track` when the environment has one), 640×480 at the control rate; encoded with imageio-ffmpeg's static ffmpeg | `video/policy.mp4` |
| Isaac Lab (`train_mlflow.py`) | Isaac Lab's own `--video --video_length N --video_interval M` (environment steps), from the **Newton GL visualizer** (the kit-less image has no Kit visualizer, so the wrapper adds `--viz newton` when `--video` is given without `--viz`; `PYGLET_HEADLESS=true`), 1920×1080 at 60 fps; clips are written to the run's `videos/train/` | `video/clip_*.mp4` |

The compose `isaaclab` default command records a 200-step clip every 2000 environment steps. Isaac Lab clips are
captured during training, so the first ones show the untrained policy; the MuJoCo video is the final policy.

Checked 2026-11-29 on dgx-2: Playground Go1 (3.3 M steps) wrote a 320-frame `video/policy.mp4` (0.9 MB); Isaac Lab
Cartpole (300 iterations) wrote three clips (0.7–1.6 MB); both downloaded from MLflow and render the scene.

## Disk

dgx-2: 16.4 GB (Isaac Lab kit-less + MLflow client + moviepy) + 12.7 GB (MuJoCo image, with imageio-ffmpeg) + the BuildKit cache from building the MuJoCo image
(`docker builder du`; `docker builder prune` frees it, the next build then downloads ~4 GB of wheels again).
After these tests the root disk was 15% used. dgx-1: Isaac Sim 17.1 GB + the viewer 0.5 GB + the cache volumes
(~0.6 GB).

## Next

- P6.5: MLflow is up ([mlflow.md](mlflow.md)); MuJoCo and Isaac Lab RSL-RL runs and `measure.sh`'s footprint log to it.
  Policy videos are done (see [Policy videos](#policy-videos)). Still to do: skrl/rl_games runs (the wrapper only
  hooks RSL-RL).
- P6.8: sim to real, shadow mode ([sim2real.md](sim2real.md)): export to ONNX, TensorRT on the Jetson, output
  equivalence, a ROS 2 runner that publishes only under `/policy/<name>/`. Next: a robot.
- P6.6: the job queue is up ([sim-queue.md](sim-queue.md)): `simq submit` → wait for memory → train → evaluate →
  register, one job at a time on dgx-2. Still to do: the `jobs.submit` MCP tool with approval, a DGXMM budget entry,
  a PR with the result.
- P6.3: put a robot in the Isaac Sim scene: our robot's
  USD once P6.1 has it. P6.12: Trivy-scan the images and block egress
  from job containers (Playground needs none at run time; Isaac Lab fetches task assets from NVIDIA's Omniverse content S3/CloudFront at run time).
