#!/usr/bin/env bash
# bootstrap-argocd.sh — install Argo CD on an empty k3s cluster and hand the
# cluster over to Git. Mirrors runbooks/argocd.md "Bootstrap", generalized for
# a fresh fleet:
#
#   1. the argocd namespace
#   2. your SOPS age key as secret argocd/sops-age (the repo-server needs it
#      to decrypt cluster/ with KSOPS)
#   3. the repo credential secret (only needed for a private repo)
#   4. Argo CD itself, via the Helm chart, with the repo's own values
#   5. cluster/bootstrap/apps/root.yaml, with repoURL rewritten to REPO_URL
#   6. drop Helm's ownership record, so Argo CD owns the release
#
# Run on the first k3s server, from a checkout of this repo, with kubectl and
# helm installed and KUBECONFIG pointing at your cluster.
#
# Usage:
#   REPO_URL=https://github.com/YOU/homelab.git ./tools/bootstrap-argocd.sh
#
# Optional environment:
#   REPO_URL       (required) git URL of your repo
#   REPO_TOKEN     PAT, for a private repo over HTTPS (fed via stdin, not argv)
#   REPO_SSH_KEY   path to a deploy key, for a private repo over SSH
#   AGE_KEY_FILE   your age private key (default ~/.config/sops/age/keys.txt)
#   CHART_VERSION  argo-cd chart version (keep in sync with
#                  cluster/bootstrap/apps/argocd.yaml)
#
# Idempotent: safe to re-run (namespace and secrets are applied, Helm uses
# upgrade --install).
set -euo pipefail

REPO_URL="${REPO_URL:?REPO_URL is required: the git URL of your repo, e.g. https://github.com/you/homelab.git}"
CHART_VERSION="${CHART_VERSION:-10.18.0}"
AGE_KEY_FILE="${AGE_KEY_FILE:-$HOME/.config/sops/age/keys.txt}"
REPO_NAME="$(basename "$REPO_URL" .git)"
NAMESPACE="argocd"

command -v kubectl >/dev/null || { echo "kubectl not found" >&2; exit 1; }
command -v helm >/dev/null || { echo "helm not found (https://helm.sh/docs/intro/install/)" >&2; exit 1; }
[ -f "$AGE_KEY_FILE" ] || {
  echo "age key not found at $AGE_KEY_FILE" >&2
  echo "generate one with: age-keygen -o $AGE_KEY_FILE   (see examples/sops.yaml)" >&2
  exit 1
}
[ -f cluster/bootstrap/apps/root.yaml ] || { echo "run this from the repo root" >&2; exit 1; }
kubectl cluster-info >/dev/null 2>&1 || { echo "kubectl cannot reach a cluster (KUBECONFIG?)" >&2; exit 1; }

echo "==> namespace $NAMESPACE"
kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f -

echo "==> SOPS age key (secret $NAMESPACE/sops-age)"
kubectl -n "$NAMESPACE" create secret generic sops-age \
  --from-file=keys.txt="$AGE_KEY_FILE" \
  --dry-run=client -o yaml | kubectl apply -f -

echo "==> repo credential ($REPO_NAME)"
if [ -n "${REPO_TOKEN:-}" ]; then
  # The token goes in through stdin (a heredoc), never through argv.
  kubectl -n "$NAMESPACE" apply -f - <<EOF
apiVersion: v1
kind: Secret
metadata:
  name: repo-$REPO_NAME
  namespace: $NAMESPACE
  labels:
    argocd.argoproj.io/secret-type: repository
type: Opaque
stringData:
  type: git
  name: $REPO_NAME
  url: $REPO_URL
  password: $REPO_TOKEN
EOF
elif [ -n "${REPO_SSH_KEY:-}" ]; then
  kubectl -n "$NAMESPACE" create secret generic "repo-$REPO_NAME" \
    --from-literal=type=git \
    --from-literal=name="$REPO_NAME" \
    --from-literal=url="$REPO_URL" \
    --from-file=sshPrivateKey="$REPO_SSH_KEY" \
    --dry-run=client -o yaml | kubectl apply -f -
else
  echo "    no REPO_TOKEN/REPO_SSH_KEY set: assuming a public repo"
  echo "    (fine with SOPS-encrypted secrets; set one of them for a private repo)"
fi

echo "==> Argo CD (helm chart argo-cd $CHART_VERSION, repo values)"
helm repo add argo https://argoproj.github.io/argo-helm >/dev/null 2>&1 || true
helm upgrade --install argocd argo/argo-cd \
  --repo https://argoproj.github.io/argo-helm \
  --version "$CHART_VERSION" \
  -n "$NAMESPACE" \
  -f cluster/platform/argocd/values.yaml \
  --wait

echo "==> root app (repoURL -> $REPO_URL)"
sed "s|repoURL: .*|repoURL: $REPO_URL|" cluster/bootstrap/apps/root.yaml | kubectl apply -f -

echo "==> handing the release over to Git (dropping Helm's ownership record)"
kubectl -n "$NAMESPACE" delete secret -l owner=helm,name=argocd --ignore-not-found

cat <<EOF

Done. Watch the apps come up:

    kubectl get applications -n $NAMESPACE -w

Expect everything Synced/Healthy within a few minutes (Argo CD polls every
2 minutes plus jitter). First-run hiccups are usually the age key (KSOPS
decryption) or a missing repo credential — the runbook covers both:
runbooks/argocd.md. Next: QUICKSTART.md step 7 (models).
EOF