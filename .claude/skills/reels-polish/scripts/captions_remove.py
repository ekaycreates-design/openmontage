"""Remove burned-in captions (incl. word-by-word karaoke captions) from client footage,
even over patterned clothing, without blurring the fabric.

1. detect caption PAGES: time range + union box of letter-sized white (and optional accent-hue)
   strokes inside the caption band. Captions change word by word, so every frame is scanned.
2. per page: stroke mask = strokes seen in >=3 frames of the page (covers faded "upcoming" words),
   plus strokes of the next page at the same spot; dilated over the drop shadow.
3. fill A: the same frame shifted by a per-page offset chosen by masked template matching
   (the fabric pattern lines up) -> keeps texture.  fill B: Telea inpaint -> smooth skin.
   Per pixel: A where its local colour matches B (same material), else B. Constant offset per page
   = no flicker.
Run restore_object.py afterwards if a mic / logo / product sat under the captions.

usage:
  captions_remove.py in.mp4 out.mp4 --band X0 Y0 X1 Y1 [--accent-hue 100 165] [--stills DIR --frames a,b,c]
  (band in fractions of the frame, e.g. --band 0.14 0.65 0.95 0.83)
"""
import argparse, json, os
import cv2, numpy as np
from _common import probe, read_frames, writer

ap = argparse.ArgumentParser(); ap.add_argument("inp"); ap.add_argument("out")
ap.add_argument("--band", nargs=4, type=float, required=True, help="caption zone x0 y0 x1 y1 (fractions)")
ap.add_argument("--accent-hue", nargs=2, type=int, default=None, help="OpenCV hue range of coloured highlight words (0-180)")
ap.add_argument("--white-min", type=int, default=195, help="min channel value for white text")
ap.add_argument("--stills"); ap.add_argument("--frames", default="")
a = ap.parse_args()
W, H, FPS, _, _ = probe(a.inp); s = W / 720.0
frames = read_frames(a.inp)
X0, Y0, X1, Y1 = int(a.band[0] * W), int(a.band[1] * H), int(a.band[2] * W), int(a.band[3] * H)
k = lambda v: max(1, int(round(v * s)))

def strokes(f, x0, y0, x1, y1):
    reg = f[y0:y1, x0:x1]
    b, g, r = [reg[..., c].astype(np.int16) for c in range(3)]
    mn, mx = np.minimum(np.minimum(b, g), r), np.maximum(np.maximum(b, g), r)
    m = (mn > a.white_min) & ((mx - mn) < 60)
    if a.accent_hue:
        hsv = cv2.cvtColor(reg, cv2.COLOR_BGR2HSV)
        m |= (hsv[..., 0] >= a.accent_hue[0]) & (hsv[..., 0] <= a.accent_hue[1]) & (hsv[..., 1] > 60) & (hsv[..., 2] > 20) & (hsv[..., 2] < 220)
    m = (m * 255).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
    big = [j for j in range(1, n) if st[j][4] >= 14 * s * s and st[j][3] >= 6 * s]
    keep = np.zeros_like(m)
    if big: keep[np.isin(lab, big)] = 255
    keep |= m & cv2.dilate(keep, np.ones((k(13), k(13)), np.uint8))      # dots, accents next to letters
    return keep

# ---- 1. pages
boxes = []
for f in frames:
    m = cv2.morphologyEx(strokes(f, X0, Y0, X1, Y1), cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k(25), k(9))))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
    rs = [st[j][:4] for j in range(1, n) if st[j][2] >= 30 * s and 10 * s <= st[j][3] <= 90 * s]
    boxes.append([int(min(r[0] for r in rs) + X0), int(min(r[1] for r in rs) + Y0), int(max(r[0] + r[2] for r in rs) + X0), int(max(r[1] + r[3] for r in rs) + Y0)] if rs else None)
pages, cur = [], None
ov = lambda p, q: not (p[2] < q[0] - 40 * s or q[2] < p[0] - 40 * s or p[3] < q[1] - 20 * s or q[3] < p[1] - 20 * s)
for i, bb in enumerate(boxes):
    if bb is None:
        if cur and i - cur["end"] > 3: pages.append(cur); cur = None
        continue
    if cur and ov(cur["box"], bb) and i - cur["end"] <= 3:
        cur["end"] = i; cur["box"] = [min(cur["box"][0], bb[0]), min(cur["box"][1], bb[1]), max(cur["box"][2], bb[2]), max(cur["box"][3], bb[3])]
    else:
        if cur: pages.append(cur)
        cur = {"start": i, "end": i, "box": list(bb)}
if cur: pages.append(cur)
pages = [p for p in pages if p["end"] - p["start"] >= 4 and p["box"][2] - p["box"][0] >= 50 * s]
for p, q in zip(pages, pages[1:]):                       # faded upcoming words appear before the first spoken word
    if q["start"] - p["end"] < 45: q["start"] = p["end"] + 1
for p in pages:
    x0, y0, x1, y1 = p["box"]
    p["rect"] = [max(0, int(x0 - 16 * s)), max(0, int(y0 - 12 * s)), min(W, int(x1 + 16 * s)), min(H, int(y1 + 16 * s))]
print(f"{len(pages)} caption pages:", [(round(p['start'] / FPS, 2), round(p['end'] / FPS, 2)) for p in pages])

# ---- 2. masks + 3. offsets
for p in pages:
    x0, y0, x1, y1 = p["rect"]; cnt = np.zeros((H, W), np.uint16)
    for i in range(p["start"], p["end"] + 1):
        cnt[y0:y1, x0:x1] += strokes(frames[i], x0, y0, x1, y1) > 0
    p["mask"] = cv2.dilate(((cnt >= 3) * 255).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k(11), k(11))))
for p in pages:
    x0, y0, x1, y1 = p["rect"]
    for q in pages:
        if 0 < q["start"] - p["end"] < 60:
            r = np.zeros((H, W), np.uint8); r[y0:y1, x0:x1] = 255; p["mask"] |= q["mask"] & r
def offset(p):
    x0, y0, x1, y1 = p["rect"]; R = k(14)
    rx0, ry0, rx1, ry1 = max(0, x0 - R), max(0, y0 - R), min(W, x1 + R), min(H, y1 + R)
    tm = np.ones((ry1 - ry0, rx1 - rx0), np.float32); tm[y0 - ry0:y1 - ry0, x0 - rx0:x1 - rx0] = 0
    DY, DX = k(230), k(14); acc = None
    sy0, sy1, sx0, sx1 = max(0, ry0 - DY), min(H, ry1 + DY), max(0, rx0 - DX), min(W, rx1 + DX)
    for i in np.linspace(p["start"], p["end"], 6).astype(int):
        f = frames[i].astype(np.float32)
        res = cv2.matchTemplate(f[sy0:sy1, sx0:sx1], f[ry0:ry1, rx0:rx1], cv2.TM_SQDIFF, mask=np.dstack([tm] * 3))
        acc = res if acc is None else acc + res
    yy, xx = np.mgrid[0:acc.shape[0], 0:acc.shape[1]]; dy = sy0 + yy - ry0; dx = sx0 + xx - rx0
    acc = np.where(np.abs(dy) < (y1 - y0) + 6, np.inf, acc); j = np.unravel_index(np.argmin(acc), acc.shape)
    return int(dx[j]), int(dy[j])
for p in pages: p["offset"] = offset(p)
json.dump([{kk: v for kk, v in p.items() if kk != "mask"} for p in pages], open(os.path.splitext(a.out)[0] + "_pages.json", "w"), indent=1)

def clean(i):
    g = frames[i].copy()
    for p in pages:
        if not (p["start"] - 2 <= i <= p["end"] + 2) or not p["mask"].any(): continue
        dx, dy = p["offset"]; m = p["mask"]
        A = cv2.warpAffine(g, np.float32([[1, 0, -dx], [0, 1, -dy]]), (W, H), borderMode=cv2.BORDER_REFLECT)
        B = cv2.inpaint(g, m, 5, cv2.INPAINT_TELEA)
        la = cv2.cvtColor(cv2.GaussianBlur(A, (0, 0), 4), cv2.COLOR_BGR2LAB).astype(np.float32)
        lb = cv2.cvtColor(cv2.GaussianBlur(B, (0, 0), 4), cv2.COLOR_BGR2LAB).astype(np.float32)
        useA = np.clip((26 - np.sqrt(((la - lb) ** 2).sum(-1))) / 10, 0, 1)[..., None]
        al = cv2.GaussianBlur(m.astype(np.float32) / 255, (0, 0), 1.5)[..., None]
        g = ((A * useA + B * (1 - useA)) * al + g * (1 - al)).clip(0, 255).astype(np.uint8)
    return g

if a.stills:
    os.makedirs(a.stills, exist_ok=True)
    for i in [int(x) for x in a.frames.split(",") if x]:
        cv2.imwrite(f"{a.stills}/captions_{i:04d}.png", np.hstack([frames[i], clean(i)])[max(0, Y0 - int(60 * s)):Y1 + int(20 * s)])
    raise SystemExit(0)
enc = writer(a.out, W, H, FPS, audio_from=a.inp)
for i in range(len(frames)): enc.stdin.write(clean(i).tobytes())
enc.stdin.close(); enc.wait(); print("->", a.out)
