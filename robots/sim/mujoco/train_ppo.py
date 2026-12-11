"""Short Brax PPO run on a MuJoCo Playground environment (MJX on the GPU), for smoke tests.

Uses Playground's own PPO hyperparameters for the environment and only shortens the run.
Prints environment steps/s at every evaluation and at the end.

If MLFLOW_TRACKING_URI is set (and mlflow is installed), the run is also logged to MLflow: parameters, the eval
metrics and steps/s at every evaluation, the summary, the final policy parameters as an artifact and, unless
--video-steps is 0, a video of the trained policy (video/policy.mp4, rendered offscreen with EGL). Experiment:
MLFLOW_EXPERIMENT_NAME, default "sim-mujoco". A logging failure never stops training. runbooks/mlflow.md.
"""

import argparse
import functools
import json
import math
import os
import tempfile
import time

import jax
from brax.training.agents.ppo import networks as ppo_networks
from brax.training.agents.ppo import train as ppo
from mujoco_playground import registry, wrapper
from mujoco_playground.config import dm_control_suite_params, locomotion_params


class Tracker:
    """Optional MLflow logging. Without MLFLOW_TRACKING_URI, or after the first error, every call is a no-op."""

    def __init__(self):
        self.mlflow = None
        if not os.environ.get("MLFLOW_TRACKING_URI"):
            return
        try:
            import mlflow
        except ImportError:
            print("MLFLOW_TRACKING_URI is set but mlflow isn't installed; not logging", flush=True)
            return
        self.mlflow = mlflow

    def _call(self, what, fn, *a, **kw):
        if self.mlflow is None:
            return None
        try:
            return fn(*a, **kw)
        except Exception as e:  # noqa: BLE001 -- tracking must never break training
            print(f"mlflow: {what} failed ({type(e).__name__}: {e}); not logging any more", flush=True)
            self.mlflow = None
            return None

    def start(self, run_name, params):
        def go():
            self.mlflow.set_experiment(os.environ.get("MLFLOW_EXPERIMENT_NAME", "sim-mujoco"))
            run = self.mlflow.start_run(run_name=run_name)
            self.mlflow.log_params({k: str(v)[:500] for k, v in params.items()})
            print(f"mlflow: run {run.info.run_id} in experiment {run.info.experiment_id}", flush=True)
        self._call("start_run", go)

    def metrics(self, values, step):
        clean = {k: float(v) for k, v in values.items() if _scalar(v)}
        self._call("log_metrics", lambda: self.mlflow.log_metrics(clean, step=step))

    def policy(self, params):
        def go():
            from brax.io import model
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "policy_params.pkl")
                model.save_params(path, params)
                self.mlflow.log_artifact(path, artifact_path="policy")
        self._call("log_artifact", go)

    def video(self, path):
        self._call("log_artifact", lambda: self.mlflow.log_artifact(path, artifact_path="video"))

    def summary(self, summary):
        self._call("log_dict", lambda: self.mlflow.log_dict(summary, "summary.json"))

    def end(self, status="FINISHED"):
        self._call("end_run", lambda: self.mlflow.end_run(status=status))


def record_video(env, make_inference_fn, params, steps, seed, path, width=640, height=480):
    """Roll the trained (deterministic) policy out for up to `steps` control steps and write an MP4.

    MuJoCo renders offscreen through EGL on the GPU (MUJOCO_GL=egl, NVIDIA_DRIVER_CAPABILITIES with `graphics`).
    The encoder is imageio-ffmpeg's static ffmpeg. Returns the number of frames written.
    """
    import imageio_ffmpeg
    import mediapy

    mediapy.set_ffmpeg(imageio_ffmpeg.get_ffmpeg_exe())
    policy = jax.jit(make_inference_fn(params, deterministic=True))
    reset, step = jax.jit(env.reset), jax.jit(env.step)
    rng = jax.random.PRNGKey(seed)
    state = reset(rng)
    rollout = [state]
    for _ in range(steps):
        rng, key = jax.random.split(rng)
        action, _ = policy(state.obs, key)
        state = step(state, action)
        rollout.append(state)
        if bool(state.done):
            break
    try:
        frames = env.render(rollout, height=height, width=width, camera="track")
    except Exception:  # noqa: BLE001 -- not every environment has a "track" camera
        frames = env.render(rollout, height=height, width=width)
    mediapy.write_video(path, frames, fps=round(1.0 / env.dt))
    return len(frames)


def _scalar(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return False
    return math.isfinite(f)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", default="Go1JoystickFlatTerrain")
    ap.add_argument("--timesteps", type=int, default=20_000_000)
    ap.add_argument("--num-envs", type=int, default=0, help="0 = Playground default")
    ap.add_argument("--num-evals", type=int, default=5)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--impl", choices=["jax", "warp"], default=None,
                    help="MJX backend; default is the environment's own (Go1: warp)")
    ap.add_argument("--video-steps", type=int, default=500,
                    help="control steps of the trained policy to record as video/policy.mp4; 0 = no video")
    args = ap.parse_args()

    print("jax", jax.__version__, "devices", jax.devices(), flush=True)
    if args.env in registry.locomotion.ALL_ENVS:
        params = locomotion_params.brax_ppo_config(args.env)
    else:
        params = dm_control_suite_params.brax_ppo_config(args.env)
    params.num_timesteps = args.timesteps
    params.num_evals = args.num_evals
    if args.num_envs:
        params.num_envs = args.num_envs

    env_cfg = registry.get_default_config(args.env)
    if args.impl:
        env_cfg.impl = args.impl
    env = registry.load(args.env, config=env_cfg)
    eval_env = registry.load(args.env, config=env_cfg)

    train_params = dict(params)
    network_factory = ppo_networks.make_ppo_networks
    if "network_factory" in train_params:
        network_factory = functools.partial(
            ppo_networks.make_ppo_networks, **train_params.pop("network_factory")
        )

    tracker = Tracker()
    tracker.start(
        f"{args.env}-{env_cfg.get('impl', 'jax')}-{args.timesteps // 1_000_000}M",
        {"env": args.env, "impl": env_cfg.get("impl", "jax"), "seed": args.seed,
         "jax": jax.__version__, "device": str(jax.devices()[0]),
         **{k: v for k, v in train_params.items()}, "network_factory": params.get("network_factory", {})},
    )

    t0 = time.monotonic()
    marks = []

    def progress(step, metrics):
        now = time.monotonic() - t0
        reward = float(metrics.get("eval/episode_reward", float("nan")))
        print(f"step {step:>11,d}  t {now:7.1f}s  eval reward {reward:8.3f}", flush=True)
        # steps/s over the interval since the previous evaluation (the first one includes JIT)
        extra = {"wall_s": now}
        if marks:
            (ps, pt) = marks[-1]
            if now > pt:
                extra["steps_per_s"] = (step - ps) / (now - pt)
        marks.append((step, now))
        tracker.metrics({**{k: v for k, v in metrics.items() if k.startswith("eval/")}, **extra}, step)

    try:
        make_inference_fn, policy_params, _ = ppo.train(
            environment=env,
            eval_env=eval_env,
            wrap_env_fn=wrapper.wrap_for_brax_training,
            network_factory=network_factory,
            progress_fn=progress,
            seed=args.seed,
            **train_params,
        )
    except BaseException:
        tracker.end("FAILED")
        raise
    total = time.monotonic() - t0
    # The first progress call comes after JIT compilation; steps/s is measured from there.
    (s0, t_first), (s1, t_last) = marks[0], marks[-1]
    sps = (s1 - s0) / (t_last - t_first) if t_last > t_first else float("nan")
    # The first interval also compiles the training step; the last one is the steady rate.
    (sa, ta), (sb, tb) = marks[-2] if len(marks) > 1 else marks[-1], marks[-1]
    steady = (sb - sa) / (tb - ta) if tb > ta else float("nan")
    summary = {
        "env": args.env,
        "impl": env_cfg.get("impl", "jax"),
        "num_envs": params.num_envs,
        "timesteps": s1,
        "wall_s": round(total, 1),
        "jit_s": round(t_first, 1),
        "steps_per_s": round(sps) if math.isfinite(sps) else None,
        "steady_steps_per_s": round(steady) if math.isfinite(steady) else None,
    }
    print(json.dumps(summary), flush=True)
    tracker.metrics({f"final/{k}": v for k, v in summary.items() if k not in ("env", "impl") and v is not None}, s1)
    if args.video_steps > 0:
        try:
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "policy.mp4")
                n = record_video(eval_env, make_inference_fn, policy_params, args.video_steps, args.seed, path)
                summary["video_frames"] = n
                print(f"video: {n} frames -> video/policy.mp4", flush=True)
                tracker.video(path)
                keep = os.environ.get("SIM_VIDEO_DIR")
                if keep:
                    import shutil
                    shutil.copy(path, os.path.join(keep, f"{args.env}-{args.seed}.mp4"))
        except Exception as e:  # noqa: BLE001 -- a video failure never fails the run
            print(f"video: failed ({type(e).__name__}: {e})", flush=True)
    tracker.summary(summary)
    tracker.policy(policy_params)
    tracker.end()


if __name__ == "__main__":
    main()
