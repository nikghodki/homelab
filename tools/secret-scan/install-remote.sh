#!/usr/bin/env bash
# Install the secret-scanning commit gate on a remote Linux box over SSH.
# Copies this folder to the box and runs install.sh there (same steps, same
# self-verification as a local install). Usage, from any machine with this
# repo and ssh access to the target:
#
#   tools/secret-scan/install-remote.sh <ssh-target>
#   e.g. tools/secret-scan/install-remote.sh nikjetson@192.168.86.211
#
# Runbook: runbooks/secret-scan.md.
set -euo pipefail

HOST="${1:?Usage: $0 <ssh-target>}"
SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "==> staging secret-scan folder for $HOST"
scp -q -r "$SRC_DIR" "$HOST:/tmp/secret-scan-install"
ssh "$HOST" 'bash /tmp/secret-scan-install/install.sh; rc=$?; rm -rf /tmp/secret-scan-install; exit $rc'
echo "==> done: $HOST"