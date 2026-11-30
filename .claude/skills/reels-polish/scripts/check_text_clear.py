"""Is any overlay title sitting on a sharp object of its insert clip? (props.json of templates/founder-reel)
For every overlay of every video insert, every 1/15 s while it is visible: take the clip frame, apply the insert's
cover-fit + zoom like the template, build a "sharp object" mask (gradient magnitude on a lightly blurred frame,
dilated) and measure how much of the title box it covers. Soft bokeh does not count.
usage: check_text_clear.py props.json public_dir [--sheet out.png]   -> "ALL CLEAR" or "FIX NEEDED" + a sheet"""
import json, sys, cv2, numpy as np
props = json.load(open(sys.argv[1])); pub = sys.argv[2].rstrip('/') + '/'
sheet = sys.argv[sys.argv.index('--sheet') + 1] if '--sheet' in sys.argv else None
W, H, MARGIN = 1080, 1920, 26
def box(o):
    size = o.get('size', 104); h = (40 if o.get('kicker') else 0) + int(size * 1.05)
    w = max(len(o['text']) * 0.43 * size, len(o.get('kicker', '')) * 28 * 0.95)
    return int(W / 2 - w / 2) - MARGIN, o['top'] - MARGIN, int(W / 2 + w / 2) + MARGIN, o['top'] + h + MARGIN
def frame_at(cap, t, z):
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000); ok, f = cap.read()
    if not ok: return None
    h, w = f.shape[:2]; s = max(W / w, H / h) * z
    f = cv2.resize(f, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
    y0 = (f.shape[0] - H) // 2; x0 = (f.shape[1] - W) // 2
    return f[y0:y0 + H, x0:x0 + W]
def obj_mask(f):
    g = cv2.GaussianBlur(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (0, 0), 1.6).astype(np.float32)
    m = np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)) > 22
    return cv2.dilate(m.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
worst = []; tiles = []
for ins in props['inserts']:
    if ins.get('media') != 'video' or not ins.get('overlays'): continue
    cap = cv2.VideoCapture(pub + ins['src']); dur = ins['end'] - ins['start']; z0, z1 = ins.get('zoom', [1, 1])
    for o in ins['overlays']:
        x0, y0, x1, y1 = box(o); t = o['at'] + 0.2; end = min(o.get('out', ins['end']), ins['end']); peak = (0, None, None)
        while t < end:
            lt = t - ins['start']; z = z0 + (z1 - z0) * lt / dur; f = frame_at(cap, lt, z)
            if f is None: break
            cov = obj_mask(f)[max(0, y0):y1, max(0, x0):x1].mean()
            if cov > peak[0]: peak = (cov, t, f)
            t += 1 / 15
        cov, tt, f = peak; flag = 'OVERLAP' if cov > 0.004 else 'clear'
        print(f"{ins['src']:<14} '{o['text']}' top {o['top']}: max object cover {cov*100:.2f}% at {tt if tt is None else round(tt, 2)} s -> {flag}")
        worst.append(cov)
        if sheet and f is not None:
            g = f.copy(); cv2.rectangle(g, (x0, y0), (x1, y1), (0, 0, 255) if flag == 'OVERLAP' else (0, 170, 0), 4)
            m = obj_mask(f); g[m] = (0.6 * g[m] + 0.4 * np.array([255, 0, 255])).astype(np.uint8)
            tiles.append(cv2.resize(g, (270, 480)))
if sheet and tiles: cv2.imwrite(sheet, np.hstack(tiles))
print('ALL CLEAR' if all(c <= 0.004 for c in worst) else 'FIX NEEDED')
