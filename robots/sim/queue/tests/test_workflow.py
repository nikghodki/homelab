"""SimJob with stub activities in Temporal's time-skipping test server (skipped if it can't start)."""
import asyncio
import uuid

import pytest
from temporalio import activity
from temporalio.client import WorkflowFailureError
from temporalio.worker import Worker

from simq.workflows import EvalResult, JobResult, JobSpec, SimJob, TrainResult

calls: list[str] = []


def stubs(exit_code: int, run_id: str | None, value: float):
    @activity.defn(name="train")
    async def train(spec: JobSpec) -> TrainResult:
        calls.append("train")
        return TrainResult(job="sim-x-1", exit_code=exit_code, run_id=run_id, log="/tmp/x.log")

    @activity.defn(name="evaluate")
    async def evaluate(spec: JobSpec, rid: str) -> EvalResult:
        calls.append("evaluate")
        ok = spec.min_reward is None or value >= spec.min_reward
        return EvalResult("m", value, ok, "stub")

    @activity.defn(name="register")
    async def register(spec: JobSpec, rid: str) -> str:
        calls.append("register")
        return "3"

    @activity.defn(name="export")
    async def export(spec: JobSpec, version: str) -> None:
        calls.append("export")

    return [train, evaluate, register, export]


async def run_case(spec: JobSpec, exit_code=0, run_id="r" * 32, value=12.0) -> JobResult:
    from temporalio.testing import WorkflowEnvironment
    try:
        env = await WorkflowEnvironment.start_time_skipping()
    except Exception as e:  # no test server download possible here
        pytest.skip(f"Temporal test server unavailable: {e}")
    calls.clear()
    async with env:
        async with Worker(env.client, task_queue="t", workflows=[SimJob], activities=stubs(exit_code, run_id, value)):
            return await env.client.execute_workflow(SimJob.run, spec, id=str(uuid.uuid4()), task_queue="t",
                                                     result_type=JobResult)


def test_train_eval_register():
    r = asyncio.run(run_case(JobSpec(service="mujoco", min_reward=10, register_as="go1")))
    assert calls == ["train", "evaluate", "register"] and r.model_version == "3" and r.state == "done"


def test_gate_not_met_skips_register():
    r = asyncio.run(run_case(JobSpec(service="mujoco", min_reward=20, register_as="go1")))
    assert calls == ["train", "evaluate"] and r.model_version is None and "gate not met" in r.state


def test_failed_training_fails_the_workflow():
    with pytest.raises(WorkflowFailureError):
        asyncio.run(run_case(JobSpec(service="isaaclab"), exit_code=3))
    assert calls == ["train"]


def test_unknown_service_is_rejected_before_training():
    with pytest.raises(WorkflowFailureError):
        asyncio.run(run_case(JobSpec(service="gazebo")))
    assert calls == []


def test_export_after_register():
    r = asyncio.run(run_case(JobSpec(service="playground1", min_reward=1, register_as="so101", export=True)))
    assert calls == ["train", "evaluate", "register", "export"] and r.exported


def test_export_needs_playground1_and_register():
    with pytest.raises(WorkflowFailureError):
        asyncio.run(run_case(JobSpec(service="mujoco", register_as="go1", export=True)))
    assert calls == []
