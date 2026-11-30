"""Settings, from the environment (the systemd unit's EnvironmentFile, /etc/homelab/simq/simq.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass

NAMESPACE = "sim"
TASK_QUEUE = "sim-dgx-2"

# What the evaluation reads and what gets registered, per compose service of hosts/stacks/sim.
# MuJoCo Playground (train_ppo.py) logs eval/episode_reward at every evaluation and the final policy under policy/;
# Isaac Lab (isaaclab/train_mlflow.py) logs final/mean_reward and the last checkpoint under checkpoint/.
SERVICES = {
    "mujoco": {"metric": "eval/episode_reward", "artifact": "policy"},
    "isaaclab": {"metric": "final/mean_reward", "artifact": "checkpoint"},
    # MuJoCo Playground 1.x (robots/sim/playground1/train_mlflow.py): final/mean_reward, the last checkpoint.
    "playground1": {"metric": "final/mean_reward", "artifact": "checkpoint"},
}


@dataclass(frozen=True)
class Settings:
    temporal_address: str
    tls_ca: str
    tls_cert: str
    tls_key: str
    sim_repo: str          # a copy of hosts/stacks/sim and robots/sim (the playbook keeps it current)
    log_dir: str
    reserve_gib: float     # what dgx-2's services keep (plan P2.7); a job starts only above reserve + its footprint
    mlflow_env: str


def settings() -> Settings:
    e = os.environ.get
    return Settings(
        temporal_address=e("SIMQ_TEMPORAL_ADDRESS", "192.168.86.36:7233"),
        tls_ca=e("SIMQ_TLS_CA", "/etc/homelab/simq/ca.crt"),
        tls_cert=e("SIMQ_TLS_CERT", "/etc/homelab/simq/sim-worker.crt"),
        tls_key=e("SIMQ_TLS_KEY", "/etc/homelab/simq/sim-worker.key"),
        sim_repo=e("SIMQ_SIM_REPO", "/srv/simq/repo"),
        log_dir=e("SIMQ_LOG_DIR", "/srv/simq/logs"),
        reserve_gib=float(e("SIMQ_RESERVE_GIB", "18")),
        mlflow_env=e("SIM_MLFLOW_ENV", "/etc/homelab/mlflow-client.env"),
    )


async def connect(s: Settings | None = None):
    """A Temporal client for namespace `sim` with the worker's mTLS certificate (runbooks/temporal.md)."""
    from temporalio.client import Client, TLSConfig

    s = s or settings()
    with open(s.tls_ca, "rb") as ca, open(s.tls_cert, "rb") as crt, open(s.tls_key, "rb") as key:
        tls = TLSConfig(server_root_ca_cert=ca.read(), domain="temporal", client_cert=crt.read(),
                        client_private_key=key.read())
    return await Client.connect(s.temporal_address, namespace=NAMESPACE, tls=tls)
