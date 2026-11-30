"""The shadow runner's logic, without ROS (runbooks/sim2real.md).

Shadow mode is the only mode: the runner publishes what the policy *would* do on its own topics under
/policy/<name>/ and never on a topic that moves anything. Startup refuses an output topic outside /policy/<name>/ or
on the actuator list, and an engine whose equivalence check didn't pass for this exact ONNX file.

- kind "actions" (e.g. the SO-101 arm): obs -> the raw action vector on /policy/<name>/action.
- kind "twist" (a mobile-base policy): also the action mapped to a velocity (/policy/<name>/cmd_vel_proposed) and what
  the safety governor would let through (/policy/<name>/cmd_vel_governed), from a local copy of the governor's logic
  (safety_governor.core) with the robot's limits.yaml, fed with /scan. The real governor on the robot is untouched.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

# Topics that move the robot or change its safety state: never published by the runner.
ACTUATOR_TOPICS = frozenset({"/cmd_vel", "/cmd_vel_in", "/safety/estop", "/safety/reset", "/safety/heartbeat"})


class RefuseToStart(RuntimeError):
    pass


@dataclass
class TwistMap:
    vx_index: int = 0
    wz_index: int = 1
    vx_scale: float = 1.0
    wz_scale: float = 1.0


@dataclass
class RunnerConfig:
    name: str
    policy_dir: str
    kind: str = "actions"                      # actions | twist
    twist: TwistMap = field(default_factory=TwistMap)
    limits: dict = field(default_factory=dict)  # limits.yaml (twist only)

    @property
    def prefix(self) -> str:
        # ROS topic names allow letters, digits and _ only: so101-pick-cube -> /policy/so101_pick_cube/
        return "/policy/" + "".join(c if c.isalnum() else "_" for c in self.name) + "/"

    def topics(self) -> dict[str, str]:
        t = {"obs": self.prefix + "obs", "action": self.prefix + "action", "status": self.prefix + "status"}
        if self.kind == "twist":
            t |= {"scan": "/scan", "proposed": self.prefix + "cmd_vel_proposed",
                  "governed": self.prefix + "cmd_vel_governed"}
        return t

    @classmethod
    def from_dict(cls, d: dict) -> "RunnerConfig":
        twist = TwistMap(**d.get("twist", {}))
        return cls(name=d["name"], policy_dir=d["policy_dir"], kind=d.get("kind", "actions"), twist=twist,
                   limits=d.get("limits", {}))


def check_config(cfg: RunnerConfig) -> None:
    if cfg.kind not in ("actions", "twist"):
        raise RefuseToStart(f"unknown kind {cfg.kind!r}")
    for role, topic in cfg.topics().items():
        if role in ("obs", "scan"):
            continue  # inputs
        if topic in ACTUATOR_TOPICS or not topic.startswith(cfg.prefix):
            raise RefuseToStart(f"output topic {topic} is not a shadow topic under {cfg.prefix}")


def check_equivalence(policy_dir: str) -> dict:
    """The engine must have passed the equivalence check for the ONNX file the manifest names."""
    try:
        m = json.load(open(os.path.join(policy_dir, "manifest.json")))
        eq = json.load(open(os.path.join(policy_dir, "equivalence.json")))
    except FileNotFoundError as e:
        raise RefuseToStart(f"{e.filename} missing: run the equivalence check first") from None
    if not eq.get("passed"):
        raise RefuseToStart(f"equivalence check failed: {eq.get('violations')} violations, max abs err "
                            f"{eq.get('max_abs_err')}")
    if eq.get("onnx_sha256") != m.get("onnx_sha256"):
        raise RefuseToStart("equivalence.json is for another ONNX file than manifest.json")
    return {"manifest": m, "equivalence": eq}


class Shadow:
    def __init__(self, cfg: RunnerConfig, policy, obs_dim: int) -> None:
        check_config(cfg)
        self.cfg, self.policy, self.obs_dim = cfg, policy, obs_dim
        self.count = self.rejected = 0
        self.last_latency_ms: float | None = None
        self.last_state: str | None = None
        self.gov = None
        if cfg.kind == "twist":
            from safety_governor.core import Config, Governor
            self.gov = Governor(Config.from_dict(cfg.limits))

    def scan(self, now: float, scan) -> None:
        if self.gov is not None:
            self.gov.scan(now, scan)

    def step(self, now: float, obs, clock) -> dict | None:
        """One observation -> what the policy would do. None if the observation has the wrong size."""
        if len(obs) != self.obs_dim:
            self.rejected += 1
            return None
        t = clock()
        action = [float(a) for a in self.policy(obs)]
        self.last_latency_ms = (clock() - t) * 1000
        self.count += 1
        out: dict = {"action": action}
        if self.gov is not None:
            from safety_governor.core import Velocity
            tw = self.cfg.twist
            proposed = Velocity(vx=action[tw.vx_index] * tw.vx_scale, wz=action[tw.wz_index] * tw.wz_scale)
            self.gov.heartbeat(now)
            self.gov.command(now, proposed)
            d = self.gov.step(now)
            self.last_state = d.state
            out |= {"proposed": proposed, "governed": d.out, "state": d.state, "reason": d.reason}
        return out

    def status(self) -> dict:
        s = {"mode": "shadow", "kind": self.cfg.kind, "inferences": self.count, "rejected_obs": self.rejected,
             "last_latency_ms": self.last_latency_ms}
        if self.gov is not None:
            s["governor_state"] = self.last_state
        return s
