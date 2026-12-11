"""The worker on dgx-2 (systemd unit simq-worker; runbooks/sim-queue.md). One activity at a time: one job at a time."""
from __future__ import annotations

import asyncio
import logging
import signal
from datetime import timedelta

from temporalio.worker import Worker

from simq.activities import evaluate, export, register, train
from simq.config import TASK_QUEUE, connect
from simq.workflows import SimJob


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    client = await connect()
    worker = Worker(client, task_queue=TASK_QUEUE, workflows=[SimJob], activities=[train, evaluate, register, export],
                    max_concurrent_activities=1, graceful_shutdown_timeout=timedelta(seconds=5))
    # systemd stop: shut down, which cancels a running train activity, which stops its container (docker stop).
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, lambda: asyncio.ensure_future(worker.shutdown()))
    logging.info("simq worker on task queue %s, namespace %s", TASK_QUEUE, client.namespace)
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
