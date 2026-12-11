# Sim job queue (plan P6.6)

Sim training jobs (the `jobs` profile of `hosts/stacks/sim`: `mujoco`, `isaaclab`, `playground1`) go through a Temporal workflow
instead of a shell: **wait for memory → train → evaluate → register**. One job runs at a time on dgx-2; the rest wait
in Temporal, survive restarts and show up in the Temporal UI (namespace `sim`).

| Piece | Where |
|---|---|
| Workflow, activities, worker, CLI | `robots/sim/queue/simq` (Temporal Python SDK 1.36.1, `requirements.txt` with hashes) |
| Worker | dgx-2, systemd unit `simq-worker`, as `nikghodki-dgx-2` (docker group); venv and a copy of `hosts/stacks/sim` + `robots/sim` in `/srv/simq`; job logs in `/srv/simq/logs` |
| Deployed by | `hosts/playbooks/sim-queue.yml` (role `sim_queue`, inventory group `sim_queue`) |
| Temporal | namespace `sim` (30 days, `playbooks/jobs.yml`), task queue `sim-dgx-2` |
| Certificate | `hosts/files/pki/temporal/sim-worker.crt`, role `ns:sim:writer` only; key `pki_temporal_sim_worker_key` in `secrets/pki.enc.yaml`, on dgx-2 in `/etc/homelab/simq` (0600, the worker's user) |
| CLI | `simq` on dgx-2 (`/usr/local/bin/simq`, runs as the worker's user) |

## Use

On dgx-2:

```bash
# arguments after -- go to the service, as with `docker compose run`
simq submit mujoco --min-reward 0 --register go1-joystick-flat --wait -- --env Go1JoystickFlatTerrain --timesteps 3000000
simq submit isaaclab --needs-gib 8 -- train --rl_library rsl_rl --task Isaac-Cartpole-Direct --max_iterations 300 physics=newton_mjwarp
simq list                      # recent jobs and their status
simq show <id>                 # phase while running; the result when done
simq cancel <id>               # stops the job's container (docker stop)
```

`submit` options: `--export` (after registering, ONNX export for the Jetson; playground1 only, runbooks/sim2real.md), `--needs-gib` (the job's footprint for the start check, default 6), `--min-reward` (the evaluation
gate; none = no gate), `--register NAME` (MLflow registered model, only if the gate passes), `--max-hours` (default 6,
memory wait included), `--wait`.

## What each step does

1. **Wait for memory, then train** (one activity). It waits until MemAvailable ≥ reserve (`SIMQ_RESERVE_GIB`, 18: what
   dgx-2's services keep, plan P2.7) + `--needs-gib`, checking every 30 s, then runs `robots/sim/measure.sh <service>
   <args>`: the job, its 2 s samples and the MemAvailable watchdog (`SIMQ_WATCHDOG_GIB`, 8), and the measurements in the
   job's MLflow run. The worker runs one activity at a time, so the check and the start belong to the same job and
   jobs train one after another. Never retried: a failed job fails the workflow (its log is in the result).
2. **Evaluate**: the run's last value of the service's reward metric (`eval/episode_reward` for MuJoCo Playground,
   `final/mean_reward` for Isaac Lab and Playground 1.x) against `--min-reward`. The verdict goes on the run as tag `simq.eval`.
3. **Register** (with `--register`, gate passed): a new version of the registered model, source
   `runs:/<run>/policy` (MuJoCo 0.2.0) or `runs:/<run>/checkpoint` (Isaac Lab, Playground 1.x), tags `sim.service`,
   `sim.args`.

4. **Export** (with `--export`, after registering): `policy-export` writes `export/<model>-v<version>/` (ONNX,
   reference inputs/outputs, manifest) to the run, for the Jetson (runbooks/sim2real.md).

## Deploy or change

```bash
source ~/.venvs/ansible/bin/activate && export PATH=$HOME/.local/bin:$PATH && cd ~/homelab/hosts
ansible-playbook playbooks/sim-queue.yml --check --diff
ansible-playbook playbooks/sim-queue.yml
```

Re-run it after changing `robots/sim` or `hosts/stacks/sim`: the worker runs jobs from its own copy. A change restarts
the worker, which cancels a running job, so deploy when `simq list` shows nothing running.

## Checked 2026-11-29

- Go1 joystick, 3 M steps, `--min-reward 0 --register go1-joystick-flat`: 108 s end to end; reward 0.815, gate passed,
  version 1 `READY` with source `runs:/c58b4ef0…/policy`; the run has `simq.eval` and the `measure/*` metrics.
- Isaac Lab Cartpole (5000 iterations) cancelled while training: the container stopped within 5 s, workflow `CANCELED`.
- `sim-worker.crt` can reach namespace `sim` only (`ns:sim:writer`).
- Playground 1.x `SO101PickCube`, 300 iterations, `--min-reward 1 --register so101-pick-cube`: 665 s, reward 189,
  version 1 from `checkpoint/model_299.pt`.

## Not done yet (rest of P6.6)

The `jobs.submit` MCP tool in LiteLLM with approval, a DGXMM budget entry for sim jobs, and opening a PR with the
result.
