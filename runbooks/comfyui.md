# ComfyUI — MiniMax H3 video generation on dgx-2

ComfyUI serving [MiniMax H3](https://huggingface.co/MiniMaxAI/MiniMax-H3) (33B omni-modal video DiT with native
synchronized stereo audio; the Comfy-Org repackaging `Comfy-Org/MiniMax-H3` is what runs). Text-to-video,
first/last-frame-to-video and omni-reference-to-video, 4-15 s at 24 fps, 768p-class canvas, audio included.

| | |
|---|---|
| URL | `https://comfy.nghodki.ai` (front door, Pocket ID sign-in, group `admins`) |
| Host | dgx-2 (GB10, ~109 GB free unified memory; dgx-1 keeps the LLM routes) |
| App | host service `comfyui` (systemd), ComfyUI v0.48.0 at `/opt/comfyui/src`, venv `/opt/comfyui/venv` (torch 2.15.0+cu132, aarch64) |
| Ports | app: **127.0.0.1:8188 only** (loopback bind is deliberate); gate: **192.168.86.36:8189** (LAN, token-checked) |
| Gate | `hosts/stacks/comfyui` (compose stack, deployed by `playbooks/comfyui.yml`): Caddy that checks the front door's `X-Edge-Origin` token; `/system_stats` open for checks, everything else 403 without it |
| Weights | `/srv/models/minimax-h3/{diffusion_models,text_encoders,vae,loras,embeddings}`, mapped by `/opt/comfyui/extra_model_paths.yaml` (`--extra-model-paths-config`), so they survive ComfyUI upgrades |
| Master weights | dgx-1's DGXMM-managed HF cache: `~/.cache/huggingface/hub/models--Comfy-Org--MiniMax-H3` (runbooks/litellm.md's DGXMM; not a DGXMM deployment — DGXMM has no diffusion engine) |
| Unit | `hosts/files/comfyui/comfyui.service`, installed by the playbook (`HF_HUB_DISABLE_XET=1`; see "Hub quirks") |
| Health | Gatus `comfy.nghodki.ai` (302 signed out), `ComfyUI gate refuses direct access` (403), `ComfyUI app up` (`/system_stats`); Homepage tile under Models |
| Smoke test | `/opt/comfyui/smoke_h3.py` on dgx-2 (API-format T2V graph, runs against 127.0.0.1:8188) |

## Access path

Browser → `comfy.nghodki.ai` (edge CoreDNS at the VIP) → front-door Caddy (`@comfy`, `import signed_in
192.168.86.36:8189 admins`, decision 0011) → gate Caddy on dgx-2:8189 (checks `X-Edge-Origin`) → ComfyUI on
127.0.0.1:8188. The UI's WebSocket (`/ws`, progress updates) goes through the same chain. ComfyUI has no login
of its own; the front door is the only authentication. Direct LAN access to the app is refused by design — only
the gate is published, and it 403s without the door's token.

Sign-in is the shared `edge-auth` Pocket ID client (runbooks/sign-in.md). The client admits only `admins` today;
for a family app, add `family` to its `groups` in `identity/pocket-id.yaml`, sync, and change the route's group.

## Deploy

```bash
# from dgx-1, in a checkout of this repo at the merge commit:
cd hosts && ansible-playbook playbooks/comfyui.yml --check --diff   # then for real
```

The playbook deploys the gate stack to `/opt/homelab/comfyui`, installs/refreshes the unit (loopback bind) and
verifies the gate 403s without the token. The front-door route and DNS come from the repo via Argo CD (~3 min
after merge); the name is in `cluster/platform/edge/names.txt` (regenerate zones with
`.github/scripts/edge-zone.py generate` if you add more). Verify end to end with
`.github/scripts/verify-edge-auth.sh` (route and gate are in its ROUTES/GATES).

## Weights

The full set the user picked (2026-12-14): fl2va + ref2va × {pruned int8_convrot, pruned w6a8, pruned bf16},
the NVFP4-AWQ and int8 Qwen3-VL-32B text encoders, int8 + fp16 video VAEs, fp32 audio VAE, both turbo LoRAs,
style embeddings (~205 GB). The minimal working set for text/image-to-video is the int8_convrot fl2va DiT
(19.5 GB) + NVFP4-AWQ encoder (15.7 GB) + both VAEs + the 4-step turbo LoRA (~38 GB).

Downloads run on **dgx-1** (its WiFi egress is ~13 MB/s vs dgx-2's ~2.5 MB/s) into the default HF cache, then
cross over the 200 Gb/s QSFP link:

```bash
# dgx-1: download (Xet disabled — see Hub quirks); resumable, re-run the same patterns
HF_HUB_DISABLE_XET=1 python3 - <<'EOF'
from huggingface_hub import snapshot_download
snapshot_download("Comfy-Org/MiniMax-H3", allow_patterns=[...], max_workers=4)
EOF

# dgx-1 -> dgx-2 (snapshot dirs are symlink farms; -L dereferences into plain files)
SNAP=~/.cache/huggingface/hub/models--Comfy-Org--MiniMax-H3/snapshots/<sha>
ssh nikghodki-dgx-2@10.100.136.2 'mkdir -p /srv/models/minimax-h3'
rsync -aL -e "ssh -b 10.100.136.1" "$SNAP/diffusion_models/" nikghodki-dgx-2@10.100.136.2:/srv/models/minimax-h3/diffusion_models/
# ...repeat per component dir (text_encoders, vae, loras, embeddings)
```

ComfyUI rescans its model folders per request — no restart needed after adding files.

## Smoke test

```bash
ssh nikghodki-dgx-2@192.168.86.36 '/opt/comfyui/venv/bin/python /opt/comfyui/smoke_h3.py'          # ~1 s clip
ssh nikghodki-dgx-2@192.168.86.36 '/opt/comfyui/venv/bin/python /opt/comfyui/smoke_h3.py --length 124 --steps 20'  # ~5 s, real quality
```

It posts a minimal API-format graph (the official "api_" workflow templates are MiniMax *cloud* nodes, not local
graphs) and prints the output path under `/opt/comfyui/src/output/video/`.

## Hub quirks (why the flags look odd)

- `HF_HUB_DISABLE_XET=1` everywhere (unit, downloads): `huggingface_hub` ≥ 2.7 defaults to the Xet transfer
  protocol, whose CAS endpoints don't resolve on this network — downloads stall. `HF_HUB_ENABLE_HF_TRANSFER`
  is a deprecated no-op in 2.7.
- dgx-2's egress was root-caused 2026-12-14: flaky router DNS (bypassed with 1.1.1.1/9.9.9.9 in its WiFi
  profile) + WiFi powersave (off). Both Sparks are WiFi-only; dgx-1 is the download box, dgx-2 the serving box.

## GB10 (sm_121) notes

- comfy-kitchen's CUDA backend ships no sm_121 fatbins (sm_75/80/89/90/90a/100f/120f only), so its fused int8
  paths fall back to triton/eager on the Sparks. Upstream issue Comfy-Org/ComfyUI#16468 documents the same
  hardware; the workaround there (`comfy_kitchen.disable_backend("cuda")`) is the lever if a kitchen path aborts.
- H3 int8 on a single GB10 is proven by upstream issue #16587's environment (~26-40 GB peak for 864x480/124
  frames); the whole box shares one unified memory pool with everything else on dgx-2 — keep an eye on
  `free -h` before long clips, and prefer the int8/w6a8 builds over bf16 for daily use.

## Re-provisioning dgx-2 from scratch

The venv/checkout/weights are hand-provisioned (too large/slow for Ansible); to rebuild:

```bash
sudo mkdir -p /opt/comfyui /srv/models/minimax-h3 && sudo chown $USER /opt/comfyui /srv/models/minimax-h3
git clone --depth 1 --branch v0.48.0 https://github.com/Comfy-Org/ComfyUI.git /opt/comfyui/src
python3 -m venv /opt/comfyui/venv && /opt/comfyui/venv/bin/pip install -U pip
/opt/comfyui/venv/bin/pip install torch torchvision torchaudio --extra-index-url https://download.pytorch.org/whl/cu130
/opt/comfyui/venv/bin/pip install -r /opt/comfyui/src/requirements.txt huggingface_hub
# extra_model_paths.yaml + smoke_h3.py: see git history of this change (2026-12-14); weights: rsync per above
# then run playbooks/comfyui.yml (installs the unit, starts it, deploys the gate)
```

## Related

- runbooks/sign-in.md (edge-auth, decision 0011), runbooks/edge.md (names.txt, front door), runbooks/litellm.md
  (DGXMM's cache on dgx-1), docs-site services page `services/comfyui.md`.
