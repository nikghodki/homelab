---
title: "Kips"
description: "Kips, the embodied ESP32 mascot: its voice brain (xiaozhi-esp32-server) and local TTS (Kokoro) on the Jetson, how the board connects, and what is still pending."
---

| | |
|---|---|
| What it is | A fluffy creature on a Waveshare ESP32-S3-Touch-AMOLED-1.8 board — the ops-homepage mascot with a body, a wake word ("hey kips"), a mic and a speaker. The board is a thin client; all intelligence runs on the Jetson |
| Host / stack | Jetson, `/opt/homelab/kips`: `xiaozhi-esp32-server` (voice brain + OTA endpoint) and `kokoro` (local TTS), digest-pinned, host network (`hosts/stacks/kips`, `playbooks/kips.yml`; runbooks/kips.md) |
| Ports | 8001 ws (`:8000` is taken by a Hermes profile), 8003 OTA/HTTP, 8880 Kokoro — loopback-only bind |
| URL | none — LAN only, no front-door route; the board talks to `192.168.86.211:8003` directly |
| Config | `hosts/stacks/kips/xiaozhi-server/config.yaml.j2`, rendered 0600: an override the server deep-merges over the image's bundled config (persona, modules, tools) |
| Pipeline | Silero VAD (in the image) → Sherpa-ONNX SenseVoice ASR (playbook-provisioned) → the gateway (`model.nghodki.ai/v1`, model `default`, key from `secrets/kips.enc.yaml`) → Kokoro TTS (voice `af_sky`) |
| Memory | `mem_local_short` — local, summarized by the same gateway model |
| Home control | `hass_state` tool → the Home Assistant on the same Jetson; active once `kips_ha_token` is in `secrets/kips.enc.yaml` |
| Health | none in Gatus yet; the playbook verifies the ws port, both containers and Kokoro's `/health` at deploy time |
| Depends on | the Jetson; the gateway for the LLM; modelscope for the ASR model download |

## The board

Pending hardware (bought 2026-12-15): firmware from [xiaozhi-esp32](https://github.com/78/xiaozhi-esp32)
(branch `release/v6.1`, this board is a supported target), OTA endpoint `http://192.168.86.211:8003`, custom
"hey kips" wake word, and the six state clips pre-rendered as JPEG sprite packs for the panel (the ESP32 cannot
decode video). The server hands the board everything else — ws address, persona, tools — through the OTA
response, so a re-point is one field in the config template.

If the Jetson's IP moves (no DHCP reservation yet), update `server.websocket` and `server.vision_explain` in the
config template and re-run the playbook.
