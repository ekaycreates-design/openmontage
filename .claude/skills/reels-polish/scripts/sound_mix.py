"""Sound design mix for a reel: music bed (cut to the fitted offset) + foley clips per on-screen action,
levelled by LOUDNESS relative to the music (not by peak - transient sounds like berries or a glass
clink have high peaks but low average level and vanish in a peak-normalised mix), then
loudness-normalised to -14 LUFS with a -1.5 dBTP limiter, and muxed onto the video.

plan.json:
{"video": "graded.mp4", "out": "final.mp4", "length": 8.041,
 "music": {"file": "track.mp3", "offset": 38.58, "volume": 0.75, "fade_out": 0.3},
 "sfx": [{"name": "milk", "file": "sfx/pour.mp3", "ss": 1.40, "len": 1.95, "at": 1.335, "rel_db": -6,
          "af": "lowpass=f=4200,afade=t=in:d=0.03,afade=t=out:st=1.6:d=0.35"}, ...],
 "keep_original_audio": 0.0}
rel_db = foley level vs the music bed, measured on the clip's active part. Typical: actions -6..-3,
background textures -10..-8, a hero accent (glass clink) -3..0.
usage: sound_mix.py plan.json [--report]
"""
import argparse, json, math, os, subprocess, tempfile
import numpy as np
def run(c): subprocess.run(c, check=True)
def active_rms_db(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", "48000", "-f", "s16le", "-"], capture_output=True).stdout
    y = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
    n = len(y) // 1200; r = np.sqrt((y[:n * 1200].reshape(n, 1200) ** 2).mean(1)) + 1e-9
    act = r[r > r.max() * 0.1]; return 20 * math.log10(float(np.sqrt((act ** 2).mean())))
ap = argparse.ArgumentParser(); ap.add_argument("plan"); a = ap.parse_args()
P = json.load(open(a.plan)); base = os.path.dirname(os.path.abspath(a.plan)); ab = lambda p: p if os.path.isabs(p) else os.path.join(base, p)
L = float(P["length"]); tmp = tempfile.mkdtemp(prefix="mix_"); m = P["music"]
bed = os.path.join(tmp, "bed.wav")
run(["ffmpeg", "-v", "error", "-y", "-ss", str(m["offset"]), "-t", str(L), "-i", ab(m["file"]), "-af",
     f"afade=t=in:d=0.01,afade=t=out:st={L - m.get('fade_out', 0.3)}:d={m.get('fade_out', 0.3)},volume={m.get('volume', 0.75)}", "-ar", "48000", "-ac", "2", bed])
music_db = active_rms_db(bed); inputs = [bed]; delays = [0]
for s in P.get("sfx", []):
    raw = os.path.join(tmp, s["name"] + "_raw.wav"); out = os.path.join(tmp, s["name"] + ".wav")
    run(["ffmpeg", "-v", "error", "-y", "-ss", str(s.get("ss", 0)), "-t", str(s["len"]), "-i", ab(s["file"]), "-af", s.get("af", "anull"), "-ar", "48000", raw])
    g = music_db + s.get("rel_db", -6) - active_rms_db(raw)
    run(["ffmpeg", "-v", "error", "-y", "-i", raw, "-af", f"volume={g:.2f}dB,alimiter=limit=0.95:level=disabled", "-ar", "48000", "-ac", "2", out])
    inputs.append(out); delays.append(int(s["at"] * 1000))
if P.get("keep_original_audio"):
    o = os.path.join(tmp, "orig.wav"); run(["ffmpeg", "-v", "error", "-y", "-i", ab(P["video"]), "-vn", "-af", f"volume={P['keep_original_audio']}", "-ar", "48000", "-ac", "2", o])
    inputs.append(o); delays.append(0)
fc = "".join(f"[{i}:a]adelay={d}|{d}[a{i}];" for i, d in enumerate(delays)) + "".join(f"[a{i}]" for i in range(len(inputs)))
fc += f"amix=inputs={len(inputs)}:duration=longest:normalize=0,apad,atrim=0:{L},loudnorm=I=-14:TP=-1.5:LRA=11,alimiter=limit=0.84:level=disabled[m]"
mix = os.path.join(tmp, "mix.wav")
run(["ffmpeg", "-v", "error", "-y", *sum([["-i", x] for x in inputs], []), "-filter_complex", fc, "-map", "[m]", "-ar", "48000", mix])
run(["ffmpeg", "-v", "error", "-y", "-i", ab(P["video"]), "-i", mix, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k",
     "-af", "apad", "-shortest", "-movflags", "+faststart", ab(P["out"])])
err = subprocess.run(["ffmpeg", "-hide_banner", "-i", ab(P["out"]), "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True).stderr
print([l.strip() for l in err.splitlines() if l.strip().startswith(("I:", "Peak:"))][-2:], "->", ab(P["out"]))
