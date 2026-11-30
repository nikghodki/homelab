"""MuJoCo Playground 1.x RSL-RL training with MLflow logging (plan P6.4, P6.5; runbooks/simulation.md).

Takes the arguments of `python -m mujoco_playground.rl.rsl_rl.train` (--env, --overrides '{"max_iterations": 300}',
...) and runs it in-process. If MLFLOW_TRACKING_URI is set and the mlflow client is importable, the run is logged:

- params: env, seed, overrides, the runner config (flattened) and the package versions;
- metrics at every iteration: the scalars RSL-RL writes to TensorBoard (Train/mean_reward, Loss/*, Perf/total_fps, ...);
- at the end: final/* (iterations, wall time, median steps/s, mean reward) and the last checkpoint as
  `checkpoint/model_<it>.pt`.

TensorBoard files are still written to --logdir. A failed MLflow call prints one line and turns MLflow logging off; it
never stops training. The run ID is printed as `mlflow: run <id> in experiment <id>` (robots/sim/measure.sh and the
sim job queue read it). Experiment: MLFLOW_EXPERIMENT_NAME, default "sim-playground1".
"""
from __future__ import annotations

import json
import math
import os
import signal
import statistics
import sys
import time

EXPERIMENT_DEFAULT = "sim-playground1"


class _S:
    mlflow = None
    run_id = None
    t0 = time.monotonic()
    pending: dict[str, float] = {}
    pending_step: int | None = None
    last: dict[str, float] = {}
    fps: list[float] = []
    last_step = 0
    checkpoint: str | None = None
    status = "FAILED"


def _call(what, fn):
    if _S.mlflow is None:
        return None
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 -- tracking must never break training
        print(f"mlflow: {what} failed ({type(e).__name__}: {e}); not logging any more", flush=True)
        _S.mlflow = None
        return None


def _flush():
    if _S.pending and _S.pending_step is not None:
        vals, step = dict(_S.pending), _S.pending_step
        _call("log_metrics", lambda: _S.mlflow.log_metrics(vals, step=step))
    _S.pending.clear()


def _scalar(tag, value, step):
    if tag.endswith("/time") or step is None:
        return
    try:
        v = float(value)
    except (TypeError, ValueError):
        return
    if not math.isfinite(v):
        return
    if _S.pending_step is not None and step != _S.pending_step:
        _flush()
    _S.pending_step = _S.last_step = int(step)
    _S.pending[tag] = _S.last[tag] = v
    if tag == "Perf/total_fps":
        _S.fps.append(v)


def _flatten(d, prefix=""):
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out.update(_flatten(v, f"{prefix}{k}."))
        else:
            out[f"{prefix}{k}"] = v
    return out


def _versions():
    from importlib.metadata import PackageNotFoundError, version
    out = []
    for p in ("playground", "mujoco", "mujoco-warp", "warp-lang", "torch", "rsl-rl-lib", "mlflow-skinny"):
        try:
            out.append(f"{p}={version(p)}")
        except PackageNotFoundError:
            pass
    return " ".join(out)


def _install(train):
    """Tee the runner's TensorBoard scalars into MLflow and remember the last checkpoint."""
    runner = train.OnPolicyRunnerTB
    prepare, save = runner._prepare_logging_writer, runner.save  # pylint: disable=protected-access

    def prepare_logging_writer(self):
        prepare(self)
        w = self.writer
        if w is None or getattr(w, "_mlflow_tee", False):
            return
        add_scalar = w.add_scalar

        def tee(tag, value, step=None, *a, **kw):
            add_scalar(tag, value, step, *a, **kw)
            _scalar(tag, value, step)
        w.add_scalar, w._mlflow_tee = tee, True
        cfg = {k: str(v)[:500] for k, v in _flatten(self.cfg).items()}
        _call("log_params", lambda: _S.mlflow.log_params(cfg))

    def save_checkpoint(self, path, infos=None):
        save(self, path, infos)
        _S.checkpoint = path

    runner._prepare_logging_writer, runner.save = prepare_logging_writer, save_checkpoint  # pylint: disable=protected-access


def _start(argv):
    def arg(name):
        for i, a in enumerate(argv):
            if a == name and i + 1 < len(argv):
                return argv[i + 1]
            if a.startswith(name + "="):
                return a.split("=", 1)[1]
        return None
    env = arg("--env") or "SO101PickCube"
    m = _S.mlflow
    m.set_experiment(os.environ.get("MLFLOW_EXPERIMENT_NAME", EXPERIMENT_DEFAULT))
    run = m.start_run(run_name=env)
    _S.run_id = run.info.run_id
    m.set_tags({"sim.framework": "playground1", "sim.library": "rsl_rl", "sim.task": env,
                "sim.argv": " ".join(argv)[:5000]})
    m.log_params({"env": env, "seed": arg("--seed") or "0", "overrides": (arg("--overrides") or "")[:500],
                  "versions": _versions()})
    print(f"mlflow: run {run.info.run_id} in experiment {run.info.experiment_id}", flush=True)


def _finish():
    _flush()
    final = {"final/iterations": _S.last_step + 1, "final/wall_s": time.monotonic() - _S.t0}
    if _S.fps:
        final["final/steps_per_s_median"] = statistics.median(_S.fps)
    if "Train/mean_reward" in _S.last:
        final["final/mean_reward"] = _S.last["Train/mean_reward"]
    _call("log_metrics", lambda: _S.mlflow.log_metrics(final, step=_S.last_step))
    _call("log_dict", lambda: _S.mlflow.log_dict(json.loads(json.dumps(final)), "summary.json"))
    if _S.checkpoint and os.path.isfile(_S.checkpoint):
        path = _S.checkpoint
        _call("log_artifact", lambda: _S.mlflow.log_artifact(path, artifact_path="checkpoint"))


def _on_sigterm(signum, _frame):
    _S.status = "KILLED"
    raise KeyboardInterrupt(f"signal {signum}")


def main() -> int:
    argv = sys.argv[1:]
    signal.signal(signal.SIGTERM, _on_sigterm)
    from absl import app
    from mujoco_playground.rl.rsl_rl import train

    if os.environ.get("MLFLOW_TRACKING_URI"):
        try:
            import mlflow
            _S.mlflow = mlflow
        except ImportError as e:
            print(f"MLFLOW_TRACKING_URI is set but {e.name} isn't importable; not logging", flush=True)
    if _S.mlflow is not None:
        _install(train)
        _call("start_run", lambda: _start(argv))

    def run(args):
        train.main(args)
        _finish()
        _S.status = "FINISHED"

    try:
        app.run(run, argv=["train", *argv])
    except SystemExit as e:
        if e.code not in (None, 0) and _S.status != "KILLED":
            _S.status = "FAILED"
        return int(e.code or 0)
    finally:
        m = _S.mlflow
        if m is not None and m.active_run() is not None:
            _call("end_run", lambda: m.end_run(_S.status))
            print(f"mlflow: run {_S.run_id} ended {_S.status}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
