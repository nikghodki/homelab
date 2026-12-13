#!/usr/bin/env bash
# dgxmm-default.sh — list, set and check the fleet default model (the LiteLLM model name "default").
#
# The fleet default is the deployment that owns the LiteLLM alias "default" — the name every fleet consumer
# (DefenseClaw, Hermes, cisco-aibom, Open WebUI, ops-agent) and every coding tool calls. When that deployment
# is removed or renamed, requests for "default" fail at the gateway until a new one is set; DGXMM raises an
# insight and this script is how you answer it.
#
# Usage (run on dgx-1 as the DGXMM user):
#   tools/dgxmm-default.sh list                 # who owns "default" now + the candidates, largest context first
#   tools/dgxmm-default.sh set <deployment>     # move the alias to a deployment (prompts to confirm)
#   tools/dgxmm-default.sh check                # exit 1 (and say why) when no deployment owns "default"
#
# Talks to the running DGXMM app over its admin unix socket (no password), like set-default-model.sh.
set -euo pipefail

DGDATA="${DGXMM_DATA:-/home/nikghodki-dgx/workspace/dgx-model-manager/data}"
SOCK="${DGXMM_SOCK:-$DGDATA/run/admin.sock}"
API="http://localhost/dgxmm/api"

# --- mint an admin session: run python inside the dgxmm container, print to stdout ---
CREDS=$(docker exec -i dgxmm python - << 'PY'
import sys
sys.path.insert(0, "/app")
from dgxmm.db import Database
from dgxmm.auth.sessions import create_session
token, csrf = create_session(Database("sqlite+pysqlite:////app/data/dgxmm.sqlite3"), 1, "dgxmm-default", 600)
print(token)
print(csrf)
PY
)
TOKEN=$(printf '%s\n' "$CREDS" | sed -n 1p)
CSRF=$(printf '%s\n' "$CREDS" | sed -n 2p)
if [[ -z "$TOKEN" || -z "$CSRF" ]]; then
  echo "error: could not mint a dgxmm admin session" >&2
  exit 1
fi
H=(-H "Cookie: dgxmm_session=$TOKEN" -H "X-CSRF-Token: $CSRF" -H "Content-Type: application/json")

get() { curl -s --max-time 15 --unix-socket "$SOCK" "${H[@]}" "$API/default-model"; }

# "id name state mode context_window" per line, from the JSON on stdin (unused by the subcommands; kept for
# piping into other tools)
fmt() {
  python3 -c '
import sys, json
j = json.load(sys.stdin)
rows = j.get("candidates", [])
if j.get("owner"):
    rows = [j["owner"]] + rows
for c in rows:
    w = c.get("context_window")
    print(c["id"], c["name"], c.get("state") or "?", c.get("mode") or "?", w if w else "-")
'
}

case "${1:-list}" in
  list)
    J=$(get)
    if ! printf '%s' "$J" | python3 -c 'import sys,json; json.load(sys.stdin)' 2>/dev/null; then
      echo "error: dgxmm API refused the admin session ($J)" >&2
      exit 1
    fi
    printf '%s' "$J" | python3 -c '
import sys, json
j = json.load(sys.stdin)
o = j.get("owner")
if o:
    print("fleet default: {}  (deployment {}, {}, {}, context {})".format(
        o["name"], o["id"], o.get("state") or "?", o.get("mode") or "?", o.get("context_window") or "-"))
else:
    print("fleet default: MISSING - no deployment owns the model name \"default\"")
print()
print("candidates (largest context first):")
for c in j.get("candidates", []):
    w = c.get("context_window") or "-"
    mark = "  <- current default" if o and c["id"] == o["id"] else ""
    print("  {:>4}  {:<32} {:<9} {:<10} context {}{}".format(
        c["id"], c["name"], c.get("state") or "?", c.get("mode") or "?", w, mark))
'
    printf '%s' "$J" | python3 -c 'import sys,json; sys.exit(0 if json.load(sys.stdin).get("owner") else 1)' || {
      echo >&2
      echo "No default is set. Fix it with:  $0 set <deployment-name>" >&2
      exit 1
    }
    ;;
  set)
    TARGET="${2:-}"
    [[ -n "$TARGET" ]] || { echo "usage: $0 set <deployment-name|id>" >&2; exit 2; }
    J=$(get)
    ID=$(printf '%s' "$J" | python3 -c "
import sys, json
j = json.load(sys.stdin)
t = '$TARGET'
for c in j.get('candidates', []) + ([j['owner']] if j.get('owner') else []):
    if str(c['id']) == t or c['name'] == t:
        print(c['id']); break
")
    [[ -n "$ID" ]] || { echo "error: no deployment named or numbered '$TARGET' (see: $0 list)" >&2; exit 1; }
    NAME=$(printf '%s' "$J" | python3 -c "
import sys, json
j = json.load(sys.stdin)
for c in j.get('candidates', []) + ([j['owner']] if j.get('owner') else []):
    if str(c['id']) == '$ID': print(c['name']); break
")
    if [[ ! -t 0 ]]; then
      echo "error: 'set' needs a terminal to confirm on (run it interactively, or use the DGXMM UI / API)" >&2
      exit 2
    fi
    printf 'Set the fleet default ("default") to deployment %s (%s)? [y/N] ' "$ID" "$NAME" >/dev/tty
    IFS= read -r answer </dev/tty
    case "$answer" in y|Y|yes|YES) ;; *) echo "aborted"; exit 0 ;; esac
    R=$(curl -s --max-time 20 --unix-socket "$SOCK" -X POST "${H[@]}" \
      -d "{\"deployment_id\": $ID}" "$API/default-model")
    printf '%s' "$R" | python3 -c '
import sys, json
j = json.load(sys.stdin)
if "detail" in j:
    d = j["detail"]
    print("error:", d.get("message", d) if isinstance(d, dict) else d)
    sys.exit(1)
o = j.get("owner") or {}
print("done: the fleet default is now {} (deployment {}).".format(o.get("name"), o.get("id")))
if j.get("cleared"):
    print("  cleared \"default\" from {}.".format(j["cleared"]))
print("LiteLLM picks it up within a minute; consumers calling \"default\" follow automatically.")
'
    ;;
  check)
    J=$(get)
    printf '%s' "$J" | python3 -c '
import sys, json
j = json.load(sys.stdin)
o = j.get("owner")
if o:
    print("ok: the fleet default is {} (deployment {})".format(o["name"], o["id"]))
    sys.exit(0)
print("MISSING: no deployment owns the model name \"default\" - consumers calling it fail at the gateway.", file=sys.stderr)
print("Fix: dgxmm-default.sh list, then dgxmm-default.sh set <name>", file=sys.stderr)
sys.exit(1)
'
    ;;
  -h|--help|help)
    sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'
    ;;
  *)
    echo "usage: $0 list|set <deployment>|check" >&2
    exit 2
    ;;
esac