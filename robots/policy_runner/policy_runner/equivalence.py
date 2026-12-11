"""Output equivalence: the TensorRT engine against PyTorch's actions for the exported reference inputs.

  python3 -m policy_runner.equivalence <policy dir>   (policy.plan, reference.npz, manifest.json; writes equivalence.json)

Passes when every action component is within atol + rtol * |reference| (FP32 engine built with --noTF32: the
difference is float rounding, ~1e-6). Exit 0 = pass, 1 = fail. Also reports the engine's latency at batch 1.
"""
from __future__ import annotations

import json
import os
import sys
import time

import numpy as np

ATOL = 1e-4
RTOL = 1e-3


def compare(reference: np.ndarray, got: np.ndarray, atol: float = ATOL, rtol: float = RTOL) -> dict:
    err = np.abs(got - reference)
    bound = atol + rtol * np.abs(reference)
    return {
        "samples": int(reference.shape[0]),
        "max_abs_err": float(err.max()),
        "mean_abs_err": float(err.mean()),
        "max_rel_err": float((err / np.maximum(np.abs(reference), 1e-12)).max()),
        "violations": int((err > bound).sum()),
        "atol": atol, "rtol": rtol,
        "passed": bool((err <= bound).all()),
    }


def main(argv: list[str]) -> int:
    from policy_runner.trt_engine import Engine

    d = argv[0]
    m = json.load(open(os.path.join(d, "manifest.json")))
    ref = np.load(os.path.join(d, "reference.npz"))
    eng = Engine(os.path.join(d, "policy.plan"), m["input"], m["output"])
    got = np.stack([eng(o) for o in ref["obs"]])
    result = compare(ref["actions"].reshape(got.shape), got)
    t = time.perf_counter()
    for o in ref["obs"][:200]:
        eng(o)
    result["latency_ms_batch1"] = round((time.perf_counter() - t) / min(200, len(ref["obs"])) * 1000, 4)
    result |= {"model": m["model"], "version": m["version"], "onnx_sha256": m["onnx_sha256"]}
    eng.close()
    with open(os.path.join(d, "equivalence.json"), "w") as f:
        json.dump(result, f, indent=2)
    print("equivalence: " + json.dumps(result), flush=True)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
