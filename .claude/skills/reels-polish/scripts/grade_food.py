""""Food-porn" grade that keeps the edit: rich, warm, glossy food; muted background; filmic tone.

Per frame, parameters per shot (shots.json from scan_shots.py):
  * white balance in LAB (pull green/mint casts out, a touch warmer)
  * filmic S-curve with deep (not crushed) blacks, soft highlight roll-off, optional dehaze
  * clarity: midtone-weighted local contrast (berry skins, seeds, foam) - keep it low on faces
  * hue-selective chroma: BOOST the hero food hues, MUTE + neutralise background hues, protect skin
  * split tone: warm highlights, cool/plum shadows (choose shadow tint complementary to the food)
  * highlight bloom (gloss), vignette, fine sharpening, fine film grain (dithers banding in
    defocused areas - always keep some grain after denoise)

usage: grade_food.py in.mp4 out.mp4 --shots shots.json [--config grade.json] [--stills DIR --frames a,b]
grade.json (all keys optional; defaults = the blueberry-smoothie look):
  {"base": {"contrast": 1.25, "clarity": 0.62, ...},
   "boost": [{"hue": 290, "width": 45, "sat": 1.75, "lum": [0, 0.55], "deepen": 0.12}],
   "mute":  [{"hue": 150, "width": 55, "sat": 0.42, "neutral": [2.0, 1.0], "darken": 0.06}],
   "shots": {"3": {"denoise": 5, "clarity": 0.45}}}
Hues are LAB hue angles in degrees: ~30 red/tomato/wine, ~70 orange/bread/skin, ~95 yellow,
~150 green (leaves, mint walls), ~250 blue, ~290 blue-violet (blueberries), ~320 lavender/purple.
"""
import argparse, json, os
import cv2, numpy as np
from _common import probe, writer

DEFAULT = {
    "base": dict(wb_a=2.2, wb_b=4.0, exposure=1.03, contrast=1.25, curve_mix=0.85, lift=0.008, dehaze=0.0, clarity=0.62,
                 gen_sat=1.18, skin_sat=1.03, split=1.0, split_hi=[0.8, 3.0], split_sh=[2.2, -2.5], bloom=0.16, vignette=0.32,
                 sharpen=0.35, grain=4.0, denoise=0),
    "boost": [{"hue": 290, "width": 45, "sat": 1.75, "lum": [0.0, 0.55], "deepen": 0.12},
              {"hue": 320, "width": 40, "sat": 1.55, "lum": [0.35, 1.0], "deepen": 0.0}],
    "mute": [{"hue": 150, "width": 55, "sat": 0.42, "neutral": [2.0, 1.0], "darken": 0.06}],
    "shots": {},
}
ap = argparse.ArgumentParser(); ap.add_argument("inp"); ap.add_argument("out"); ap.add_argument("--shots", required=True)
ap.add_argument("--config"); ap.add_argument("--stills"); ap.add_argument("--frames", default="")
a = ap.parse_args()
cfg = json.loads(json.dumps(DEFAULT))
if a.config:
    user = json.load(open(a.config))
    cfg["base"].update(user.get("base", {}))
    for k in ("boost", "mute", "shots"):
        if k in user: cfg[k] = user[k]
shots = json.load(open(a.shots)); shots = shots["shots"] if isinstance(shots, dict) else shots
W, H, FPS, _, _ = probe(a.inp)
yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
R = np.sqrt(((xx - W / 2) / (W * 0.62)) ** 2 + ((yy - H * 0.48) / (H * 0.62)) ** 2)
seed = [7]

def params(i):
    k = next((n for n, s in enumerate(shots) if s["first"] <= i <= s["last"]), 0)
    p = dict(cfg["base"]); p.update(cfg["shots"].get(str(k), {})); return p

def scurve(x, c):
    x = np.clip(x, 0, 1); f = lambda v: 1 / (1 + np.exp(-(v - 0.45) * 7.0 * c))
    return (f(x) - f(0.0)) / (f(1.0) - f(0.0))

def grade(bgr, p):
    if p["denoise"]: bgr = cv2.fastNlMeansDenoisingColored(bgr, None, p["denoise"], p["denoise"], 5, 15)
    lab = cv2.cvtColor(np.clip(bgr.astype(np.float32) / 255 * p["exposure"], 0, 1), cv2.COLOR_BGR2LAB)
    L, A, B = lab[..., 0] / 100, lab[..., 1] + p["wb_a"], lab[..., 2] + p["wb_b"]
    if p["dehaze"]: L = np.clip((L - p["dehaze"]) / (1 - p["dehaze"]), 0, 1)
    Ls = p["lift"] + (1 - p["lift"]) * (p["curve_mix"] * scurve(L, 0.85 * p["contrast"]) + (1 - p["curve_mix"]) * L)
    Ls = np.clip(Ls + p["clarity"] * (Ls - cv2.GaussianBlur(Ls, (0, 0), 14)) * np.clip(1 - np.abs(Ls - 0.5) * 1.6, 0.15, 1), 0, 1)
    C = np.sqrt(A * A + B * B) + 1e-6; h = np.degrees(np.arctan2(B, A)) % 360
    band = lambda c, w: np.clip(1 - np.abs(((h - c + 180) % 360) - 180) / w, 0, 1)
    gain = np.full_like(Ls, p["gen_sat"]); deep = np.zeros_like(Ls); A2s, B2s = np.zeros_like(Ls), np.zeros_like(Ls)
    for b in cfg["boost"]:
        lo, hi = b.get("lum", [0, 1])
        wgt = band(b["hue"], b["width"]) * np.clip(np.minimum((Ls - lo) / 0.2 + 1, (hi - Ls) / 0.2 + 1), 0, 1)
        gain += (b["sat"] - p["gen_sat"]) * wgt; deep += b.get("deepen", 0) * wgt
    for m in cfg["mute"]:
        wgt = band(m["hue"], m["width"]); gain = gain * (1 - wgt) + m["sat"] * wgt
        A2s += m.get("neutral", [0, 0])[0] * wgt; B2s += m.get("neutral", [0, 0])[1] * wgt
        deep += m.get("darken", 0) * wgt * np.clip((C - 4) / 8, 0, 1)
    skin = band(55, 25) * np.clip((C - 8) / 10, 0, 1); gain = gain * (1 - 0.7 * skin) + p["skin_sat"] * 0.7 * skin
    hiw, shw = np.clip((Ls - 0.6) / 0.35, 0, 1), np.clip((0.35 - Ls) / 0.3, 0, 1)
    A2 = A * gain + A2s + p["split"] * (p["split_hi"][0] * hiw + p["split_sh"][0] * shw)
    B2 = B * gain + B2s + p["split"] * (p["split_hi"][1] * hiw + p["split_sh"][1] * shw)
    Ls = Ls * (1 - deep)
    out = np.clip(cv2.cvtColor(np.dstack([Ls * 100, A2, B2]).astype(np.float32), cv2.COLOR_LAB2BGR), 0, 1)
    lum = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)
    out = 1 - (1 - out) * (1 - p["bloom"] * cv2.GaussianBlur(np.clip((lum - 0.7) / 0.3, 0, 1)[..., None] * out, (0, 0), 26 * W / 1080))
    out = out * np.clip(1 - p["vignette"] * np.clip(R - 0.45, 0, None) ** 1.6, 0.7, 1)[..., None]
    out = (np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8)
    out = cv2.addWeighted(out, 1 + p["sharpen"], cv2.GaussianBlur(out, (0, 0), 1.0), -p["sharpen"], 0).astype(np.float32)
    rng = np.random.default_rng(seed[0]); seed[0] += 1
    n = cv2.GaussianBlur(rng.normal(0, 1, (H, W)).astype(np.float32), (0, 0), 0.7)
    l2 = cv2.cvtColor(out.astype(np.uint8), cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
    return np.clip(out + (n * p["grain"] * (0.6 + 3.2 * l2 * (1 - l2)) / 1.4)[..., None], 0, 255).astype(np.uint8)

want = {int(x) for x in a.frames.split(",") if x}
enc = None if a.stills else writer(a.out, W, H, FPS, audio_from=a.inp, crf=10)
if a.stills: os.makedirs(a.stills, exist_ok=True)
cap = cv2.VideoCapture(a.inp); i = 0
while True:
    ok, f = cap.read()
    if not ok: break
    if a.stills:
        if i in want: cv2.imwrite(f"{a.stills}/grade_{i:04d}.png", np.hstack([f, grade(f, params(i))]))
    else:
        enc.stdin.write(grade(f, params(i)).tobytes())
    i += 1
if enc: enc.stdin.close(); enc.wait(); print("->", a.out)
