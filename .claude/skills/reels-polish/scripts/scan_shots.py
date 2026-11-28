"""Scan a clip before editing: cuts, duplicated frames, dissolves, fades and camera shake per shot.

usage: scan_shots.py input.mp4 [--out shots.json] [--cut-thr 25]
Writes shots.json: [{first,last,start,end,jitter_px:[x,y]}...] + a summary of problems to fix:
  dup_frames   -> interpolate (never leave freezes)
  soft_frames  -> source dissolves / defocus: cut around them or cover with an insert
  cuts         -> picture cuts; smoothing (stabilisation, mattes) must never cross them
"""
import argparse, json
import numpy as np
from _common import probe, read_frames, camera_path, hf_jitter
import cv2

ap = argparse.ArgumentParser(); ap.add_argument("video"); ap.add_argument("--out", default="shots.json")
ap.add_argument("--cut-thr", type=float, default=25.0, help="mean abs frame diff (0-255 at 270x480) that counts as a cut")
a = ap.parse_args()
w, h, fps, n, dur = probe(a.video)
small = read_frames(a.video, (270, 480))
diff = [0.0] + [float(np.abs(small[i] - small[i - 1]).mean()) for i in range(1, len(small))]
cuts = [i for i in range(1, len(diff)) if diff[i] > a.cut_thr and diff[i] > 2.5 * max(diff[i - 1], 1.0)]
dups = [i for i in range(1, len(diff)) if diff[i] < 0.15 and i not in cuts]
cap = cv2.VideoCapture(a.video); sharp = []
while True:
    ok, f = cap.read()
    if not ok: break
    g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY); hh, ww = g.shape
    sharp.append(float(cv2.Laplacian(g[hh // 6: 5 * hh // 6, ww // 6: 5 * ww // 6], cv2.CV_64F).var()))
sharp = np.array(sharp); med = float(np.median(sharp))
soft = [i for i in range(len(sharp)) if sharp[i] < 0.45 * med]
luma = [float(f.mean()) for f in small]
bounds = [0] + cuts + [len(small)]
shots = []
for s0, s1 in zip(bounds, bounds[1:]):
    grays = small[s0:s1]
    p = camera_path([cv2.resize(g, (540, 960)) for g in grays], None) if len(grays) > 2 else np.zeros((1, 4))
    jit = hf_jitter(p[:, :2] * (w / 540.0))
    shots.append({"first": s0, "last": s1 - 1, "start": round(s0 / fps, 3), "end": round(s1 / fps, 3),
                  "jitter_px": [round(float(x), 2) for x in jit]})
def runs(idx):
    out = []
    for i in idx:
        if out and i - out[-1][1] <= 1: out[-1][1] = i
        else: out.append([i, i])
    return [[x / fps, y / fps] for x, y in out]
rep = {"video": a.video, "size": [w, h], "fps": round(fps, 3), "frames": len(small), "duration": round(dur, 3),
       "cuts_s": [round(c / fps, 3) for c in cuts], "dup_frames": dups, "soft_spans_s": [[round(x, 2), round(y, 2)] for x, y in runs(soft)],
       "fade_to_black_tail": bool(luma[-1] < 12 and luma[-15] > 40) if len(luma) > 15 else False, "shots": shots}
json.dump(rep, open(a.out, "w"), indent=1)
print(f"{w}x{h} {fps:.3f} fps {len(small)} frames {dur:.2f}s | cuts at {rep['cuts_s']}")
print(f"duplicated frames: {len(dups)} {dups[:20]}{'...' if len(dups) > 20 else ''}")
print(f"soft spans (dissolves/defocus): {rep['soft_spans_s'][:12]}")
for s in shots: print(f"  shot {s['start']:6.2f}-{s['end']:6.2f}s  shake {s['jitter_px']} px")
print("->", a.out)
