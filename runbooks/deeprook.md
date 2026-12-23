# DeepRook (`deeprook.nghodki.ai`)

Chess analytics chat: FastAPI backend (`api/`) + Next.js UI (`ui/`), behind the front door's sign-in
(admins). LLM via LiteLLM in-cluster. One replica each on **dgx-2** (idle GPU node; data on its disk).

| | |
|---|---|
| Manifests | `cluster/apps/deeprook/` (Argo CD app `deeprook`, project `apps`) |
| Images | Built on **dgx-2** (no hosted runner can read the private `deeprook/deeprook` source repo) and served from a local `registry:2` container on dgx-2 (`192.168.86.36:5001`, restart policy `unless-stopped`). Images are referenced by digest in `deeprook.yaml`; Kyverno admits them via the `deeprookkey` attestor (cosign key, public half in `policies/kyverno/verify-images.yaml`, private key only on dgx-2 at `~/.config/cosign/cosign.key`). Rebuild: rsync the `deeprook` tree from the Mac, `docker buildx build` (arm64 native), `crane push` to `localhost:5001`, `cosign sign --key ~/.config/cosign/cosign.key --allow-insecure-registry`, then update the digests in `deeprook.yaml`. |
| Data | PVC `deeprook-data` (local-path, 20 Gi) on dgx-2: `twic_database.db` (TWIC corpus) + `operational.db` (sessions, messages). Seeded once by the API init container from `api/seed/` in the image; an existing volume is never overwritten. |
| API | Fixed ClusterIP `10.43.0.156:8000`, uvicorn `api.main:app`. Env: `DATABASE_URI` / `OPERATIONAL_DATABASE_URI` → `/data/*.db`, `CORS_ORIGINS=https://deeprook.nghodki.ai`, `OPENAI_API_BASE_URL=http://10.43.0.150:4000/v1`, `OPENAI_API_KEY` from the KSOPS Secret `deeprook` (dedicated LiteLLM virtual key, alias `deeprook`). |
| UI | Fixed ClusterIP `10.43.0.157:3000`, `pnpm start`. `NEXT_PUBLIC_API_URL` is baked at build time to `https://deeprook.nghodki.ai`, so the browser calls the API through the front door (same origin, no CORS). |
| Front door | `deeprook.nghodki.ai` → `session_check admins`; `/api*` → API, rest → UI. Caddy in `cluster/platform/edge/caddy/Caddyfile` (inside `(nghodki_routes)`); DNS from `names.txt` (`deeprook  edge`) via `edge-zone.py generate`. |
| Network policy | Ingress: edge-caddy pods only. Egress (API): DNS, LiteLLM, internet HTTP(S). Egress (UI): DNS only. |

## Rotating the LiteLLM key

The `deeprook` Secret is a dedicated LiteLLM virtual key. To rotate: mint a new key with the LiteLLM
master key (`POST http://10.43.0.150:4000/key/generate`, `key_alias: deeprook`), encrypt it into
`cluster/apps/deeprook/deeprook.enc.yaml` with `sops --encrypt` on dgx-1 (the age key lives there), and
revoke the old key via the admin API. Argo CD rolls the API pod on the next sync.

## Upgrading

Bump `version` in `pyproject.toml` / `ui/package.json` in the `nikghodki/deeprook` repo (and the matching
`image:` tags in `deeprook.yaml`); the `build-sign.yml` push to `main` builds the new images, and the next
homelab sync deploys them. Refresh the seed databases by copying new `twic_database.db` / `operational.db`
into `cluster/apps/deeprook/api/seed/` before bumping.
