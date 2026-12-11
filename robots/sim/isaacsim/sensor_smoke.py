"""Isaac Sim RTX sensor smoke test, headless (plan P6.3; runbooks/simulation.md).

Builds a small scene without downloading any assets (dome light, ground, three cubes), renders it with an RTX camera
(RGB and depth) and an RTX LiDAR (Example_Rotary), and writes to OUT_DIR (default /out):

- camera_rgb.png, camera_depth.npy: one camera frame, 640x480;
- lidar_points.npy: the first non-empty LiDAR scan as an Nx3 float32 array (world frame, metres);
- summary.json: frame counts, image statistics, point count and timings.

Exit code 0 only when the camera frame is not blank, the depth has finite values and the LiDAR returned points, so a
broken driver, EGL or RTX setup fails the check instead of writing black images. Run with the image's python.sh:
  sudo docker compose -f /opt/homelab/isaacsim/compose.yaml --profile isaacsim run --rm smoke
"""

import json
import os
import sys
import time
import traceback

from isaacsim import SimulationApp

t_start = time.monotonic()
simulation_app = SimulationApp({"headless": True, "width": 640, "height": 480})
t_app = time.monotonic() - t_start


def _fail(exc_type, exc, tb):
    # Kit logs an uncaught exception and then shuts down with status 0; make it fail the check.
    traceback.print_exception(exc_type, exc, tb)
    sys.stderr.flush()
    os._exit(1)


sys.excepthook = _fail

import isaacsim.core.experimental.utils.app as app_utils  # noqa: E402
import numpy as np  # noqa: E402
import omni.replicator.core as rep  # noqa: E402
import omni.usd  # noqa: E402
from isaacsim.core.experimental.objects import Cube, DomeLight  # noqa: E402
from isaacsim.sensors.experimental.rtx import (  # noqa: E402
    CameraSensor,
    Lidar,
    LidarSensor,
    RtxCamera,
    parse_generic_model_output_data,
)
from PIL import Image  # noqa: E402

OUT_DIR = os.environ.get("OUT_DIR", "/out")
# The first run compiles RTX shaders (minutes); later runs use the cache volume.
TIMEOUT_S = float(os.environ.get("SMOKE_TIMEOUT_S", "600"))
os.makedirs(OUT_DIR, exist_ok=True)

omni.usd.get_context().new_stage()
DomeLight("/World/DomeLight").set_intensities(1000)
Cube("/World/ground", positions=np.array([0.0, 0.0, -0.05]), scales=np.array([40.0, 40.0, 0.1]))
for name, pos in (("front", (5.0, 0.0, 1.0)), ("left", (0.0, 5.0, 1.0)), ("right", (0.0, -5.0, 1.0))):
    Cube(f"/World/cube_{name}", positions=np.array(pos), scales=np.array([2.0, 2.0, 2.0]))



def look_at(eye, target):
    """wxyz quaternion for a USD camera (looks along -Z, image up +Y) at eye looking at target, world up +Z."""
    f = np.asarray(target, float) - np.asarray(eye, float)
    z = -f / np.linalg.norm(f)
    x = np.cross([0.0, 0.0, 1.0], z)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    m = np.column_stack((x, y, z))
    w = np.sqrt(max(0.0, 1.0 + m.trace())) / 2.0
    return np.array([w, (m[2, 1] - m[1, 2]) / (4 * w), (m[0, 2] - m[2, 0]) / (4 * w), (m[1, 0] - m[0, 1]) / (4 * w)])


# Camera behind the LiDAR, looking at the front cube and the ground in front of it.
eye = (-14.0, -9.0, 6.0)
cam = RtxCamera("/World/camera", tick_rate=30.0, translations=np.array(eye),
                orientations=look_at(eye, (5.0, 0.0, 0.5)))
camera = CameraSensor(cam, resolution=(480, 640), annotators=["rgb", "distance_to_image_plane"])

lidar = Lidar.create(
    "/World/lidar",
    config="Example_Rotary",
    translations=np.array([0.0, 0.0, 1.0]),
    attributes={
        "omni:sensor:Core:elementsCoordsType": "CARTESIAN",
        "omni:sensor:Core:outputFrameOfReference": "WORLD",
    },
)
lidar_sensor = LidarSensor(lidar, annotators=[])


class LidarCapture(rep.Writer):
    """Keeps the first LiDAR scan that has points."""

    def __init__(self):
        self.data_structure = "renderProduct"
        self.annotators = [rep.annotators.get("GenericModelOutput")]
        self.points = None

    def write(self, data):
        if self.points is not None:
            return
        for rp in data.get("renderProducts", {}).values():
            raw = rp.get("GenericModelOutput")
            if isinstance(raw, dict):
                raw = raw.get("data")
            gmo = parse_generic_model_output_data(raw)
            if gmo.numElements > 0:
                self.points = np.ascontiguousarray(np.column_stack((gmo.x, gmo.y, gmo.z)), dtype=np.float32)
                return


rep.WriterRegistry.register(LidarCapture)
capture = lidar_sensor.attach_writer("LidarCapture")

app_utils.play()
t_sim = time.monotonic()
rgb = depth = None
frames = 0
while simulation_app.is_running() and time.monotonic() - t_sim < TIMEOUT_S:
    simulation_app.update()
    frames += 1
    if rgb is None:
        data, _ = camera.get_data("rgb")
        # The first frames are black while the renderer warms up; keep the first frame that has content.
        if data is not None and float(data.numpy()[..., :3].std()) > 1.0:
            rgb = data.numpy()[..., :3].astype(np.uint8)
            d, _ = camera.get_data("distance_to_image_plane")
            depth = None if d is None else d.numpy().astype(np.float32)
    if rgb is not None and capture.points is not None:
        break
    if frames % 200 == 0:
        print(f"isaacsim-smoke: frame {frames}, {time.monotonic() - t_sim:.0f} s, camera={rgb is not None}, "
              f"lidar={capture.points is not None}", flush=True)
t_sim = time.monotonic() - t_sim
app_utils.stop()

summary = {"frames": frames, "app_start_s": round(t_app, 1), "sensor_s": round(t_sim, 1)}
ok = True
if rgb is not None:
    Image.fromarray(rgb).save(os.path.join(OUT_DIR, "camera_rgb.png"))
    summary["camera"] = {"shape": list(rgb.shape), "mean": round(float(rgb.mean()), 1),
                         "std": round(float(rgb.std()), 1)}
else:
    ok = False
    summary["camera"] = None
if depth is not None and np.isfinite(depth).any():
    np.save(os.path.join(OUT_DIR, "camera_depth.npy"), depth)
    finite = depth[np.isfinite(depth)]
    summary["depth_m"] = {"min": round(float(finite.min()), 2), "max": round(float(finite.max()), 2)}
else:
    ok = False
    summary["depth_m"] = None
if capture.points is not None:
    np.save(os.path.join(OUT_DIR, "lidar_points.npy"), capture.points)
    r = np.linalg.norm(capture.points - np.array([0.0, 0.0, 1.0], dtype=np.float32), axis=1)
    summary["lidar"] = {"points": int(capture.points.shape[0]), "range_m_median": round(float(np.median(r)), 2)}
else:
    ok = False
    summary["lidar"] = None
summary["ok"] = ok
print("isaacsim-smoke: " + json.dumps(summary), flush=True)
with open(os.path.join(OUT_DIR, "summary.json"), "w") as f:
    json.dump(summary, f, indent=2)

# SimulationApp.close() ends the process with status 0 whatever happened, so exit here with the check's result.
os._exit(0 if ok else 1)
