# The policy shadow runner on the Jetson (plan P6.8; runbooks/sim2real.md). Build context: robots/.
# ROS 2 Kilted with rmw_zenoh (the same base as the Jetson's Zenoh router), numpy and PyYAML. TensorRT is not in the
# image: JetPack's libraries and Python bindings are mounted read-only from the host at run time (role policy_runner),
# so the engine and the runtime that built it always match.
FROM ros:kilted-ros-base@sha256:e03695c26eef219f86068a6aa6151fc7ce58b7afd677fc4f82df748dc0acc4a1
# hadolint ignore=DL3008
RUN apt-get update \
 && apt-get install -y --no-install-recommends ros-kilted-rmw-zenoh-cpp python3-numpy python3-yaml \
 && rm -rf /var/lib/apt/lists/*
# The governor's logic only (plain Python); the twist policies' shadow uses it with the robot's limits.
COPY safety/governor/safety_governor/__init__.py safety/governor/safety_governor/core.py /opt/runner/safety_governor/
COPY policy_runner/policy_runner /opt/runner/policy_runner
ENV RMW_IMPLEMENTATION=rmw_zenoh_cpp \
    LD_LIBRARY_PATH=/usr/local/lib/trt \
    PYTHONPATH=/opt/runner:/usr/local/lib/trt/python
USER ubuntu
WORKDIR /home/ubuntu
HEALTHCHECK NONE
ENTRYPOINT ["/ros_entrypoint.sh", "python3", "-m", "policy_runner.node"]
