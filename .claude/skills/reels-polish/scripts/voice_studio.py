"""Natural studio voice from a phone/lav recording (no "robot"): artefact-free denoise + gentle tone + one compressor.
Why: v1-v3 computed hard time-frequency masks from raw (noisy) power -> random gains in each cell = musical noise
('bubbly/robot') and holes in speech, which compression then brought up. Here:
 1. power is smoothed over time (~30 ms) and frequency (+-2 bins) BEFORE the gain is computed, the gain never goes
    below -12 dB, and it is smoothed again with fast attack / slow release -> no blips, no holes;
 2. silence between phrases comes from a slow broadband expander (a level change, not a spectral mask);
 3. tone: gentle EQ only (no exciter, no de-room, no synthetic plate), one soft-knee compressor, loudnorm -16.
usage: voice_studio.py in.wav out.wav --pauses 0.0-0.3 4.5-5.5 ... [--floor-db -12] [--over 1.6] [--expand-db 12]
--pauses: 2+ spans of room tone only (between takes), >= 1.5 s in total. Run on the FULL source before cutting.
Check the result with voice_metrics.py (holes < 2 %, steady floor >= 28 dB under speech)."""
import argparse, subprocess, wave
import numpy as np, scipy.signal as sg
ap = argparse.ArgumentParser(); ap.add_argument("inp"); ap.add_argument("out"); ap.add_argument("--pauses", nargs="+", required=True)
ap.add_argument("--floor-db", type=float, default=-12.0); ap.add_argument("--over", type=float, default=1.6)
ap.add_argument("--expand-db", type=float, default=12.0); ap.add_argument("--keep-tmp", action="store_true"); a = ap.parse_args()
w = wave.open(a.inp); sr = w.getframerate(); ch = w.getnchannels()
y = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32).reshape(-1, ch).mean(1) / 32768
N, HOP = 1024, 256
f, t, Z = sg.stft(y, sr, nperseg=N, noverlap=N - HOP, window="hann")
P = np.abs(Z) ** 2
cols = np.zeros(len(t), bool)
for p in a.pauses:
    s, e = map(float, p.split("-")); cols |= (t >= s) & (t <= e)
noise = P[:, cols].mean(1, keepdims=True)
# 1a. smooth the power estimate (time: one-pole ~30 ms; frequency: 5-bin box) -> stable SNR per cell
k_t = np.exp(-HOP / (0.030 * sr))
Ps = sg.lfilter([1 - k_t], [1, -k_t], P, axis=1)
Ps = sg.convolve2d(Ps, np.ones((5, 1)) / 5, mode="same", boundary="symm")
gmin = 10 ** (a.floor_db / 20)
G = np.sqrt(np.clip(1 - a.over * noise / (Ps + 1e-12), gmin ** 2, 1))       # power-subtraction gain, floored
# 1b. gain smoothing: fast attack (onsets stay crisp), slow release (no holes in decays)
att, rel = np.exp(-HOP / (0.004 * sr)), np.exp(-HOP / (0.060 * sr))
Gs = np.empty_like(G); g = G[:, 0].copy()
for i in range(G.shape[1]):
    up = G[:, i] > g; g = np.where(up, att * g + (1 - att) * G[:, i], rel * g + (1 - rel) * G[:, i]); Gs[:, i] = g
Gs[f < 60] = gmin
_, yc = sg.istft(Z * Gs, sr, nperseg=N, noverlap=N - HOP, window="hann"); yc = yc[:len(y)]
# 2. pauses: smooth broadband downward expander, threshold set from the measured residual floor
#    (gain is a slow level change, so it cannot create musical noise)
env = np.sqrt(sg.lfilter([1 - np.exp(-1 / (0.02 * sr))], [1, -np.exp(-1 / (0.02 * sr))], yc ** 2))
floor_db = 20 * np.log10(np.sqrt(np.mean(np.concatenate([yc[int(float(p.split("-")[0]) * sr):int(float(p.split("-")[1]) * sr)] for p in a.pauses]) ** 2)) + 1e-9)
T = 10 ** ((floor_db + 9) / 20); rng = 10 ** (-a.expand_db / 20)
ge = np.clip((env / T) ** 1.5, rng, 1.0)                                   # 1:2.5 below threshold, capped
ga, gr = np.exp(-1 / (0.005 * sr)), np.exp(-1 / (0.220 * sr)); gs = np.empty_like(ge); g = 1.0
for i in range(0, len(ge), 48):                                            # 1 ms control rate
    tgt = ge[i:i + 48].min(); c = ga if tgt > g else gr; c = c ** 48; g = c * g + (1 - c) * tgt; gs[i:i + 48] = g
yc = yc * gs
print(f"residual floor {floor_db:.1f} dBFS, expander threshold {floor_db + 9:.1f} dBFS, range -{a.expand_db:g} dB")
tmp = a.out + ".den.wav"
with wave.open(tmp, "wb") as o:
    o.setnchannels(1); o.setsampwidth(2); o.setframerate(sr); o.writeframes((np.clip(yc, -1, 1) * 32767).astype(np.int16).tobytes())
# 2-3. expander (pauses) -> gentle EQ -> de-ess -> one soft compressor -> loudnorm
af = ("highpass=f=80:p=2,"
      "equalizer=f=100:t=o:w=0.6:g=1.5,"         # chest
      "equalizer=f=165:t=o:w=0.7:g=-4.5,"        # boom of the small room
      "equalizer=f=250:t=o:w=0.7:g=-3,"
      "equalizer=f=400:t=o:w=1.0:g=-3.5,"        # box ('muffled')
      "equalizer=f=1600:t=o:w=0.9:g=-1.5,"       # phone honk
      "equalizer=f=3200:t=o:w=1.2:g=1.5,"
      "equalizer=f=5000:t=o:w=1.0:g=2,"          # presence / diction
      "highshelf=f=8500:g=3.5,"                   # air - linear EQ only, no exciter
      "deesser=i=0.3:m=0.5:f=0.5,"
      "acompressor=threshold=-24dB:ratio=2.5:attack=12:release=160:knee=6:makeup=3,"
      "alimiter=limit=0.92:level=disabled,loudnorm=I=-16:LRA=7:TP=-1.5")
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", tmp, "-af", af, "-ar", "48000", "-ac", "1", a.out], check=True)
print("->", a.out)
