"""Pre-delivery QA for a vertical reel. Run it on the FINAL export, then look at the images.

Checks: format (1080x1920, yuv420p, bt709, fps), loudness (-14 LUFS target, peak <= -1 dBFS),
harsh frame jumps (a visible jump/flash = isolated spike in frame difference; cuts are listed
separately), freezes (>= 3 near-identical consecutive frames), and writes:
  contact.png    - 2 frames/s overview of the whole reel
  safezones.png  - sampled frames with the Instagram Stories/Reels UI zones tinted
                   (top 260 px, bottom 400 px, right 170 px of the lower half): nothing readable there
usage: qa_check.py final.mp4 OUT_DIR [--samples 8]
"""
import argparse, json, os, subprocess
import cv2, numpy as np
from _common import probe, loudness

ap = argparse.ArgumentParser(); ap.add_argument("video"); ap.add_argument("out"); ap.add_argument("--samples", type=int, default=8)
a = ap.parse_args(); os.makedirs(a.out, exist_ok=True)
W, H, FPS, N, DUR = probe(a.video)
meta = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,pix_fmt,color_space",
                                  "-of", "json", a.video], capture_output=True, text=True).stdout)["streams"][0]
has_audio = bool(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", a.video],
                                capture_output=True, text=True).stdout.strip())
lufs, peak = loudness(a.video) if has_audio else (None, None)
cap = cv2.VideoCapture(a.video); prev = None; d = []; thumbs = []
while True:
    ok, f = cap.read()
    if not ok: break
    g = cv2.cvtColor(cv2.resize(f, (270, 480), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.float32)
    d.append(0.0 if prev is None else float(np.abs(g - prev).mean())); prev = g
d = np.array(d)
cuts = [i for i in range(1, len(d) - 1) if d[i] > 25 and d[i] > 3 * max(d[i - 1], d[i + 1], 1.0)]
jumps = [i for i in range(1, len(d) - 1) if 8 < d[i] <= 25 and d[i] > 3 * max(d[i - 1], d[i + 1], 1.0)]
static = d < 0.15; freezes = []; run0 = None
for i, s in enumerate(static):
    if s and run0 is None: run0 = i
    if (not s or i == len(static) - 1) and run0 is not None:
        if i - run0 >= 3: freezes.append([round(run0 / FPS, 2), round(i / FPS, 2)])
        run0 = None
issues = []
if (W, H) != (1080, 1920): issues.append(f"size {W}x{H} (want 1080x1920)")
if meta.get("pix_fmt") != "yuv420p": issues.append(f"pix_fmt {meta.get('pix_fmt')}")
if meta.get("color_space") not in ("bt709",): issues.append(f"color_space {meta.get('color_space')} (tag bt709)")
if not has_audio: issues.append("no audio track - reels need sound")
elif lufs is not None and abs(lufs + 14) > 1.0: issues.append(f"loudness {lufs} LUFS (want -14 +-1)")
if peak is not None and peak > -1.0: issues.append(f"peak {peak} dBFS (want <= -1)")
if jumps: issues.append(f"{len(jumps)} isolated frame jumps at {[round(j / FPS, 2) for j in jumps]} s - check: jump cut, flash, matte pop?")
if freezes: issues.append(f"frozen spans {freezes} s - intended holds only (end card), never in talking/action shots")
rep = {"video": a.video, "size": [W, H], "fps": round(FPS, 3), "frames": N, "duration": round(DUR, 3), **meta, "lufs": lufs, "peak_dbfs": peak,
       "cuts_s": [round(c / FPS, 2) for c in cuts], "max_frame_change": round(float(d.max()), 1), "issues": issues}
json.dump(rep, open(os.path.join(a.out, "qa_report.json"), "w"), indent=1)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", a.video, "-vf", "fps=2,scale=135:-1,tile=12x" + str(max(1, int(np.ceil(DUR * 2 / 12)))),
                "-frames:v", "1", os.path.join(a.out, "contact.png")], check=True)
idx = np.linspace(0, N - 1, a.samples).astype(int); cap = cv2.VideoCapture(a.video); tiles = []
for i in idx:
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(i)); ok, f = cap.read()
    if not ok: continue
    f = cv2.resize(f, (1080, 1920)); o = f.copy()
    cv2.rectangle(o, (0, 0), (1080, 260), (255, 170, 0), -1); cv2.rectangle(o, (0, 1520), (1080, 1920), (255, 170, 0), -1)
    cv2.rectangle(o, (910, 960), (1080, 1520), (255, 170, 0), -1)
    t = cv2.resize(cv2.addWeighted(o, 0.35, f, 0.65, 0), (270, 480)); cv2.putText(t, f"{i / FPS:.2f}s", (6, 20), 0, 0.6, (255, 255, 255), 2); tiles.append(t)
cv2.imwrite(os.path.join(a.out, "safezones.png"), np.hstack(tiles))
print(json.dumps({k: rep[k] for k in ("size", "fps", "duration", "pix_fmt", "color_space", "lufs", "peak_dbfs", "cuts_s", "max_frame_change")}))
print("ISSUES:" if issues else "no automatic issues found - now LOOK at contact.png and safezones.png")
for x in issues: print("  -", x)
