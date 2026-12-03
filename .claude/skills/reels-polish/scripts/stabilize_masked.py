"""Per-shot stabilisation that tracks the camera ONLY on static scenery.

Off-the-shelf stabilisers (vid.stab, deshake) lock onto whatever moves most - a pour, falling
berries, a hand, the presenter - and then wobble the whole frame. Here, per shot, features are
tracked inside a mask of static parts (jar walls, table, wall corners), the camera path
(x, y, rotation, scale) is smoothed with a Gaussian and corrected with the smallest zoom that hides
the borders. Smoothing never crosses a cut. Shots that are already steady can be skipped.

usage: stabilize_masked.py in.mp4 shots.json config.json out.mp4
  shots.json  : from scan_shots.py
  config.json : {"default": {"static": [[0,0,1,0.12],[0,0.88,1,1]], "sigma": 9},
                 "0": {"static": [[0,0.46,0.19,1],[0.74,0.46,1,1]], "sigma": 10},
                 "5": {"skip": true}}
                 static rects are fractions of the frame; sigma in frames (bigger = steadier, less life)
Prints shake (px, high-frequency part of the static-region motion) before/after per shot.
"""
import argparse, json
import cv2, numpy as np
from _common import probe, read_frames, writer, rects_mask, camera_path, hf_jitter

ap = argparse.ArgumentParser(); ap.add_argument("inp"); ap.add_argument("shots"); ap.add_argument("config"); ap.add_argument("out")
ap.add_argument("--max-zoom", type=float, default=1.12)
a = ap.parse_args()
W, H, FPS, _, _ = probe(a.inp); frames = read_frames(a.inp)
shots = json.load(open(a.shots)); shots = shots["shots"] if isinstance(shots, dict) else shots
cfg = json.load(open(a.config)); SW, SH = 540, int(round(540 * H / W))
def gsmooth(x, s):
    k = int(3 * s) * 2 + 1; g = np.exp(-0.5 * ((np.arange(k) - k // 2) / s) ** 2); g /= g.sum()
    return np.convolve(np.pad(x, k // 2, mode="edge"), g, mode="valid")
small = [cv2.cvtColor(cv2.resize(f, (SW, SH), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY) for f in frames]
enc = writer(a.out, W, H, FPS, audio_from=a.inp, crf=10); sc = W / SW; report = []
for k, s in enumerate(shots):
    c = {**cfg.get("default", {}), **cfg.get(str(k), {})}
    seg = list(range(s["first"], s["last"] + 1)); mask = rects_mask(SW, SH, c.get("static", [[0, 0, 1, 1]]))
    path = camera_path([small[i] for i in seg], mask)
    corr = np.zeros_like(path) if c.get("skip") else np.stack([gsmooth(path[:, j], c.get("sigma", 9)) for j in range(4)], 1) - path
    need = 1.0
    for d in corr:
        rot, shr = abs(d[2]), max(0.0, 1 - np.exp(d[3]))
        need = max(need, 1 + 2 * abs(d[0]) * sc / W + rot * 1.2 + shr * 1.2, 1 + 2 * abs(d[1]) * sc / H + rot * 0.7 + shr * 1.2)
    zoom = min(a.max_zoom, need + 0.004) if not c.get("skip") else 1.0
    out_small = []
    for j, i in enumerate(seg):
        dx, dy, da, dl = corr[j]
        M = cv2.getRotationMatrix2D((W / 2, H / 2), np.degrees(da), np.exp(dl) * zoom); M[0, 2] += dx * sc; M[1, 2] += dy * sc
        o = cv2.warpAffine(frames[i], M, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
        enc.stdin.write(o.tobytes()); out_small.append(cv2.cvtColor(cv2.resize(o, (SW, SH), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY))
    before = hf_jitter(path[:, :2] * sc); after = hf_jitter(camera_path(out_small, mask)[:, :2] * sc)
    report.append({"shot": k, "start": s["start"], "zoom": round(zoom, 3), "skip": bool(c.get("skip")),
                   "shake_before_px": [round(float(x), 2) for x in before], "shake_after_px": [round(float(x), 2) for x in after]})
    print(report[-1])
enc.stdin.close(); enc.wait()
json.dump(report, open(a.out.rsplit(".", 1)[0] + "_stab.json", "w"), indent=1); print("->", a.out)
