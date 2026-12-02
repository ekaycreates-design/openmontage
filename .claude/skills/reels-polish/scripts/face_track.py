"""Per-frame face track on a video with MediaPipe FaceLandmarker: face centre, iris offset inside the eye (gaze),
smile and eye-look blendshapes. usage: face_track.py video.mp4 out.json"""
import sys, json, cv2, numpy as np, mediapipe as mp
from mediapipe.tasks import python as mpt
from mediapipe.tasks.python import vision
src, out = sys.argv[1:3]
opts = vision.FaceLandmarkerOptions(base_options=mpt.BaseOptions(model_asset_path='/root/.cache/openmontage/mediapipe/face_landmarker.task'),
                                    running_mode=vision.RunningMode.VIDEO, num_faces=1, output_face_blendshapes=True)
lm = vision.FaceLandmarker.create_from_options(opts)
cap = cv2.VideoCapture(src); fps = cap.get(5); res = []; i = 0
L_EYE = (33, 133, 159, 145); R_EYE = (362, 263, 386, 374); L_IRIS, R_IRIS = 468, 473
while True:
    ok, f = cap.read()
    if not ok: break
    h, w = f.shape[:2]; small = cv2.resize(f, (720, int(720 * h / w)))
    r = lm.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(small, cv2.COLOR_BGR2RGB)), int(i * 1000 / fps))
    if r.face_landmarks:
        p = np.array([[q.x, q.y] for q in r.face_landmarks[0]])
        def off(eye, iris):
            a, b, t, bt = p[list(eye)]; c = (a + b) / 2; wv = np.linalg.norm(b - a); hv = np.linalg.norm(bt - t) + 1e-6
            d = p[iris] - c; return float(d[0] / wv), float(d[1] / wv), float(hv / wv)
        lx, ly, lo = off(L_EYE, L_IRIS); rx, ry, ro = off(R_EYE, R_IRIS)
        bs = {c.category_name: round(c.score, 3) for c in r.face_blendshapes[0]}
        res.append({"i": i, "fx": float(p[:, 0].mean()), "fy": float(p[:, 1].mean()), "top": float(p[10][1]), "chin": float(p[152][1]),
                    "gx": (lx + rx) / 2, "gy": (ly + ry) / 2, "open": (lo + ro) / 2,
                    "smile": (bs.get("mouthSmileLeft", 0) + bs.get("mouthSmileRight", 0)) / 2,
                    "lookUp": (bs.get("eyeLookUpLeft", 0) + bs.get("eyeLookUpRight", 0)) / 2,
                    "lookDown": (bs.get("eyeLookDownLeft", 0) + bs.get("eyeLookDownRight", 0)) / 2,
                    "lookL": (bs.get("eyeLookOutLeft", 0) + bs.get("eyeLookInRight", 0)) / 2,
                    "lookR": (bs.get("eyeLookInLeft", 0) + bs.get("eyeLookOutRight", 0)) / 2})
    else: res.append({"i": i, "missing": True})
    i += 1
json.dump({"fps": fps, "frames": res}, open(out, "w"))
print("frames", i, "missing", sum(1 for x in res if x.get("missing")))
