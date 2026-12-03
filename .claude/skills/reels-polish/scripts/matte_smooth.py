"""Stabilise person mattes before a matte-split grade (subject graded one way, background another).

Segmentation mattes flicker on textured backgrounds (wicker chair, foliage) and miss transparent
objects (a wine glass). A split grade then makes the chair "jump" between two looks and the glass
change colour. Fixes:
  * temporal median over +-R frames, never across a cut (shots.json)
  * --force-bg  FIRST LAST X0 Y0 X1 Y1 [SMAX]: low-saturation pixels there are always background (chair)
  * --force-fg  FIRST LAST X0 Y0 X1 Y1: region always graded as subject (hand + glass), eased in/out
usage: matte_smooth.py mattes_dir video.mp4 shots.json out_dir [--radius 3] [--force-bg ...] [--force-fg ...]
(mattes: one grayscale PNG per frame, sorted by name, white = person; any size)
"""
import argparse, glob, os
import cv2, numpy as np
from _common import probe

ap = argparse.ArgumentParser(); ap.add_argument("mattes"); ap.add_argument("video"); ap.add_argument("shots"); ap.add_argument("out")
ap.add_argument("--radius", type=int, default=3)
ap.add_argument("--force-bg", nargs="+", action="append", default=[], type=float)
ap.add_argument("--force-fg", nargs=6, action="append", default=[], type=float)
a = ap.parse_args()
import json
files = sorted(glob.glob(os.path.join(a.mattes, "*.png"))); os.makedirs(a.out, exist_ok=True)
shots = json.load(open(a.shots)); shots = shots["shots"] if isinstance(shots, dict) else shots
cuts = sorted({s["first"] for s in shots}); n = len(files)
cache = {}
def rd(i):
    if i not in cache: cache[i] = cv2.imread(files[i], 0)
    return cache[i]
cap = cv2.VideoCapture(a.video)
for i in range(n):
    ok, fr = cap.read()
    lo = max(c for c in cuts if c <= i); hi = min([c for c in cuts if c > i] + [n]) - 1
    m = np.median(np.stack([rd(j) for j in range(i - a.radius, i + a.radius + 1) if lo <= j <= hi]), axis=0).astype(np.float32)
    mh, mw = m.shape
    for fb in a.force_bg:
        f0, f1, x0, y0, x1, y1 = fb[:6]; smax = fb[6] if len(fb) > 6 else 55
        if ok and f0 <= i <= f1:
            hsv = cv2.cvtColor(cv2.resize(fr, (mw, mh), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV)
            grey = (hsv[..., 1] < smax).astype(np.float32); zone = np.zeros_like(grey)
            zone[int(y0 * mh):int(y1 * mh), int(x0 * mw):int(x1 * mw)] = 1
            m *= 1 - np.clip(cv2.GaussianBlur(grey * zone, (0, 0), 2) * 1.5, 0, 1)
    for f0, f1, x0, y0, x1, y1 in a.force_fg:
        if f0 <= i <= f1:
            ease = min(1.0, (i - f0 + 1) / 6, (f1 - i + 1) / 6)
            z = np.zeros_like(m); z[int(y0 * mh):int(y1 * mh), int(x0 * mw):int(x1 * mw)] = 255
            m = np.maximum(m, cv2.GaussianBlur(z, (0, 0), max(2, mw / 36)) * ease)
    cv2.imwrite(os.path.join(a.out, os.path.basename(files[i])), np.clip(m, 0, 255).astype(np.uint8))
    for j in [k for k in cache if k < i - a.radius - 1]: del cache[j]
print("->", a.out, n, "mattes")
