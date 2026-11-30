"""Download a policy export (robots/sim/export) from MLflow: policy.onnx, reference.npz, manifest.json.

  MLFLOW_TRACKING_URI=... MLFLOW_TRACKING_USERNAME=... MLFLOW_TRACKING_PASSWORD=... \\
    python3 fetch_export.py <model> <version> <out dir>

Standard library only (runs on the Ansible controller). Fails unless policy.onnx matches the manifest's sha256.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import urllib.parse
import urllib.request

FILES = ("manifest.json", "policy.onnx", "reference.npz")


def main(model: str, version: str, out: str) -> int:
    uri = os.environ["MLFLOW_TRACKING_URI"].rstrip("/")
    if not uri.startswith(("http://", "https://")):
        raise SystemExit("MLFLOW_TRACKING_URI must be http(s)")
    auth = base64.b64encode(f"{os.environ['MLFLOW_TRACKING_USERNAME']}:{os.environ['MLFLOW_TRACKING_PASSWORD']}"
                            .encode()).decode()

    def get(path: str) -> bytes:
        req = urllib.request.Request(uri + path, headers={"Authorization": "Basic " + auth})
        with urllib.request.urlopen(req, timeout=60) as r:  # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
            return r.read()

    q = urllib.parse.urlencode({"name": model, "version": version})
    run_id = json.loads(get(f"/api/2.0/mlflow/model-versions/get?{q}"))["model_version"]["run_id"]
    art = json.loads(get(f"/api/2.0/mlflow/runs/get?run_id={run_id}"))["run"]["info"]["artifact_uri"]
    prefix = "mlflow-artifacts:/"
    if not art.startswith(prefix):
        raise SystemExit(f"artifact store {art} isn't served by the tracking server")
    base = f"/api/2.0/mlflow-artifacts/artifacts/{art[len(prefix):].strip('/')}/export/{model}-v{version}"
    os.makedirs(out, exist_ok=True)
    for name in FILES:
        with open(os.path.join(out, name), "wb") as f:
            f.write(get(f"{base}/{name}"))
    manifest = json.load(open(os.path.join(out, "manifest.json")))
    digest = hashlib.sha256(open(os.path.join(out, "policy.onnx"), "rb").read()).hexdigest()
    if digest != manifest["onnx_sha256"]:
        raise SystemExit(f"policy.onnx sha256 {digest} != manifest {manifest['onnx_sha256']}")
    print(json.dumps({"model": model, "version": version, "run_id": run_id, "onnx_sha256": digest}))
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
