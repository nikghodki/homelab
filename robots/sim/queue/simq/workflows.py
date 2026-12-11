"""SimJob: wait for memory and train (one activity), evaluate, register (plan P6.6; runbooks/sim-queue.md).

The worker runs one activity at a time, so jobs train one after another in the order their memory wait started; a
job's memory check and its start are the same activity, so no other job can start in between.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError

with workflow.unsafe.imports_passed_through():
    from simq.config import SERVICES


@dataclass
class JobSpec:
    service: str                                    # a compose service of hosts/stacks/sim: mujoco, isaaclab, playground1
    args: list[str] = field(default_factory=list)   # the service's arguments; none = its default command
    needs_gib: float = 6.0                          # the job's memory footprint (cgroup + GPU), for the start check
    min_reward: float | None = None                 # evaluation gate on the service's reward metric; None = no gate
    register_as: str | None = None                  # MLflow registered model name; None = don't register
    max_hours: float = 6.0                          # wall-clock limit for training, memory wait included
    export: bool = False                            # after registering: ONNX export for the Jetson (playground1 only)


@dataclass
class TrainResult:
    job: str                 # the container name (sim-<service>-<epoch>)
    exit_code: int
    run_id: str | None       # the MLflow run the job logged, if any
    log: str


@dataclass
class EvalResult:
    metric: str
    value: float | None
    passed: bool
    reason: str


@dataclass
class JobResult:
    train: TrainResult
    evaluation: EvalResult | None = None
    model_version: str | None = None
    exported: bool = False
    state: str = "done"


@workflow.defn
class SimJob:
    def __init__(self) -> None:
        self._phase = "queued"

    @workflow.query
    def phase(self) -> str:
        return self._phase

    @workflow.run
    async def run(self, spec: JobSpec) -> JobResult:
        if spec.service not in SERVICES:
            raise ApplicationError(f"unknown service {spec.service!r}; one of {sorted(SERVICES)}", non_retryable=True)
        if spec.export and (spec.service != "playground1" or not spec.register_as):
            raise ApplicationError("export needs service playground1 and --register", non_retryable=True)
        once = RetryPolicy(maximum_attempts=1)

        self._phase = "train"  # waits for memory, then runs; `simq show` adds the activity's last heartbeat
        train: TrainResult = await workflow.execute_activity(
            "train", spec, result_type=TrainResult,
            start_to_close_timeout=timedelta(hours=spec.max_hours), heartbeat_timeout=timedelta(minutes=2),
            retry_policy=once)
        if train.exit_code != 0:
            raise ApplicationError(f"training exited {train.exit_code} (log {train.log})", non_retryable=True)
        result = JobResult(train=train)
        if not train.run_id:
            self._phase = result.state = "done, no MLflow run to evaluate"
            return result

        self._phase = "evaluating"
        result.evaluation = await workflow.execute_activity(
            "evaluate", args=[spec, train.run_id], result_type=EvalResult,
            start_to_close_timeout=timedelta(minutes=5), retry_policy=RetryPolicy(maximum_attempts=3))
        if not result.evaluation.passed:
            self._phase = result.state = "done, evaluation gate not met"
            return result

        if spec.register_as:
            self._phase = "registering"
            result.model_version = await workflow.execute_activity(
                "register", args=[spec, train.run_id], result_type=str,
                start_to_close_timeout=timedelta(minutes=5), retry_policy=RetryPolicy(maximum_attempts=3))
            if spec.export:
                self._phase = "exporting"
                await workflow.execute_activity(
                    "export", args=[spec, result.model_version], start_to_close_timeout=timedelta(minutes=20),
                    retry_policy=RetryPolicy(maximum_attempts=2))
                result.exported = True
        self._phase = result.state = "done"
        return result
