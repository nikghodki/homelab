# Isaac Sim 6.2 (plan P6.3)

NVIDIA's Isaac Sim image is used as published (`nvcr.io/nvidia/isaac-sim:6.2.0`, pinned by digest). The stack is
`hosts/stacks/isaacsim` on dgx-1 (`playbooks/isaacsim.yml`), with NVIDIA's web viewer in `hosts/stacks/isaacsim/viewer`.
How to run it, results and the livestream (https://isaac.nghodki.ai): runbooks/simulation.md, "Isaac Sim".

| File | What |
|---|---|
| `sensor_smoke.py` | Headless RTX camera (RGB + depth) and RTX LiDAR check on a scene that downloads no assets; the stack's `smoke` service runs it with the image's `python.sh` (the playbook copies it in) |

When the Isaac Sim tag changes, copy the viewer again from the new image's `/isaac-sim/skills/isaac-sim-web-viewer/docker/web-viewer`,
keep the two marked homelab changes, and bump both tags.
