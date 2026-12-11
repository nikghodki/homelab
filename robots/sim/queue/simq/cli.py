"""simq: submit, list, show and cancel sim jobs (runbooks/sim-queue.md).

  simq submit mujoco [--needs-gib 6] [--min-reward 10] [--register go1-joystick] [--export] [--wait] -- <service args>
  simq list
  simq show <workflow id>
  simq cancel <workflow id>
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import asdict

from simq.config import SERVICES, TASK_QUEUE, connect
from simq.workflows import JobResult, JobSpec, SimJob


def parse(argv: list[str]) -> argparse.Namespace:
    # Everything after `--` belongs to the service (argparse.REMAINDER would also swallow simq's own options).
    extra: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        argv, extra = argv[:i], argv[i + 1:]
    p = argparse.ArgumentParser(prog="simq", description="The sim job queue on dgx-2 (Temporal namespace sim).")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("submit", help="queue a job; arguments after -- go to the service")
    s.add_argument("service", choices=sorted(SERVICES))
    s.add_argument("--needs-gib", type=float, default=6.0, help="the job's memory footprint (default 6)")
    s.add_argument("--min-reward", type=float, help="evaluation gate on the service's reward metric")
    s.add_argument("--register", dest="register_as", help="MLflow registered model name, if the gate passes")
    s.add_argument("--max-hours", type=float, default=6.0)
    s.add_argument("--export", action="store_true", help="ONNX export for the Jetson after registering (playground1)")
    s.add_argument("--wait", action="store_true", help="wait for the result")
    sub.add_parser("list", help="recent jobs")
    for name in ("show", "cancel"):
        c = sub.add_parser(name)
        c.add_argument("id")
    a = p.parse_args(argv)
    a.args = extra
    return a


async def run(a: argparse.Namespace) -> int:
    client = await connect()
    if a.cmd == "submit":
        spec = JobSpec(service=a.service, args=a.args, needs_gib=a.needs_gib, min_reward=a.min_reward,
                       register_as=a.register_as, max_hours=a.max_hours, export=a.export)
        wid = f"sim-{a.service}-{time.strftime('%Y%m%d-%H%M%S')}"
        h = await client.start_workflow(SimJob.run, spec, id=wid, task_queue=TASK_QUEUE)
        print(wid)
        if a.wait:
            print(json.dumps(asdict(await h.result()), indent=2))
        return 0
    if a.cmd == "list":
        async for w in client.list_workflows("WorkflowType = 'SimJob'", limit=20):  # newest first already
            print(f"{w.id:36} {w.status.name if w.status else '?':12} {w.start_time:%Y-%m-%d %H:%M}")
        return 0
    h = client.get_workflow_handle(a.id)
    if a.cmd == "cancel":
        await h.cancel()
        print(f"cancel requested for {a.id}")
        return 0
    d = await h.describe()
    print(f"{a.id}: {d.status.name if d.status else '?'}")
    if d.status and d.status.name == "RUNNING":
        print("phase:", await h.query(SimJob.phase))
        # The running activity's last heartbeat: "waiting: MemAvailable ..." or the job log's last line.
        for pa in d.raw_description.pending_activities:
            if pa.heartbeat_details.payloads:
                print("progress:", pa.heartbeat_details.payloads[0].data.decode(errors="replace").strip('"')[:200])
    elif d.status and d.status.name == "COMPLETED":
        print(json.dumps(asdict(await h.result(result_type=JobResult)), indent=2))
    return 0


def main() -> None:
    sys.exit(asyncio.run(run(parse(sys.argv[1:]))))


if __name__ == "__main__":
    main()
