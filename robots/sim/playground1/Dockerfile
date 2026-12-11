# MuJoCo Playground 1.x on MuJoCo Warp + PyTorch + RSL-RL, for the DGX Sparks (GB10, linux/arm64). Plan P6.4.
# 1.x is a rewrite with different tasks from 0.2.0 (robots/sim/mujoco, the MJX/JAX locomotion suite): arm manipulation
# (SO-101 and Trossen pick-cube, also from pixels), Cartpole and G1 whole-body motion tracking, plus real-robot drivers
# for the SO-101 and YAM arms. Both images are kept. PyTorch comes from PyTorch's CUDA 13 index (linux-aarch64 wheels);
# the CUDA libraries are pip wheels, so the base needs no CUDA toolkit, only the host driver (580+).
FROM python:3.12.16-slim-trixie@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ARG TORCH_VERSION=2.11.0
ARG PLAYGROUND_VERSION=1.1.0

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONUNBUFFERED=1 \
    MUJOCO_GL=egl

# git: Playground fetches robot assets on first use (done below at build time). libegl1/libgl1: offscreen rendering.
# hadolint ignore=DL3008
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates libegl1 libgl1 libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/*

# pip check: torch's cu13 wheel lists nvidia-cusparselt-cu13, which has no linux-aarch64 build ("not supported on this
# platform"); that one line is expected, anything else fails the build.
RUN pip install --index-url https://download.pytorch.org/whl/cu130 "torch==${TORCH_VERSION}" \
 && pip install "playground[rl]==${PLAYGROUND_VERSION}" "torch==${TORCH_VERSION}" \
 && { pip check || true; } | grep -vx "nvidia-cusparselt-cu13 [0-9.]* is not supported on this platform" > /tmp/pip-check.txt || true \
 && if [ -s /tmp/pip-check.txt ]; then cat /tmp/pip-check.txt; exit 1; fi \
 && pip freeze > /opt/pip-freeze.txt

# Robot assets at build time, so jobs need no egress (plan P6.12): the MuJoCo Menagerie folders the 1.x tasks load, at
# the commit this Playground release pins, where Playground looks first (paths._MENAGERIE_DIR).
RUN set -eu; \
    commit=$(python -c "from mujoco_playground._src.sim import asset; print(asset.DEFAULT_MENAGERIE_COMMIT)"); \
    dir=$(python -c "from mujoco_playground._src import paths; print(paths._MENAGERIE_DIR)"); \
    git clone --filter=blob:none --no-checkout https://github.com/google-deepmind/mujoco_menagerie.git "$dir"; \
    git -C "$dir" sparse-checkout set robotstudio_so101 trossen_wxai unitree_g1 i2rt_yam; \
    git -C "$dir" checkout --quiet "$commit"; \
    rm -rf "$dir/.git"

# MLflow client (plan P6.5): train_mlflow.py logs runs when MLFLOW_TRACKING_URI is set. Its own layer; same pip check.
ARG MLFLOW_VERSION=3.18.0
RUN pip install "mlflow-skinny==${MLFLOW_VERSION}" \
 && { pip check || true; } | grep -vx "nvidia-cusparselt-cu13 [0-9.]* is not supported on this platform" > /tmp/pip-check.txt || true \
 && if [ -s /tmp/pip-check.txt ]; then cat /tmp/pip-check.txt; exit 1; fi \
 && pip freeze > /opt/pip-freeze.txt

COPY train_mlflow.py /opt/sim/train_mlflow.py

RUN useradd --create-home --uid 1000 sim
USER 1000:1000
# Warp's compiled kernels (train.py's default --wp_kernel_cache_dir); a volume in compose keeps them across runs.
RUN mkdir -p /tmp/wp_kernel_cache
WORKDIR /home/sim
HEALTHCHECK NONE
ENTRYPOINT ["python", "/opt/sim/train_mlflow.py"]
