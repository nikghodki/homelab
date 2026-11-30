"""The SimJob activities, run by the worker on dgx-2 (runbooks/sim-queue.md)."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import urllib.error
import urllib.request

from temporalio import activity
from temporalio.exceptions import ApplicationError

from simq.config import SERVICES, settings
from simq.workflows import EvalResult, JobSpec, TrainResult

POLL_S = 30
RUN_ID = re.compile(r"mlflow: run ([0-9a-f]{32}) in experiment")
JOB_LINE = re.compile(r"^job (\S+), log (\S+), samples")


def mem_available_gib(meminfo: str = "/proc/meminfo") -> float:
    with open(meminfo) as f:
        for line in f:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 1048576
    raise RuntimeError("no MemAvailable in " + meminfo)


def run_id_from_log(text: str) -> str | None:
    found = RUN_ID.findall(text)
    return found[-1] if found else None


def _tail(path: str) -> str:
    """The job log's last line (progress for the heartbeat)."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 2000))
            lines = f.read().decode(errors="replace").splitlines()
    except OSError:
        return ""
    return lines[-1][:200] if lines else ""


@activity.defn(name="train")
async def train(spec: JobSpec) -> TrainResult:
    """Wait until MemAvailable >= reserve + the job's footprint, then run it through robots/sim/measure.sh."""
    s = settings()
    need = s.reserve_gib + spec.needs_gib
    while (avail := mem_available_gib()) < need:
        activity.heartbeat(f"waiting: MemAvailable {avail:.1f} GiB, need {need:.1f}")
        await asyncio.sleep(POLL_S)  # cancellation (simq cancel) ends the wait here

    os.makedirs(s.log_dir, exist_ok=True)
    env = {**os.environ, "SIM_LOG_DIR": s.log_dir, "SIM_MLFLOW_ENV": s.mlflow_env,
           "SIM_MIN_AVAIL_GIB": os.environ.get("SIMQ_WATCHDOG_GIB", "8")}
    measure = os.path.join(s.sim_repo, "robots", "sim", "measure.sh")
    proc = await asyncio.create_subprocess_exec(measure, spec.service, *spec.args, env=env,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    first = (await proc.stdout.readline()).decode().strip()
    m = JOB_LINE.match(first)
    if not m:
        await proc.wait()
        raise ApplicationError(f"measure.sh didn't start the job: {first!r}", non_retryable=True)
    job, log = m.group(1), m.group(2)
    activity.heartbeat(f"started {job} at MemAvailable {avail:.1f} GiB")
    try:
        while True:
            try:
                await asyncio.wait_for(asyncio.shield(proc.wait()), POLL_S)
                break
            except asyncio.TimeoutError:
                activity.heartbeat(f"{job}: {_tail(log)}")
    except asyncio.CancelledError:
        stop = await asyncio.create_subprocess_exec("docker", "stop", "-t", "10", job)
        await stop.wait()
        await proc.wait()
        raise
    rest = (await proc.stdout.read()).decode()
    with open(log, errors="replace") as f:
        run_id = run_id_from_log(f.read())
    activity.logger.info("%s exit %s, run %s; %s", job, proc.returncode, run_id, rest.strip()[-200:])
    return TrainResult(job=job, exit_code=proc.returncode, run_id=run_id, log=log)


def _mlflow():
    """(base URL, Authorization header) from the MLflow client env file (playbooks/ml.yml writes it)."""
    env = {}
    with open(settings().mlflow_env) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k] = v
    auth = base64.b64encode(f"{env.get('MLFLOW_TRACKING_USERNAME', '')}:"
                            f"{env.get('MLFLOW_TRACKING_PASSWORD', '')}".encode()).decode()
    uri = env["MLFLOW_TRACKING_URI"].rstrip("/")
    if not uri.startswith(("http://", "https://")):
        raise ApplicationError(f"MLFLOW_TRACKING_URI must be http(s), not {uri.split(':', 1)[0]}", non_retryable=True)
    return uri, "Basic " + auth


def _call(method: str, path: str, body: dict | None = None) -> dict:
    uri, auth = _mlflow()
    req = urllib.request.Request(uri + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": auth, "Content-Type": "application/json"})
    # The base URL is the root-owned MLflow client settings', checked to be http(s) in _mlflow().
    with urllib.request.urlopen(req, timeout=30) as r:  # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
        out = r.read()
        return json.loads(out) if out else {}


def judge(metric: str, value: float | None, min_reward: float | None) -> EvalResult:
    if min_reward is None:
        return EvalResult(metric, value, True, "no gate")
    if value is None:
        return EvalResult(metric, None, False, f"the run has no {metric}")
    ok = value >= min_reward
    return EvalResult(metric, value, ok, f"{metric} {value:.3f} {'>=' if ok else '<'} {min_reward}")


@activity.defn(name="evaluate")
async def evaluate(spec: JobSpec, run_id: str) -> EvalResult:
    """The run's last value of the service's reward metric against spec.min_reward."""
    metric = SERVICES[spec.service]["metric"]
    run = await asyncio.to_thread(_call, "GET", f"/api/2.0/mlflow/runs/get?run_id={run_id}")
    values = {m["key"]: m["value"] for m in run["run"]["data"].get("metrics", [])}
    result = judge(metric, values.get(metric), spec.min_reward)
    await asyncio.to_thread(_call, "POST", "/api/2.0/mlflow/runs/set-tag",
                            {"run_id": run_id, "key": "simq.eval", "value": result.reason})
    return result


@activity.defn(name="export")
async def export(spec: JobSpec, version: str) -> None:
    """ONNX export of the new model version (robots/sim/export, compose service policy-export)."""
    s = settings()
    compose = os.path.join(s.sim_repo, "hosts", "stacks", "sim", "compose.yaml")
    proc = await asyncio.create_subprocess_exec(
        "docker", "compose", "-f", compose, "--profile", "jobs", "run", "--rm", "policy-export",
        "--model", spec.register_as, "--version", str(version),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    out = (await proc.communicate())[0].decode(errors="replace")
    if proc.returncode != 0:
        raise ApplicationError(f"export exited {proc.returncode}: {out.strip()[-500:]}")
    activity.logger.info("%s", next((l for l in out.splitlines() if l.startswith("export: ")), "export done"))


@activity.defn(name="register")
async def register(spec: JobSpec, run_id: str) -> str:
    """Register the run's policy/checkpoint artifact as a new version of spec.register_as; returns the version."""
    name = spec.register_as
    try:
        await asyncio.to_thread(_call, "POST", "/api/2.0/mlflow/registered-models/create", {"name": name})
    except urllib.error.HTTPError as e:
        if "RESOURCE_ALREADY_EXISTS" not in e.read().decode(errors="replace"):
            raise
    source = f"runs:/{run_id}/{SERVICES[spec.service]['artifact']}"
    out = await asyncio.to_thread(_call, "POST", "/api/2.0/mlflow/model-versions/create", {
        "name": name, "source": source, "run_id": run_id,
        "tags": [{"key": "sim.service", "value": spec.service}, {"key": "sim.args", "value": " ".join(spec.args)}],
    })
    return out["model_version"]["version"]
