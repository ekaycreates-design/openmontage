"""Put a real object (lavalier mic, small logo, product edge) back after caption removal / inpainting.

Caption removal paints over everything under the text, including the mic clipped on the shirt.
Per frame: find the object in the RAW frame (dark, low-saturation, compact blob inside --region;
convex hull so caption strokes crossing it stay inside), take the raw pixels (keeps LEDs, shape),
inpaint only the white caption strokes that lie on the object - using the object's own colour,
never the surrounding shirt - and composite over the cleaned frame with a soft edge.
If the object is not found in a frame (motion blur), the previous frame's mask is reused.

usage: restore_object.py raw.mp4 cleaned.mp4 out.mp4 --region X0 Y0 X1 Y1 [--frames-range A B]
       [--smax 95 --vmax 165 --area 500 9000] [--stills DIR --frames a,b,c]
"""
import argparse, os
import cv2, numpy as np
from _common import probe, writer

ap = argparse.ArgumentParser(); ap.add_argument("raw"); ap.add_argument("clean"); ap.add_argument("out")
ap.add_argument("--region", nargs=4, type=float, required=True, help="search zone x0 y0 x1 y1 (fractions)")
ap.add_argument("--frames-range", nargs=2, type=int, default=None, help="only these frames (inclusive)")
ap.add_argument("--smax", type=int, default=95); ap.add_argument("--vmax", type=int, default=165)
ap.add_argument("--area", nargs=2, type=int, default=[500, 9000], help="blob area range in px at 720 wide")
ap.add_argument("--stills"); ap.add_argument("--frames", default="")
a = ap.parse_args()
W, H, FPS, _, _ = probe(a.raw); s = W / 720.0
X0, Y0, X1, Y1 = int(a.region[0] * W), int(a.region[1] * H), int(a.region[2] * W), int(a.region[3] * H)

def find(f, smax, vmax):
    hsv = cv2.cvtColor(f[Y0:Y1, X0:X1], cv2.COLOR_BGR2HSV)
    m = (((hsv[..., 1] < smax) & (hsv[..., 2] < vmax)) * 255).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8); best, bs = None, 0
    for j in range(1, n):
        x, y, w, h, ar = st[j]
        if not (a.area[0] * s * s <= ar <= a.area[1] * s * s) or w > 140 * s or h > 170 * s: continue
        sc = ar * (ar / float(w * h)) * (255 - float(hsv[..., 2][lab == j].mean()))
        if sc > bs: best, bs = j, sc
    if best is None: return None
    cnts, _ = cv2.findContours((lab == best).astype(np.uint8) * 255, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    hm = np.zeros((Y1 - Y0, X1 - X0), np.uint8); cv2.fillConvexPoly(hm, cv2.convexHull(max(cnts, key=cv2.contourArea)), 255)
    full = np.zeros((H, W), np.uint8); full[Y0:Y1, X0:X1] = cv2.dilate(hm, np.ones((5, 5), np.uint8)); return full

last = {"m": None}
def fix(raw, clean):
    m = find(raw, a.smax, a.vmax)
    if m is None: m = find(raw, a.smax + 25, a.vmax + 25)          # motion-blurred, greyer
    if m is None: m = last["m"]
    if m is None: return clean
    last["m"] = m
    b, g, r = [raw[..., c].astype(np.int16) for c in range(3)]
    mn, mx = np.minimum(np.minimum(b, g), r), np.maximum(np.maximum(b, g), r)
    text = cv2.dilate((((mn > 175) & ((mx - mn) < 60)) * 255).astype(np.uint8) & m, np.ones((5, 5), np.uint8))
    src = raw
    if text.any():
        body = (m > 0) & (text == 0); tmp = raw.copy()
        tmp[m == 0] = np.median(raw[body], axis=0).astype(np.uint8) if body.any() else 30
        src = cv2.inpaint(tmp, text, 5, cv2.INPAINT_TELEA)
    al = cv2.GaussianBlur(m.astype(np.float32) / 255, (0, 0), 1.5)[..., None]
    return (src * al + clean * (1 - al)).astype(np.uint8)

rc, cc = cv2.VideoCapture(a.raw), cv2.VideoCapture(a.clean)
want = {int(x) for x in a.frames.split(",") if x}
enc = None if a.stills else writer(a.out, W, H, FPS, audio_from=a.clean)
if a.stills: os.makedirs(a.stills, exist_ok=True)
i = 0
while True:
    ok1, raw = rc.read(); ok2, clean = cc.read()
    if not (ok1 and ok2): break
    out = clean
    if a.frames_range is None or a.frames_range[0] <= i <= a.frames_range[1]:
        out = fix(raw, clean)
    if a.stills:
        if i in want: cv2.imwrite(f"{a.stills}/restore_{i:04d}.png", np.hstack([raw, clean, out])[max(0, Y0 - 40):Y1])
    else:
        enc.stdin.write(out.tobytes())
    i += 1
if enc: enc.stdin.close(); enc.wait(); print("->", a.out)
