"""Remove a burned-in static overlay (sticker, badge, watermark) that sits over BACKGROUND.

The overlay is static on screen while the handheld camera drifts. For each overlay frame the last
clean frame before it (--ref) is aligned to the current frame (phase correlation on --align-band,
background only) and copied into the overlay mask. The mask is found automatically: pixels inside
--region that consistently differ from the aligned clean frame -> convex hull + margin (so the pale
outer ring of a sticker is included). Person pixels (optional --matte-dir PNG mattes, white=person)
are never overwritten.

usage: overlay_remove.py in.mp4 out.mp4 --region X0 Y0 X1 Y1 --span FIRST LAST --ref CLEAN_FRAME
       [--align-band Y0 Y1] [--matte-dir DIR] [--margin 35] [--stills DIR --frames a,b]
"""
import argparse, glob, os
import cv2, numpy as np
from _common import probe, read_frames, writer

ap = argparse.ArgumentParser(); ap.add_argument("inp"); ap.add_argument("out")
ap.add_argument("--region", nargs=4, type=float, required=True, help="where the overlay is: x0 y0 x1 y1 (fractions)")
ap.add_argument("--span", nargs=2, type=int, required=True, help="first and last frame showing the overlay")
ap.add_argument("--ref", type=int, required=True, help="a clean frame shortly before the overlay appears")
ap.add_argument("--align-band", nargs=2, type=float, default=[0.0, 0.12], help="background rows used for alignment (fractions)")
ap.add_argument("--matte-dir"); ap.add_argument("--margin", type=int, default=35)
ap.add_argument("--stills"); ap.add_argument("--frames", default="")
a = ap.parse_args()
W, H, FPS, _, _ = probe(a.inp); frames = read_frames(a.inp)
X0, Y0, X1, Y1 = int(a.region[0] * W), int(a.region[1] * H), int(a.region[2] * W), int(a.region[3] * H)
B0, B1 = int(a.align_band[0] * H), int(a.align_band[1] * H)
ref = frames[a.ref].astype(np.float32)
win = cv2.createHanningWindow((W, B1 - B0), cv2.CV_32F)
def shift(cur):
    g0 = cv2.cvtColor(ref.astype(np.uint8), cv2.COLOR_BGR2GRAY)[B0:B1].astype(np.float32)
    g1 = cv2.cvtColor(cur, cv2.COLOR_BGR2GRAY)[B0:B1].astype(np.float32)
    (dx, dy), _ = cv2.phaseCorrelate(g0, g1, win); return dx, dy
def aligned(cur):
    dx, dy = shift(cur); return cv2.warpAffine(ref, np.float32([[1, 0, dx], [0, 1, dy]]), (W, H), borderMode=cv2.BORDER_REFLECT)
f0, f1 = a.span
sample = list(range(f0 + (f1 - f0) // 4, f1 - (f1 - f0) // 4 + 1, 3)) or [f0]
acc = np.zeros((H, W), np.float32)
for i in sample:
    acc += (np.abs(frames[i].astype(np.float32) - aligned(frames[i])).max(-1) > 30)
m = ((acc >= 0.6 * len(sample)) * 255).astype(np.uint8)
zone = np.zeros_like(m); zone[Y0:Y1, X0:X1] = 255; m &= zone
m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((21, 21), np.uint8))
cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
if not cnts: raise SystemExit("overlay not found: check --region/--span/--ref")
mask = np.zeros_like(m); cv2.fillConvexPoly(mask, cv2.convexHull(max(cnts, key=cv2.contourArea)), 255)
mask = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (a.margin, a.margin)))
soft = cv2.GaussianBlur(mask.astype(np.float32) / 255, (0, 0), 6)
ys, xs = np.where(mask > 0); print("overlay mask bbox", xs.min(), ys.min(), xs.max(), ys.max())
mattes = sorted(glob.glob(os.path.join(a.matte_dir, "*.png"))) if a.matte_dir else []
def clean(i):
    f = frames[i]
    if not (f0 - 1 <= i <= f1 + 2): return f
    al = soft.copy()
    if mattes:
        person = cv2.resize(cv2.imread(mattes[min(i, len(mattes) - 1)], 0), (W, H)).astype(np.float32) / 255
        al *= 1 - np.clip(person * 1.5, 0, 1)
    return (aligned(f) * al[..., None] + f.astype(np.float32) * (1 - al[..., None])).clip(0, 255).astype(np.uint8)
if a.stills:
    os.makedirs(a.stills, exist_ok=True)
    for i in [int(x) for x in a.frames.split(",") if x]:
        cv2.imwrite(f"{a.stills}/overlay_{i:04d}.png", np.hstack([frames[i], clean(i)])[max(0, Y0 - 20):Y1 + 20, :])
    raise SystemExit(0)
enc = writer(a.out, W, H, FPS, audio_from=a.inp)
for i in range(len(frames)): enc.stdin.write(clean(i).tobytes())
enc.stdin.close(); enc.wait(); print("->", a.out)
