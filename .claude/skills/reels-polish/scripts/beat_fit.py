"""Pick the music track AND the start offset so strong beats land on the picture cuts.

Onset envelope = positive low-band spectral flux (kicks, bass, snare body). For every candidate
offset inside a full-energy part of each track (no intros, breaks or outros), score =
min(onset strength at the cuts) + 0.25*mean + 0.2*(hit at t=0). Using the MIN matters: a track
that nails 3 cuts and misses 2 feels off; we want a hit on every cut.

usage: beat_fit.py --tracks "music/*.mp3" (--cuts 1.335 3.17 ... | --shots shots.json) [--length 8.04] [--top 5]
prints: score, offset_s, local bpm, hit on the first frame (want >=1: music grabs from frame 1), hit per cut (>=1 = clear hit), track
"""
import argparse, glob, json, subprocess
import numpy as np
SR, HOP, NFFT = 22050, 220, 1024
def load(f):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", f, "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768
def flux(y):
    n = (len(y) - NFFT) // HOP
    fr = np.lib.stride_tricks.as_strided(y, (n, NFFT), (y.strides[0] * HOP, y.strides[0])) * np.hanning(NFFT).astype(np.float32)
    mag = np.log1p(10 * np.abs(np.fft.rfft(fr, axis=1)))[:, :60]
    f = np.concatenate([[0], np.maximum(np.diff(mag, axis=0), 0).sum(1)])
    return np.clip((f - np.median(f)) / (np.percentile(f, 95) - np.median(f) + 1e-9), 0, None)
ap = argparse.ArgumentParser(); ap.add_argument("--tracks", required=True); ap.add_argument("--cuts", nargs="*", type=float)
ap.add_argument("--shots"); ap.add_argument("--length", type=float, default=None); ap.add_argument("--top", type=int, default=5)
a = ap.parse_args()
cuts = a.cuts
if not cuts:
    sh = json.load(open(a.shots)); sh = sh["shots"] if isinstance(sh, dict) else sh
    cuts = [s["start"] for s in sh[1:]]; a.length = a.length or sh[-1]["end"]
L = a.length or (max(cuts) + 1.0)
res = []
for f in sorted(glob.glob(a.tracks)):
    y = load(f); env = flux(y); dur = len(y) / SR
    n = len(y) // 2205; r = 20 * np.log10(np.sqrt((y[:n * 2205].reshape(n, 2205) ** 2).mean(1)) + 1e-9); med = np.median(r)
    best = None
    for off in np.arange(0.5, max(0.5, dur - L - 0.5), 0.01):
        if r[int(off * 10):int((off + L) * 10)].mean() < med - 1.5: continue
        i0 = int(round(off * 100)); hits = [env[i0 + int(c * 100) - 4: i0 + int(c * 100) + 5].max() for c in cuts]
        sc = min(hits) + 0.25 * np.mean(hits) + 0.2 * env[i0:i0 + 5].max()
        if best is None or sc > best[0]: best = (sc, off, hits, env[i0:i0 + 5].max())
    if not best: continue
    i0 = int(best[1] * 100); e = env[i0:i0 + 800] - env[i0:i0 + 800].mean(); ac = np.correlate(e, e, "full")[len(e) - 1:]
    lags = np.arange(len(ac)) / 100; sel = (lags > 0.33) & (lags < 0.86)
    res.append((round(float(best[0]), 2), f, round(float(best[1]), 2), [round(float(h), 2) for h in best[2]], round(60 / lags[sel][np.argmax(ac[sel])], 1), round(float(best[3]), 2)))
for r_ in sorted(res, reverse=True)[:a.top]:
    print(f"score {r_[0]:5.2f}  offset {r_[2]:7.2f}s  bpm~{r_[4]:6.1f}  first-frame hit {r_[5]:4.2f}  cut hits {r_[3]}  {r_[1]}")
