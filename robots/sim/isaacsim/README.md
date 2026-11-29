# Isaac Sim 6.2 (plan P6.3)

NVIDIA's Isaac Sim image is used as published (`nvcr.io/nvidia/isaac-sim:6.2.0`, pinned by digest in
`hosts/stacks/sim/compose.yaml`, profile `isaacsim`); nothing here is built on top of it. Runs on dgx-1. How to run
it, results and the livestream: runbooks/simulation.md, "Isaac Sim".

| File | What |
|---|---|
| `sensor_smoke.py` | Headless RTX camera (RGB + depth) and RTX LiDAR check on a scene that downloads no assets; run by the `isaacsim-smoke` service with the image's `python.sh` |
| `web-viewer/` | NVIDIA's WebRTC browser client, copied unchanged (Apache-2.0) from the image's `/isaac-sim/skills/isaac-sim-web-viewer/docker/web-viewer`; built as `homelab/isaacsim-web-viewer:6.2.0-webrtc2.1.5` (`@nvidia/create-ov-web-rtc-app` 2.1.5, from NVIDIA's npm registry) |

When the Isaac Sim tag changes, copy `web-viewer/` again from the new image and bump both tags.
