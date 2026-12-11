"""ROS 2 shadow runner for an exported policy on the Jetson (runbooks/sim2real.md).

  python3 -m policy_runner.node /etc/policy-runner/<name>.yaml

In:  /policy/<name>/obs (std_msgs/Float32MultiArray, the policy's observation vector); /scan (twist policies).
Out: /policy/<name>/action (Float32MultiArray), /policy/<name>/status (String, JSON, 1 Hz);
     twist policies also /policy/<name>/cmd_vel_proposed and /policy/<name>/cmd_vel_governed (Twist).
Nothing else: see shadow.py for what startup refuses.
"""
from __future__ import annotations

import json
import os
import sys
import time

import rclpy
import yaml
from geometry_msgs.msg import Twist
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from std_msgs.msg import Float32MultiArray, String

from policy_runner.shadow import RunnerConfig, Shadow, check_equivalence
from policy_runner.trt_engine import Engine


def _twist(v) -> Twist:
    m = Twist()
    m.linear.x, m.linear.y, m.angular.z = float(v.vx), float(v.vy), float(v.wz)
    return m


class PolicyRunner(Node):
    def __init__(self, cfg: RunnerConfig) -> None:
        super().__init__("policy_runner_" + cfg.name.replace("-", "_"))
        checked = check_equivalence(cfg.policy_dir)
        m = checked["manifest"]
        self.engine = Engine(os.path.join(cfg.policy_dir, "policy.plan"), m["input"], m["output"])
        self.shadow = Shadow(cfg, self.engine, self.engine.obs_dim)
        self.info = {"model": m["model"], "version": m["version"], "onnx_sha256": m["onnx_sha256"],
                     "equivalence_max_abs_err": checked["equivalence"]["max_abs_err"]}
        t = cfg.topics()
        self.pub_action = self.create_publisher(Float32MultiArray, t["action"], 10)
        self.pub_status = self.create_publisher(String, t["status"], 10)
        self.create_subscription(Float32MultiArray, t["obs"], self._on_obs, 10)
        self.pub_proposed = self.pub_governed = None
        if cfg.kind == "twist":
            self.pub_proposed = self.create_publisher(Twist, t["proposed"], 10)
            self.pub_governed = self.create_publisher(Twist, t["governed"], 10)
            self.create_subscription(LaserScan, t["scan"], self._on_scan, qos_profile_sensor_data)
        self.create_timer(1.0, self._status)
        self.get_logger().info(f"shadow runner {cfg.name}: {json.dumps(self.info)}; topics {json.dumps(t)}")

    def _on_scan(self, msg: LaserScan) -> None:
        from safety_governor.core import Scan
        self.shadow.scan(time.monotonic(), Scan(msg.angle_min, msg.angle_increment, tuple(msg.ranges),
                                                msg.range_min, msg.range_max))

    def _on_obs(self, msg: Float32MultiArray) -> None:
        out = self.shadow.step(time.monotonic(), list(msg.data), time.perf_counter)
        if out is None:
            return
        self.pub_action.publish(Float32MultiArray(data=out["action"]))
        if self.pub_proposed is not None:
            self.pub_proposed.publish(_twist(out["proposed"]))
            self.pub_governed.publish(_twist(out["governed"]))

    def _status(self) -> None:
        self.pub_status.publish(String(data=json.dumps(self.shadow.status() | self.info, separators=(",", ":"))))


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    with open(argv[0]) as f:
        cfg = RunnerConfig.from_dict(yaml.safe_load(f))
    rclpy.init()
    node = PolicyRunner(cfg)
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.engine.close()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
