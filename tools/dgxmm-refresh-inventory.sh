#!/usr/bin/env bash
# Fix stale DGXMM inventory records — the cause of gateway 503s like
#   "muse-glimmer-30b could not start: pack smaller than 1 MiB (incomplete or stub)"
#   or "<model> is not downloaded"
# when an on-demand model (e.g. `default` → muse-glimmer on dgx-2) is woken.
#
# Run from the Mac terminal (no Claude Code needed — it's downstream of the gateway):
#   ~/workspace/homelab/tools/dgxmm-refresh-inventory.sh
#
# Root cause: a transient node-probe stat hiccup on dgx-2 records a healthy pack as a
# 0-byte stub (or drops it from inventory); the periodic rescan (5 min) heals it.
# Since 2027-01-02 the DGXMM wake path also self-heals (it refreshes + retries once
# before failing — patch in dgx-1 ~/workspace/dgx-model-manager dgmm/deployer/service.py),
# so this script is a manual escape hatch you should rarely need.
set -euo pipefail

DGX=${DGXMM_HOST:-nikghodki-dgx@192.168.86.44}

ssh "$DGX" 'bash -s' <<'REMOTE'
set -e
docker exec -i dgxmm python3 - > /tmp/.dgxmm_creds <<'PY'
from dgxmm.config import load_settings
from dgxmm.db import Database
from dgxmm.auth.sessions import create_session
s = load_settings("/app/config.yaml")
db = Database(f"sqlite:///{s.db_path}")
token, csrf = create_session(db, 3, "127.0.0.1", 300)
print(token)
print(csrf)
PY
TOKEN=$(sed -n 1p /tmp/.dgxmm_creds)
CSRF=$(sed -n 2p /tmp/.dgxmm_creds)
rm -f /tmp/.dgxmm_creds
echo "refreshing DGXMM inventory..."
curl -s --unix-socket "$HOME/workspace/dgx-model-manager/data/run/admin.sock" \
  -X POST http://localhost/dgxmm/api/inventory/refresh \
  -H "Cookie: dgxmm_session=$TOKEN" -H "X-CSRF-Token: $CSRF" \
  -w '\nHTTP %{http_code}\n' | tail -c 300
REMOTE