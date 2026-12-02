"""Morph cuts: at each jump cut replace the 2 frames before and the 2 after with 4 frames morphed between the
frame 3 before and the frame 2 after (bidirectional DIS optical flow warp + cross-blend). Duration and sync unchanged.
usage: morph_cuts.py in.mp4 out.mp4 t_cut1 t_cut2 ..."""
import sys, cv2, numpy as np, subprocess
src, dst = sys.argv[1:3]; cuts_t = [float(x) for x in sys.argv[3:]]
cap = cv2.VideoCapture(src); fps = cap.get(5); W = int(cap.get(3)); H = int(cap.get(4))
n = int(cap.get(7))
# locate exact cut frames from a small grey preview pass
g = []
while True:
    ok, f = cap.read()
    if not ok: break
    g.append(cv2.cvtColor(cv2.resize(f, (W // 4, H // 4)), cv2.COLOR_BGR2GRAY).astype(np.int16))
cuts = []
for t in cuts_t:
    c0 = int(round(t * fps)); best = max(range(max(1, c0 - 3), min(len(g) - 3, c0 + 4)), key=lambda k: np.abs(g[k] - g[k - 1]).mean())
    cuts.append(best)
del g
dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
def flow(a, b):
    f = dis.calc(cv2.cvtColor(cv2.resize(a, (W // 2, H // 2)), cv2.COLOR_BGR2GRAY), cv2.cvtColor(cv2.resize(b, (W // 2, H // 2)), cv2.COLOR_BGR2GRAY), None)
    return cv2.resize(f, (W, H)) * 2
need = {}
for c in cuts: need[c - 3] = None; need[c + 2] = None
cap = cv2.VideoCapture(src); idx = 0
while True:                                   # grab only the anchor frames
    ok, f = cap.read()
    if not ok: break
    if idx in need: need[idx] = f
    idx += 1
repl = {}
for c in cuts:
    A, B = need[c - 3], need[c + 2]; fab = flow(A, B); fba = flow(B, A)
    for k, j in enumerate(range(c - 2, c + 2)):
        a = (k + 1) / 5
        wa = cv2.remap(A, xx - a * fba[..., 0], yy - a * fba[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        wb = cv2.remap(B, xx - (1 - a) * fab[..., 0], yy - (1 - a) * fab[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        repl[j] = cv2.addWeighted(wa, 1 - a, wb, a, 0)
pr = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{W}x{H}', '-r', str(fps), '-i', '-', '-i', src,
                       '-map', '0:v', '-map', '1:a?', '-c:v', 'libx264', '-crf', '14', '-preset', 'medium', '-pix_fmt', 'yuv420p', '-c:a', 'copy', dst], stdin=subprocess.PIPE)
cap = cv2.VideoCapture(src); idx = 0
while True:
    ok, f = cap.read()
    if not ok: break
    pr.stdin.write((repl.get(idx, f)).tobytes()); idx += 1
pr.stdin.close(); pr.wait(); print('morphed cuts at frames', cuts)
