# ghcr.io/nikghodki/deeprook-api: FastAPI backend (api/main.py, uvicorn :8000) for deeprook.nghodki.ai.
# Build context is this directory (cluster/apps/deeprook/api). The application source is copied from the
# deeprook repo at build time by image-spec.sh (it stages the repo tree into a temp context next to this
# Dockerfile). Seed SQLite databases (twic_database.db, operational.db) ship in ./seed and are copied into a
# writable PVC on first start by the init container in deeprook.yaml.
# Tag: the version in the deeprook repo's pyproject.toml (image-spec.sh); the commit tag sha-<12>.
FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
ARG DEBIAN_FRONTEND=noninteractive
# curl for healthcheck; git for any runtime VCS reads. No GPU: the player simulator is optional and not
# preloaded (SIMULATOR_PRELOAD=false); chat uses LiteLLM over HTTP.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl git ca-certificates stockfish \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --upgrade pip uv
WORKDIR /app
# Dependencies first (cached layer). Install ONLY the third-party dependencies from
# deeprook-v2/pyproject.toml (no project install: hatchling would need the whole
# tree, including the LICENSE file, and the app runs from the source copied below).
# The v2 app lives at deeprook-v2/ in the staged context; the repo-root
# pyproject.toml belongs to the legacy v1 tree and has different deps.
COPY deeprook-v2/pyproject.toml ./pyproject.toml
RUN python3 - <<'PYEOF' > /tmp/requirements.txt
import tomllib
deps = tomllib.load(open("pyproject.toml", "rb")).get("project", {}).get("dependencies", [])
print("\n".join(deps))
PYEOF
RUN uv pip install --system --no-cache -r /tmp/requirements.txt && rm /tmp/requirements.txt
# Application source (staged by image-spec.sh from the deeprook repo). .dockerignore excludes
# node_modules, .venv, .git, logs, checkpoints and the huge data files.
COPY . /app
# Seed databases land under /app/seed; the init container copies them onto the PVC once.
# Run as a non-root uid in the root group (0) so the PVC (fsGroup 0) is writable.
RUN mkdir -p /app/seed /data && chown -R 10001:0 /app /data
USER 10001:0
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/api/v1/health/ping || exit 1
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
