# antares

A batch security agent built on [Cisco's open-weight Antares model](https://huggingface.co/fdtn-ai/antares-1b)
(`fdtn-ai/antares-1b`, Apache-2.0, base IBM Granite 4.0). It localizes vulnerabilities: given a **CWE identifier +
description** and a **code repository**, it reports which files are likely affected, as SARIF or JSON. It does not
explain why a file is vulnerable or write exploits — only which files to look at.

This is a **batch scanner**, not an interactive agent: it does not serve A2A, call MCP tools, or publish to NATS.
It lives under `agents/` so it is inventoried, its card is scanned by a2a-scanner in CI, and its scopes/budget are
recorded like the rest of the fleet's agents.

## Status

| Piece | State |
|---|---|
| HF access to `fdtn-ai/antares-1b` | granted (gated repo; manual review cleared 2026-12-10) |
| Agent contract files (`card.yaml`, `scopes.yaml`, `budget.yaml`, `defenseclaw.yaml`) | added here |
| Model served (vLLM on a Spark, or a LiteLLM alias) | **not yet** |
| Antares CLI harness (sandboxed agent loop) | **not yet** |
| CI scan step that runs it over repos | **not yet** |

So the definition is in place; the runtime is the next step.

## How it is meant to run

1. **Serve the model.** `vllm serve fdtn-ai/antares-1b` on a Spark (OpenAI-compatible), or register it as a
   LiteLLM alias. Antares uses a specific chat template and a `<think>` / `<tool_call>` / `<tool_response>` format,
   so it is served as-is and driven by the CLI harness below.
2. **Run the harness.** The bundled **Antares CLI** (a ZIP in the gated HF repo's *Files and versions* tab) wraps
   the agent loop: it points at any OpenAI-compatible endpoint, mounts a **read-only** repo snapshot, executes the
   model's `grep`/`find`/`cat` commands in a sandbox, and emits candidate files as human-readable / JSON / SARIF.
   The model's own budget is **≤15 terminal calls** per run, then it must call `submit_vulnerable_files` or
   `submit_no_vulnerability_found`.
3. **Sandbox is mandatory.** It runs commands, so: Docker `--network=none`, read-only repo mount, ~10 s per-command
   timeout, human oversight on the output. See the model card's deployment notes.

## What to expect (honest limits)

- **Accuracy is modest in absolute terms:** File-F1 **0.209** on VLoc Bench (500 tasks, 290 repos, 147 CWEs). It
  beats GLM-5.2 / Gemini-3-Pro / GPT-5-Mini there, but 0.21 means it is often imprecise — a triage aid, not a gate.
- **Weak on:** large repos (>10 MB — 15 commands can't cover them), multi-file vulns (5+ files), and CWEs needing
  semantic reasoning rather than grep-able patterns (e.g. CWE-732, CWE-667, CWE-401).
- **Knowledge cutoff:** April 2025.
- It **complements** the existing CI scanners (Semgrep for rule-based SAST, Trivy for dependency CVEs); it adds a
  different signal — "given this CWE, which files are likely affected?"

## Contract files

| File | Holds |
|---|---|
| `card.yaml` | A2A agent card; scanned by a2a-scanner in CI (`.github/scripts/scan-agents.py`) |
| `scopes.yaml` | the one model route; no MCP / host / NATS / A2A (batch tool) |
| `budget.yaml` | per-run caps; `terminal_calls: 15` mirrors the model's budget |
| `defenseclaw.yaml` | `route: none` (no hooked tool calls); governance is the sandbox; `tier: read-only` |

## Next steps

1. Download the weights + the Antares CLI with an HF token that has access (`hf download fdtn-ai/antares-1b`).
2. Stand up the vLLM route on a Spark and smoke-test one CWE against a small repo.
3. Decide where it runs as a CI step (next to Agentic Radar in `pr-checks.yml`, uploading a SARIF artifact) and
   wire `build-sign.yml` / `image-spec.sh` if it gets a container image.