"""Subtle eye-contact correction: move only the iris/pupil inside each eye toward a camera-looking position.
Per frame: MediaPipe landmarks -> iris centre + eye opening; target = eye centre + a fixed upward bias; shift is
temporally smoothed (no darting while reading) and faded out on blinks; a soft displacement field confined to the
eye opening (eyelids, lashes and skin stay put) is applied with cv2.remap. usage: gaze_fix.py in.mp4 out.mp4 [t0 t1]"""
import sys, cv2, numpy as np, mediapipe as mp, scipy.signal as sg, subprocess
from mediapipe.tasks import python as mpt
from mediapipe.tasks.python import vision
src, dst = sys.argv[1:3]; t0 = float(sys.argv[3]) if len(sys.argv) > 3 else 0; t1 = float(sys.argv[4]) if len(sys.argv) > 4 else 1e9
opts = vision.FaceLandmarkerOptions(base_options=mpt.BaseOptions(model_asset_path='/root/.cache/openmontage/mediapipe/face_landmarker.task'), running_mode=vision.RunningMode.VIDEO, num_faces=1)
lm = vision.FaceLandmarker.create_from_options(opts)
EYES = {"L": dict(c=(33, 133), lid=[33, 246, 161, 160, 159, 158, 157, 173, 133, 155, 154, 153, 145, 144, 163, 7], iris=468, ring=[469, 470, 471, 472]),
        "R": dict(c=(362, 263), lid=[362, 398, 384, 385, 386, 387, 388, 466, 263, 249, 390, 373, 374, 380, 381, 382], iris=473, ring=[474, 475, 476, 477])}
cap = cv2.VideoCapture(src); fps = cap.get(5); W = int(cap.get(3)); H = int(cap.get(4))
data = []   # pass 1 keeps landmarks only (full-res frames are streamed again in pass 2)
i = 0
while True:
    ok, f = cap.read()
    if not ok: break
    t = i / fps
    if t0 <= t < t1:
        s = cv2.resize(f, (720, int(720 * H / W)))
        r = lm.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(s, cv2.COLOR_BGR2RGB)), int(i * 1000 / fps))
        if r.face_landmarks:
            p = np.array([[q.x * W, q.y * H] for q in r.face_landmarks[0]]); d = {}
            for k, e in EYES.items():
                a, b = p[e["c"][0]], p[e["c"][1]]; w = np.linalg.norm(b - a); lid = p[e["lid"]]
                op = (lid[:, 1].max() - lid[:, 1].min()) / w; ic = p[e["iris"]]; rad = np.linalg.norm(p[e["ring"]] - ic, axis=1).mean()
                d[k] = dict(a=a, b=b, w=w, lid=lid, open=op, iris=ic, rad=rad, ctr=(a + b) / 2)
            data.append(d)
        else: data.append(None)
    else: data.append(None)
    i += 1
n = len(data)
# desired shift per eye per frame (px): target x = eye centre, target y = centre - 0.06*w (camera at eye level)
sh = np.zeros((n, 2, 2)); valid = np.zeros(n, bool); openness = np.zeros(n)
for j, d in enumerate(data):
    if not d: continue
    valid[j] = True; openness[j] = min(d["L"]["open"], d["R"]["open"])
    for q, k in enumerate("LR"):
        e = d[k]; tgt = e["ctr"] + np.array([0, -0.06 * e["w"]])
        dv = tgt - e["iris"]; dv = np.clip(dv, -0.12 * e["w"], 0.12 * e["w"]); sh[j, q] = dv
# common shift for both eyes (keeps vergence), smoothed strongly so reading saccades disappear
com = sh.mean(1)
for c in range(2):
    v = com[:, c].copy(); v[~valid] = 0
    com[:, c] = sg.savgol_filter(v, 31, 2) if n > 31 else v
blink = np.clip((openness - 0.18) / 0.10, 0, 1)          # fade correction out while the eye closes
blink = np.convolve(blink, np.ones(5) / 5, 'same')
yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
pr = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{W}x{H}', '-r', str(fps), '-i', '-', '-i', src,
                       '-map', '0:v', '-map', '1:a?', '-c:v', 'libx264', '-crf', '14', '-preset', 'medium', '-pix_fmt', 'yuv420p', '-c:a', 'copy', dst], stdin=subprocess.PIPE)
cap = cv2.VideoCapture(src)
for j in range(n):
    ok, f = cap.read()
    if not ok: break
    d = data[j]
    if d and blink[j] > 0.01:
        mapx, mapy = xx.copy(), yy.copy()
        for q, k in enumerate("LR"):
            e = d[k]; dvx, dvy = com[j] * blink[j]
            x0, y0 = (e["lid"].min(0) - 6).astype(int); x1, y1 = (e["lid"].max(0) + 6).astype(int)
            mask = np.zeros((H, W), np.uint8); cv2.fillPoly(mask, [e["lid"].astype(np.int32)], 255)
            mask = cv2.GaussianBlur(mask[y0:y1, x0:x1].astype(np.float32) / 255, (0, 0), 1.6)
            ic = e["iris"] + np.array([dvx, dvy]); r = e["rad"] * 1.6
            gk = np.exp(-(((xx[y0:y1, x0:x1] - ic[0]) ** 2 + (yy[y0:y1, x0:x1] - ic[1]) ** 2) / (2 * r * r)))
            wgt = np.clip(gk * 1.35, 0, 1) * mask
            mapx[y0:y1, x0:x1] -= dvx * wgt; mapy[y0:y1, x0:x1] -= dvy * wgt
        f = cv2.remap(f, mapx, mapy, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
    pr.stdin.write(f.tobytes())
pr.stdin.close(); pr.wait()
m = np.abs(com[valid]).mean(0); print(f"frames {n}, corrected {int((blink > 0.01).sum())}, mean shift x {m[0]:.2f}px y {m[1]:.2f}px (at {W}x{H})")
