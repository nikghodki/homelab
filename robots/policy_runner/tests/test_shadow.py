"""Shadow runner logic (no ROS, no TensorRT): topics, the equivalence gate, actions and the governed twist."""
import itertools
import json

import pytest

from policy_runner.equivalence import compare
from policy_runner.shadow import RefuseToStart, RunnerConfig, Shadow, check_config, check_equivalence

import numpy as np


def clock():
    c = itertools.count()
    return lambda: next(c) * 0.0001


def test_outputs_are_shadow_topics_only():
    for kind in ("actions", "twist"):
        cfg = RunnerConfig(name="p", policy_dir="/x", kind=kind)
        check_config(cfg)
        outs = [t for r, t in cfg.topics().items() if r not in ("obs", "scan")]
        assert outs and all(t.startswith("/policy/p/") for t in outs)
    with pytest.raises(RefuseToStart):
        check_config(RunnerConfig(name="p", policy_dir="/x", kind="live"))
    # ROS topic names: no dashes
    assert RunnerConfig(name="so101-pick-cube", policy_dir="/x").topics()["action"] == "/policy/so101_pick_cube/action"


def test_actions_policy():
    s = Shadow(RunnerConfig(name="arm", policy_dir="/x"), lambda o: [x * 2 for x in o[:2]], obs_dim=3)
    assert s.step(0.0, [1, 2, 3], clock())["action"] == [2.0, 4.0]
    assert s.step(0.0, [1, 2], clock()) is None  # wrong size: counted, not run
    st = s.status()
    assert st["mode"] == "shadow" and st["inferences"] == 1 and st["rejected_obs"] == 1


def test_twist_goes_through_the_governor_logic():
    from safety_governor.core import Scan
    cfg = RunnerConfig(name="base", policy_dir="/x", kind="twist",
                       limits={"max_linear": 0.2, "max_angular": 1.0, "heartbeat_required": True})
    s = Shadow(cfg, lambda o: [0.4, 0.3], obs_dim=1)
    # no scan yet: the governor fails safe, the governed command is zero
    out = s.step(1.0, [0.0], clock())
    assert out["proposed"].vx == pytest.approx(0.4) and out["governed"].vx == 0 and out["state"] == "fault"
    # a clear scan: 0.4 m/s is clamped to the 0.2 cap, the turn passes
    s.scan(1.0, Scan(angle_min=-3.14, angle_increment=0.01, ranges=tuple([5.0] * 628), range_min=0.05, range_max=12.0))
    out = s.step(1.05, [0.0], clock())
    assert out["governed"].vx == pytest.approx(0.2) and out["governed"].wz == pytest.approx(0.3)
    assert out["state"] == "limited"


def test_equivalence_gate(tmp_path):
    (tmp_path / "manifest.json").write_text(json.dumps({"onnx_sha256": "a"}))
    with pytest.raises(RefuseToStart, match="missing"):
        check_equivalence(str(tmp_path))
    (tmp_path / "equivalence.json").write_text(json.dumps({"passed": False, "violations": 3, "max_abs_err": 1}))
    with pytest.raises(RefuseToStart, match="failed"):
        check_equivalence(str(tmp_path))
    (tmp_path / "equivalence.json").write_text(json.dumps({"passed": True, "onnx_sha256": "b"}))
    with pytest.raises(RefuseToStart, match="another ONNX"):
        check_equivalence(str(tmp_path))
    (tmp_path / "equivalence.json").write_text(json.dumps({"passed": True, "onnx_sha256": "a"}))
    assert check_equivalence(str(tmp_path))["equivalence"]["passed"]


def test_compare():
    ref = np.array([[0.5, -1.0], [2.0, 0.0]], dtype=np.float32)
    assert compare(ref, ref + 1e-6)["passed"]
    bad = compare(ref, ref + np.array([[0, 0.01], [0, 0]], dtype=np.float32))
    assert not bad["passed"] and bad["violations"] == 1
