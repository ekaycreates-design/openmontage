"""Shared helpers for the reels-polish scripts (ffmpeg + OpenCV + numpy only)."""
import json
import subprocess

import cv2
import numpy as np


def probe(path):
    """width, height, fps (float), frame count, duration."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
                          "stream=width,height,r_frame_rate,nb_read_frames:format=duration", "-of", "json", path],
                         capture_output=True, text=True, check=True).stdout
    d = json.loads(out); s = d["streams"][0]
    num, den = map(int, s["r_frame_rate"].split("/"))
    return int(s["width"]), int(s["height"]), num / den, int(s.get("nb_read_frames") or 0), float(d["format"]["duration"])


def fps_str(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
                          "-of", "csv=p=0", path], capture_output=True, text=True, check=True).stdout.strip()
    return out or "30"


def read_frames(path, gray_size=None):
    """All frames as BGR uint8 (or grayscale float32 resized to gray_size=(w,h))."""
    cap = cv2.VideoCapture(path); out = []
    while True:
        ok, f = cap.read()
        if not ok:
            return out
        if gray_size:
            f = cv2.cvtColor(cv2.resize(f, gray_size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.float32)
        out.append(f)


def writer(path, w, h, fps, audio_from=None, crf=12):
    """ffmpeg pipe writer for BGR frames; copies audio from `audio_from` when given."""
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-"]
    if audio_from:
        cmd += ["-i", audio_from, "-map", "0:v", "-map", "1:a?", "-c:a", "copy"]
    cmd += ["-c:v", "libx264", "-crf", str(crf), "-preset", "medium", "-pix_fmt", "yuv420p", path]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE)


def rects_mask(w, h, rects):
    """rects in FRACTIONS of the frame [[x0,y0,x1,y1], ...] -> uint8 mask."""
    m = np.zeros((h, w), np.uint8)
    for x0, y0, x1, y1 in rects:
        m[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)] = 255
    return m


def camera_path(grays, mask):
    """Cumulative camera motion (x, y, angle, log-scale) from features inside `mask` (LK + RANSAC similarity)."""
    path = [np.zeros(4)]
    for i in range(1, len(grays)):
        a, b = grays[i - 1].astype(np.uint8), grays[i].astype(np.uint8)
        p0 = cv2.goodFeaturesToTrack(a, 300, 0.01, 10, mask=mask); step = np.zeros(4)
        if p0 is not None and len(p0) >= 12:
            p1, st, _ = cv2.calcOpticalFlowPyrLK(a, b, p0, None, winSize=(21, 21), maxLevel=3)
            g0, g1 = p0[st == 1], p1[st == 1]
            if len(g0) >= 10:
                M, _ = cv2.estimateAffinePartial2D(g0, g1, method=cv2.RANSAC, ransacReprojThreshold=1.5, maxIters=3000)
                if M is not None:
                    step = np.array([M[0, 2], M[1, 2], np.arctan2(M[1, 0], M[0, 0]), np.log(np.hypot(M[0, 0], M[1, 0]))])
        path.append(path[-1] + step)
    return np.array(path)


def hf_jitter(path_xy, k=9):
    """Mean high-frequency part of a 2-D trajectory (shake, not intended camera moves)."""
    t = np.asarray(path_xy, float)
    if len(t) <= k:
        return np.abs(np.diff(t, axis=0)).mean(0) if len(t) > 1 else np.zeros(2)
    sm = np.stack([np.convolve(np.pad(t[:, j], k // 2, mode="edge"), np.ones(k) / k, mode="valid") for j in range(t.shape[1])], 1)
    return np.abs(t - sm).mean(0)


def loudness(path):
    """Integrated LUFS and true-peak-ish sample peak (dBFS) via ffmpeg ebur128."""
    err = subprocess.run(["ffmpeg", "-hide_banner", "-i", path, "-af", "ebur128=peak=true", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    lufs = peak = None
    for line in err.splitlines()[::-1]:
        s = line.strip()
        if lufs is None and s.startswith("I:"):
            lufs = float(s.split()[1])
        if peak is None and s.startswith("Peak:"):
            peak = float(s.split()[1])
    return lufs, peak
