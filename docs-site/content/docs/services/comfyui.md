---
title: "ComfyUI"
description: "MiniMax H3 video + audio generation on dgx-2: ComfyUI behind Pocket ID, weights staged from dgx-1 over QSFP."
---

| | |
|---|---|
| Purpose | Text/image/reference-to-video with native synchronized stereo audio (MiniMax H3, 33B omni-modal DiT); 4-15 s, 24 fps, 768p-class |
| Host | dgx-2 (GB10; ~109 GB free unified memory) |
| App | host service `comfyui` (systemd): ComfyUI v0.48.0 at `/opt/comfyui/src`, venv `/opt/comfyui/venv` (torch 2.15.0+cu132), bound to **127.0.0.1:8188** |
| Gate | `hosts/stacks/comfyui` (`playbooks/comfyui.yml`, `/opt/homelab/comfyui`): Caddy on **192.168.86.36:8189**, checks the front door's `X-Edge-Origin` token; `/system_stats` open for checks |
| URL | `https://comfy.nghodki.ai` (front door, Pocket ID `edge-auth` client, group `admins`) |
| Weights | `/srv/models/minimax-h3/*` via `/opt/comfyui/extra_model_paths.yaml`; master copy in dgx-1's DGXMM-managed HF cache (`Comfy-Org/MiniMax-H3`), rsynced over the 200 Gb/s QSFP link |
| Sign-in | None of its own — the front door is the only authentication (decision 0011) |
| Health | Gatus `comfy.nghodki.ai` (302), `ComfyUI gate refuses direct access` (403), `ComfyUI app up` (`/system_stats`); Homepage tile (Models) |
| Smoke test | `/opt/comfyui/smoke_h3.py` on dgx-2 (API-format T2V graph against loopback) |

## Deploy

The gate and the unit are Ansible-managed (`playbooks/comfyui.yml`, always `--check --diff` first); the front-door
route and DNS come from the repo via Argo CD. The venv, checkout and weights are hand-provisioned (too large for
Ansible) — the exact steps are in [runbooks/comfyui.md](https://github.com/nikghodki/homelab/blob/main/runbooks/comfyui.md).

## Notes

- Downloads run on dgx-1 (~13 MB/s egress vs dgx-2's ~2.5 MB/s) with `HF_HUB_DISABLE_XET=1` — hub ≥ 2.7's Xet
  transfer protocol doesn't resolve on this network and stalls.
- comfy-kitchen has no sm_121 fatbins; its fused int8 paths fall back to triton/eager on the GB10 (upstream
  Comfy-Org/ComfyUI#16468). H3 int8 on a single Spark is proven by #16587's environment.
- The official "api_" ComfyUI templates are MiniMax *cloud* nodes; local generation uses the plain
  `video_minimax_h3_*` workflows or the smoke-test graph.
