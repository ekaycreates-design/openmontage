"""Studio voice from a phone/lav recording: Wiener denoise (decision-directed, keeps consonants) -> late-reverb
suppression (de-room) -> EQ toward a studio speech curve (body, de-box, de-honk, presence, air) -> exciter -> de-ess ->
gate -> parallel compression -> short stereo plate on a send (voice stays centred) -> loudnorm -16 LUFS.
usage: voice_studio.py in.wav out.wav --pauses 0.0-0.3 4.5-5.5 ... [--rt60 0.35] [--room-floor-db -9] [--plate-db -20] [--dry-mono dry.wav]
--pauses: 2+ spans of room tone only (between takes), >= 1.5 s in total. Run on the FULL source before cutting."""
import argparse, subprocess
import numpy as np, scipy.signal as sg, wave
ap = argparse.ArgumentParser(); ap.add_argument("inp"); ap.add_argument("out"); ap.add_argument("--pauses", nargs="+", required=True)
ap.add_argument("--floor-db", type=float, default=-21.0); ap.add_argument("--rt60", type=float, default=0.35)
ap.add_argument("--room-floor-db", type=float, default=-9.0); ap.add_argument("--plate-db", type=float, default=-20.0)
ap.add_argument("--dry-mono"); a = ap.parse_args()

def rd(p):
    w = wave.open(p); sr = w.getframerate(); ch = w.getnchannels()
    return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32).reshape(-1, ch) / 32768, sr
def wr(p, x, sr):
    x = np.atleast_2d(x.T).T if x.ndim == 1 else x
    with wave.open(p, "wb") as o:
        o.setnchannels(x.shape[1] if x.ndim == 2 else 1); o.setsampwidth(2); o.setframerate(sr)
        o.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())

y, sr = rd(a.inp); y = y.mean(1)
N, HOP = 1024, 256
f, t, Z = sg.stft(y, sr, nperseg=N, noverlap=N - HOP, window="hann")
P = np.abs(Z) ** 2
# --- 1. Wiener denoise, decision-directed a-priori SNR (alpha .97) - smooth in time, keeps consonants
cols = np.zeros(len(t), bool)
for p in a.pauses:
    s, e = map(float, p.split("-")); cols |= (t >= s) & (t <= e)
noise = P[:, cols].mean(1, keepdims=True) * 1.35
gamma = P / (noise + 1e-12); gmin = 10 ** (a.floor_db / 20)
G = np.ones_like(P); G_prev = np.ones(P.shape[0]); g_prev = np.ones(P.shape[0])
for k in range(P.shape[1]):
    xi = np.maximum(0.97 * G_prev ** 2 * g_prev + 0.03 * np.maximum(gamma[:, k] - 1, 0), 10 ** -2.5)
    G[:, k] = np.maximum(xi / (1 + xi), gmin); G_prev = G[:, k]; g_prev = gamma[:, k]
G = np.maximum(sg.convolve2d(G, np.ones((3, 1)) / 3, mode="same", boundary="symm"), gmin)
# --- 2. late-reverb suppression (Lebart): late PSD = decayed copy of the power Td ago
S = P * G ** 2
Ps = sg.lfilter([0.3], [1, -0.7], S, axis=1)                        # recursive smoothing over frames
Td = 0.05; d = int(round(Td * sr / HOP)); delta = 3 * np.log(10) / a.rt60
late = np.zeros_like(Ps); late[:, d:] = np.exp(-2 * delta * Td) * Ps[:, :-d]
Gr = np.maximum(1 - 0.8 * late / (Ps + 1e-12), 10 ** (a.room_floor_db / 20))
Gr[f < 120] = np.maximum(Gr[f < 120], 0.8)                            # don't thin the body
Gr = sg.convolve2d(Gr, np.ones((3, 3)) / 9, mode="same", boundary="symm")
_, yc = sg.istft(Z * G * Gr, sr, nperseg=N, noverlap=N - HOP, window="hann"); yc = yc[:len(y)]
tmp = a.out + ".den.wav"; wr(tmp, yc, sr)
# --- 3. tone + dynamics (ffmpeg)
eq = ("highpass=f=70:p=2,"
      "equalizer=f=100:t=o:w=0.5:g=2.5,"            # chest / body ('fuller')
      "equalizer=f=165:t=o:w=0.6:g=-6.0,"           # boom of the small room
      "equalizer=f=250:t=o:w=0.7:g=-3.5,"
      "equalizer=f=400:t=o:w=1.0:g=-4.5,"           # box -> main cause of 'muffled'
      "equalizer=f=650:t=o:w=1.0:g=-1.5,"
      "equalizer=f=1600:t=o:w=0.9:g=-2.0,"          # nasal / phone honk
      "equalizer=f=3200:t=o:w=1.2:g=1.5,"
      "equalizer=f=5000:t=o:w=1.0:g=3.0,"           # presence / diction
      "highshelf=f=8500:g=6.0,"                       # air
      "aexciter=amount=1.5:drive=6:blend=0:freq=6500:ceil=16000,"
      "deesser=i=0.5:m=0.5:f=0.5")
fc = (f"[0:a]{eq},agate=threshold=0.01:ratio=2:attack=5:release=150:range=0.2,asplit=2[d][c];"
      "[c]acompressor=threshold=-30dB:ratio=6:attack=3:release=80:makeup=8[cc];"
      "[d]acompressor=threshold=-20dB:ratio=2.5:attack=10:release=150:makeup=2[dd];"
      "[dd][cc]amix=inputs=2:weights=1 0.3:normalize=0,alimiter=limit=0.9:level=disabled[o]")
dry = a.out + ".dry.wav"
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", tmp, "-filter_complex", fc, "-map", "[o]", "-ar", str(sr), "-ac", "1", dry], check=True)
# --- 4. 'dimension': short bright plate on a send, decorrelated L/R, voice stays dead centre
x, _ = rd(dry); x = x[:, 0]
rng = np.random.default_rng(7); L = int(0.9 * sr); tt = np.arange(L) / sr
env = np.exp(-3 * np.log(10) * tt / 0.55) * np.minimum(1, tt / 0.004)
pre = int(0.018 * sr)
b_hp = sg.butter(2, 350, "hp", fs=sr, output="sos"); b_lp = sg.butter(2, 7500, "lp", fs=sr, output="sos")
ir = []
for c in range(2):
    n = rng.standard_normal(L) * env; n = sg.sosfilt(b_lp, sg.sosfilt(b_hp, n)); n /= np.sqrt(np.sum(n ** 2))
    ir.append(np.concatenate([np.zeros(pre + 37 * c), n]))
wet = np.stack([sg.fftconvolve(x, h)[:len(x)] for h in ir], 1)
wet *= 10 ** (a.plate_db / 20) * np.sqrt(np.mean(x ** 2)) / (np.sqrt(np.mean(wet ** 2)) + 1e-12)
st = x[:, None] + wet
mix = a.out + ".st.wav"; wr(mix, st, sr)
if a.dry_mono:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", dry, "-af", "loudnorm=I=-16:LRA=6:TP=-1.5", "-ar", "48000", a.dry_mono], check=True)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", mix, "-af", "loudnorm=I=-16:LRA=6:TP=-1.5", "-ar", "48000", "-ac", "2", a.out], check=True)
print("->", a.out)
