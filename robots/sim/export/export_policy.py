"""Export a registered MuJoCo Playground 1.x policy to ONNX, with reference inputs/outputs (plan P6.8; runbooks/sim2real.md).

  python export_policy.py --model so101-pick-cube --version 1 [--samples 512] [--out /tmp/export]

Reads the model version from the MLflow registry, downloads its run's RSL-RL checkpoint, rebuilds the actor the way
Playground's own deploy code does (one world, the registered env's runner config), and writes to <out>/<model>-v<version>:

- policy.onnx      RSL-RL's export (opset 18): observation normalizer + MLP + deterministic action, input `obs` (1, N)
- reference.npz    `obs` (samples, N) drawn from the normalizer's running mean/std, `actions` from PyTorch on CPU
- manifest.json    model, version, run, env, dimensions, tensor names, ONNX sha256

The same three files go to the run as artifacts under export/<model>-v<version>/, where the Jetson side fetches them.
"""
from __future__ import annotations

import argparse
import copy
import dataclasses
import glob
import hashlib
import json
import os
import tempfile


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--model", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--samples", type=int, default=512)
    p.add_argument("--out", default="/tmp/export")
    a = p.parse_args()

    import mlflow
    import numpy as np
    import torch
    from mlflow.tracking import MlflowClient
    from mujoco_playground._src.rl import env_registry
    from mujoco_playground._src.rl.rsl_rl import vecenv_wrapper
    from rsl_rl import runners

    client = MlflowClient()
    mv = client.get_model_version(a.model, a.version)
    run = client.get_run(mv.run_id)
    env_id = run.data.params.get("env")
    if not env_id:
        raise SystemExit(f"run {mv.run_id} has no `env` param (not a playground1 run?)")
    with tempfile.TemporaryDirectory() as d:
        mlflow.artifacts.download_artifacts(artifact_uri=f"runs:/{mv.run_id}/checkpoint", dst_path=d)
        ckpts = sorted(glob.glob(os.path.join(d, "**", "model_*.pt"), recursive=True))
        if not ckpts:
            raise SystemExit(f"no model_*.pt under runs:/{mv.run_id}/checkpoint")
        ckpt = ckpts[-1]

        device = "cuda:0" if torch.cuda.is_available() else "cpu"
        entry = env_registry.get(env_id)
        cfg = copy.deepcopy(entry.runner_cfg)
        cfg.nworld = 1
        env = vecenv_wrapper.RslRlVecEnvWrapper(entry.env_builder(nworld=1, device=device),
                                                clip_actions=cfg.clip_actions, cfg=cfg.vecenv_wrapper_cfg)
        runner = runners.OnPolicyRunner(env, dataclasses.asdict(cfg), device=device)
        runner.load(ckpt, load_cfg={"actor": True}, map_location=device)

        out = os.path.join(a.out, f"{a.model}-v{a.version}")
        os.makedirs(out, exist_ok=True)
        runner.export_policy_to_onnx(out, "policy.onnx")
        # torch's exporter keeps the weights in policy.onnx.data; fold them in, so the model is one file to copy,
        # hash and hand to trtexec, and check it.
        import onnx
        onnx_path = os.path.join(out, "policy.onnx")
        proto = onnx.load(onnx_path)
        onnx.save_model(proto, onnx_path, save_as_external_data=False)
        if os.path.exists(onnx_path + ".data"):
            os.remove(onnx_path + ".data")
        onnx.checker.check_model(onnx_path)
        model = runner.alg.get_policy().as_onnx(verbose=False).to("cpu").eval()
        (dummy,) = model.get_dummy_inputs()
        obs_dim = dummy.shape[-1]

    # Reference inputs where the policy actually operates: the normalizer's running statistics (RSL-RL's
    # EmpiricalNormalization keeps _mean and _std), else unit Gaussian; plus the all-zero observation.
    norm = model.obs_normalizer
    mean = getattr(norm, "_mean", None)
    std = getattr(norm, "_std", None)
    g = torch.Generator().manual_seed(0)
    noise = torch.randn(a.samples - 1, obs_dim, generator=g)
    obs = noise if mean is None else mean.reshape(1, -1).cpu() + std.reshape(1, -1).cpu() * noise
    obs = torch.cat([torch.zeros(1, obs_dim), obs]).float()
    with torch.no_grad():
        actions = torch.cat([model(obs[i:i + 1]) for i in range(len(obs))])  # batch 1, as on the robot
    np.savez(os.path.join(out, "reference.npz"), obs=obs.numpy(), actions=actions.numpy())

    manifest = {
        "model": a.model, "version": str(a.version), "run_id": mv.run_id, "env": env_id,
        "checkpoint": os.path.basename(ckpt), "obs_dim": int(obs_dim), "action_dim": int(actions.shape[-1]),
        "input": model.input_names[0], "output": model.output_names[0], "opset": 18,
        "normalizer": mean is not None, "samples": int(len(obs)),
        "onnx_sha256": hashlib.sha256(open(onnx_path, "rb").read()).hexdigest(),
    }
    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)
    client.log_artifacts(mv.run_id, out, artifact_path=f"export/{a.model}-v{a.version}")
    print("export: " + json.dumps(manifest), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
