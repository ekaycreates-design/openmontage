"""Partial freezes: a layer (person cutout, sticker, mask) that stops while the footage under it keeps moving.
qa_check.py only sees whole-frame freezes; this compares motion in the final against motion in the source footage
on the same timeline, in a region (default: the face/upper body), and flags runs of >= 3 frames where the final
moves much less than the source, plus the jump frame that usually follows.
usage: layer_freeze_check.py final.mp4 source_on_same_timeline.mp4 --spans 0-3.7 9.7-11.6 [--roi x0 y0 x1 y1]"""
import argparse, cv2, numpy as np
ap = argparse.ArgumentParser(); ap.add_argument("final"); ap.add_argument("source"); ap.add_argument("--spans", nargs="+", required=True)
ap.add_argument("--roi", nargs=4, type=int, default=[300, 500, 800, 1300]); a = ap.parse_args()
def motion(path, t0, t1):
    cap = cv2.VideoCapture(path); fps = cap.get(cv2.CAP_PROP_FPS); cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(t0 * fps)))
    x0, y0, x1, y1 = a.roi; prev = None; out = []
    for i in range(int(round(t0 * fps)), int(round(t1 * fps))):
        ok, f = cap.read()
        if not ok: break
        g = cv2.cvtColor(cv2.resize(f, (1080, 1920))[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype(np.float32)
        out.append((i / fps, np.abs(g - prev).mean() if prev is not None else None)); prev = g
    return out[1:]
bad = []
for sp in a.spans:
    t0, t1 = map(float, sp.split("-")); mf = motion(a.final, t0, t1); ms = motion(a.source, t0, t1); run = []
    for (t, df), (_, ds) in zip(mf, ms):
        frozen = ds > 1.0 and df < 0.55 * ds
        if frozen: run.append(t)
        else:
            if len(run) >= 3: bad.append((run[0], run[-1]))
            run = []
        if ds > 0 and df > 3 * ds + 4: print(f"jump at {t:.3f}s (final {df:.1f} vs source {ds:.1f})")
    if len(run) >= 3: bad.append((run[0], run[-1]))
for s, e in bad: print(f"LAYER FREEZE {s:.3f}-{e:.3f}s: final barely moves while the source does")
print("OK - no partial freezes" if not bad else "FIX NEEDED")
