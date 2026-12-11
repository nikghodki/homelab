# robots

```
robots/
  models/     # robot description (one source → URDF, MJCF, USD)
  tasks/      # training tasks: reward, termination, domain randomization
  policies/   # trained policy manifests (MLflow version, checksum, limits)
  maps/       # SLAM maps
  safety/     # safety governor: limits.yaml (speed caps, watchdogs), the node (governor/) and the motion bridge
              # for picoclaw's MCP motion tools (motion_bridge/); runbooks/robot-safety.md
  sim/        # simulator images (Isaac Lab, MuJoCo), measure.sh, the job queue (queue/) and the ONNX export (export/);
              # run via hosts/stacks/sim
  policy_runner/  # exported policies on the Jetson: TensorRT, equivalence check, ROS 2 shadow runner (runbooks/sim2real.md)
```

Changes reach the Pi only while the robot is docked.
