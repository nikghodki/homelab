#!/bin/bash
# Build the six Kips ESP32 sprite packs (committed next to this script under sprites/) from
# the FULL-BODY MiniMax H3 clips. The packs are the board's display layer: 368x448 JPEG loops
# at 10 fps, 52 frames / 5.2 s per state, black background (AMOLED pixels off).
#
# Clips: mascot-fb-<state>.mp4 — generated on dgx-2 (ComfyUI, MiniMax H3, 124 frames / 864x480 /
# 20 steps, ~4.5 min each) by the fullbody-gen batch: same approved creature/style as the first
# chest-up set, with the STYLE block changed to "small plump round body ... short stubby arms and
# little round feet" + "Full-body framing: the entire creature visible from head to toe". They are
# NOT committed here (3 MB of mp4); keep them in a clips dir and point this script at it:
#   ./build-sprites.sh /path/to/clips        (default: ./clips)
# Usage: ./build-sprites.sh [clips-dir] [state ...]   (default states: all six)
#
# Framing per clip: union content bbox over sampled frames (every 6th, luma > 12) + 28 px margin,
# widened to the panel's 368:448 aspect, clamped to the frame — whole creature, head to toe.
# NOTE: ffmpeg crop= takes w:h:x:y (a first version of this script printed x:w:y:h and produced
# black frames — do not "fix" the order back).
set -euo pipefail
cd "$(dirname "$0")"
CLIPS_DIR="${1:-clips}"
if [ $# -gt 1 ]; then shift; STATES="$*"; else STATES="idle happy sleeping talking listening thinking"; fi
mkdir -p sprites
for s in $STATES; do
  clip="$CLIPS_DIR/mascot-fb-$s.mp4"
  if [ ! -f "$clip" ]; then echo "SKIP $s (no $clip)"; continue; fi
  # union bbox over sampled frames (threshold >12 luma)
  read -r minx miny maxx maxy <<<"$(python3 - "$clip" <<'EOF'
import subprocess, sys, tempfile, os
from PIL import Image
clip = sys.argv[1]
minx, miny, maxx, maxy = 10**9, 10**9, -1, -1
with tempfile.TemporaryDirectory() as td:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", clip, "-vf", r"select=not(mod(n\,6))",
                    "-vsync", "0", f"{td}/f_%03d.png"], check=True)
    for f in sorted(os.listdir(td)):
        im = Image.open(f"{td}/{f}").convert("L")
        w, h = im.size
        px = im.load()
        for y in range(0, h, 4):
            for x in range(0, w, 4):
                if px[x, y] > 12:
                    minx = min(minx, x); maxx = max(maxx, x)
                    miny = min(miny, y); maxy = max(maxy, y)
print(minx, miny, maxx, maxy)
EOF
)"
  # margin + widen to panel aspect (368/448), clamped; print ffmpeg crop= order w:h:x:y
  python3 - "$minx" "$miny" "$maxx" "$maxy" <<'EOF' > /tmp/kips-crop.txt
import sys
minx, miny, maxx, maxy = map(int, sys.argv[1:5])
W, H = 864, 480
AR = 368 / 448
m = 28
minx, miny, maxx, maxy = minx - m, miny - m, maxx + m, maxy + m
bw, bh = maxx - minx, maxy - miny
if bw / bh < AR:                      # too narrow -> widen
    nw = int(bh * AR); minx -= (nw - bw) // 2; bw = nw
else:                                  # too wide -> heighten
    nh = int(bw / AR); miny -= (nh - bh) // 2; bh = nh
minx = max(0, minx); miny = max(0, miny)
maxx = min(W, minx + bw); maxy = min(H, miny + bh)
minx = max(0, min(W - bw, maxx - bw)); miny = max(0, min(H - bh, maxy - bh))
print(f"{maxx-minx}:{maxy-miny}:{minx}:{miny}")
EOF
  crop=$(cat /tmp/kips-crop.txt)
  rm -rf "sprites/$s"; mkdir -p "sprites/$s"
  ffmpeg -y -v error -i "$clip" -vf "crop=$crop,fps=10,scale=368:448:flags=lanczos" \
    -qmin 5 -qmax 8 "sprites/$s/frame_%03d.jpg"
  echo "$s: crop=$crop frames=$(ls sprites/$s | wc -l | tr -d ' ') size=$(du -sh sprites/$s | cut -f1)"
done
echo "SPRITES_DONE total=$(du -sh sprites | cut -f1)"