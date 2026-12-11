# MuJoCo Playground 1.x (plan P6.4)

`Dockerfile` builds `homelab/mujoco-playground:1.1.0-torch2.11.0-mlflow3.18.0` for linux/arm64 (GB10): Python 3.12,
PyTorch 2.11.0 (cu130 index), `playground[rl]` 1.1.0 (MuJoCo 4.0.1, MuJoCo Warp 4.0.1, warp-lang 1.18.0, RSL-RL 5.4.2),
mlflow-skinny 3.18.0, and the MuJoCo Menagerie folders its tasks load (`robotstudio_so101`, `trossen_wxai`,
`unitree_g1`, `i2rt_yam`) at the commit Playground pins. Runs as uid 1000.

| File | What |
|---|---|
| `Dockerfile` | the image; `pip check` must be clean except the one known cusparselt line |
| `train_mlflow.py` | entrypoint: `mujoco_playground.rl.rsl_rl.train` in-process, RSL-RL's scalars and the last checkpoint to MLflow |

Use it through the compose service `playground1` (hosts/stacks/sim) or the job queue (`simq submit playground1`).
Tasks, results and the image ID: runbooks/simulation.md, "MuJoCo Playground 1.x". Playground 0.2.0 (MJX/JAX, the
locomotion suite) is `../mujoco`.
