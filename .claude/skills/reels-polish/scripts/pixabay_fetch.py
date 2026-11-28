"""Search and download free Pixabay photos, videos and sound effects without an API key.

Pixabay Content License: free for commercial use, no attribution required.
AI-generated results are skipped (never present AI imagery as real product/ingredient footage).
If PIXABAY_API_KEY is configured in your toolchain, prefer the official API tools instead.

usage:
  pixabay_fetch.py search images|videos|sfx "<query>" OUT_DIR [--n 12]   -> prints id, size/duration, title; saves thumbnails
  pixabay_fetch.py get    images|videos|sfx <id> OUT_DIR                  -> largest public rendition + <file>.json (licence, url)
  pixabay_fetch.py sheet  OUT_DIR                                          -> contact sheet of saved thumbnails (pick visually!)
"""
import argparse, http.cookiejar, json, re, sys, time, urllib.error, urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
HDR = {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
       "Accept-Language": "en-US,en;q=0.9", "Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "none"}
OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
PATH = {"images": "images", "videos": "videos", "sfx": "sound-effects"}


def get(url, accept=None, binary=False):
    h = {"User-Agent": UA, **HDR}
    if accept: h["Accept"] = accept
    for delay in (2, 4, 8, 0):
        try:
            data = OPENER.open(urllib.request.Request(url, headers=h), timeout=60).read()
            return data if binary else data.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code not in (403, 429, 500, 502, 503) or not delay: raise
            time.sleep(delay)


def search(kind, query, n):
    slug = re.sub(r"\s+", "%20", query.strip().lower())
    html = get(f"https://pixabay.com/{PATH[kind]}/search/{slug}/")
    m = re.search(r'window\.__BOOTSTRAP_URL__\s*=\s*["\']([^"\']+)["\']', html)
    if not m: raise SystemExit("Pixabay page format changed (no bootstrap url)")
    u = m.group(1); data = json.loads(get(("https://pixabay.com" + u) if u.startswith("/") else u, "application/json"))
    out = []
    for r in data.get("page", {}).get("results") or []:
        if "id" not in r or r.get("isAiGenerated") or r.get("nsfw"): continue
        out.append({"id": r["id"], "title": r.get("name") or r.get("alt"), "w": r.get("width"), "h": r.get("height"),
                    "duration": r.get("duration"), "sources": r.get("sources"), "href": r.get("href"), "kind": kind, "query": query})
        if len(out) >= n: break
    return out


def best(item):
    s = item["sources"] or {}
    if item["kind"] == "sfx": cands = [s.get("src")]
    elif item["kind"] == "images":
        b = s.get("2x") or s.get("1x") or ""; cands = [b.replace("_1280.", "_1920.").replace("_640.", "_1920."), b]
    else:
        t = s.get("mp4") or ""; cands = [t.replace("_tiny.mp4", x) for x in ("_large.mp4", "_medium.mp4", "_small.mp4")] + [t]
    for c in cands:
        if not c: continue
        try:
            d = get(c, binary=True)
            if len(d) > 10000: return c, d
        except Exception:  # noqa: BLE001
            continue
    raise SystemExit(f"no downloadable rendition for {item['id']}")


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("op", choices=["search", "get", "sheet"]); ap.add_argument("kind_or_dir")
    ap.add_argument("arg", nargs="?"); ap.add_argument("out", nargs="?"); ap.add_argument("--n", type=int, default=12)
    a = ap.parse_args()
    if a.op == "sheet":
        from PIL import Image, ImageDraw
        d = Path(a.kind_or_dir); th = sorted(d.glob("*_thumb.jpg"))[:40]; ims = []
        for t in th:
            im = Image.open(t).convert("RGB"); im.thumbnail((300, 200)); c = Image.new("RGB", (300, 220), "white")
            c.paste(im); ImageDraw.Draw(c).text((4, 204), t.name.split("_")[0], fill="black"); ims.append(c)
        cols = 6; sh = Image.new("RGB", (cols * 300, ((len(ims) + cols - 1) // cols) * 220), "white")
        for k, im in enumerate(ims): sh.paste(im, ((k % cols) * 300, (k // cols) * 220))
        sh.save(d / "sheet.jpg", quality=85); print(d / "sheet.jpg"); return
    kind, out = a.kind_or_dir, Path(a.out); out.mkdir(parents=True, exist_ok=True); idx = out / "index.json"
    cur = json.loads(idx.read_text()) if idx.exists() else {}
    if a.op == "search":
        res = search(kind, a.arg, a.n)
        for r in res:
            cur[str(r["id"])] = r
            th = (r["sources"] or {}).get("1x") or (r["sources"] or {}).get("thumbnail")
            if th and kind != "sfx":
                try: (out / f"{r['id']}_thumb.jpg").write_bytes(get(th, binary=True))
                except Exception: pass  # noqa: BLE001
            dim = f"{r['duration']}s" if kind == "sfx" else f"{r['w']}x{r['h']}" + (f" {r['duration']}s" if r.get("duration") else "")
            print(r["id"], dim, r["title"])
        idx.write_text(json.dumps(cur, indent=1))
    else:
        it = cur.get(str(a.arg)) or sys.exit("id not in index.json - run search first")
        url, data = best(it)
        ext = {"images": ".jpg", "videos": ".mp4", "sfx": ".mp3"}[kind]
        f = out / f"{kind}_{it['id']}{ext}"; f.write_bytes(data)
        (out / f"{f.stem}.json").write_text(json.dumps({"id": it["id"], "title": it["title"], "page": it.get("href"), "rendition": url,
            "license": "Pixabay Content License (free commercial use, no attribution required)", "query": it["query"]}, indent=1))
        print("saved", f, len(data))


if __name__ == "__main__":
    main()
