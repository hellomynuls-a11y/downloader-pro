"""Checks which sites the app can download from, using the app's own yt-dlp settings.
Run on CI:  python tests/site_check.py
"""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import ytdownloader as Y  # noqa: E402
import yt_dlp  # noqa: E402

SITES = {
    "YouTube": [
        "https://www.youtube.com/watch?v=jNQXAC9IVRw",
        "https://www.youtube.com/shorts/tPEE9ZwTmy0",
    ],
    "TikTok": [
        "https://www.tiktok.com/@hankgreen1/video/7047596209028074758",
        "https://www.tiktok.com/@tatemcrae/video/7107337212743830830",
        "https://www.tiktok.com/@moxypatch/video/7206382937372134662",
        "https://www.tiktok.com/@pokemonlife22/video/7059698374567611694",
    ],
    "Instagram": [
        "https://www.instagram.com/reel/Chunk8-jurw/",
        "https://www.instagram.com/reel/CDUMkliABpa/",
        "https://www.instagram.com/p/BQ0eAlwhDrw/",
        "https://www.instagram.com/reels/Cop84x6u7CP/",
    ],
    "Facebook": [
        "https://www.facebook.com/watch/?v=647537299265662",
        "https://www.facebook.com/cnn/videos/10155529876156509/",
        "https://www.facebook.com/radiokicksfm/videos/3676516585958356/",
        "https://www.facebook.com/watch/?v=1388064706077874",
    ],
    "Pinterest": [
        "https://www.pinterest.com/pin/664281013778109217/",
        "https://www.pinterest.com/pin/1084663891475263837/",
        "https://co.pinterest.com/pin/824721750502199491/",
    ],
}

out_dir = tempfile.mkdtemp()
results = {}
for site, urls in SITES.items():
    tries = []
    ok = None
    for url in urls:
        t0 = time.time()
        opts = Y.build_opts("720", out_dir, False)
        opts["max_filesize"] = 80 * 1024 * 1024
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
            fp = (info.get("requested_downloads") or [{}])[-1].get("filepath")
            size = os.path.getsize(fp) if fp and os.path.exists(fp) else 0
            ok = {"url": url, "title": (info.get("title") or "")[:70],
                  "height": info.get("height"), "size_mb": round(size / 1048576, 2),
                  "secs": round(time.time() - t0, 1)}
            tries.append({"url": url, "result": "OK"})
            break
        except Exception as e:  # noqa: BLE001
            tries.append({"url": url, "result": Y.clean_error(e)[:220]})
    results[site] = {"ok": ok, "tries": tries}
    status = f"OK  {ok['height']}p  {ok['size_mb']} MB  '{ok['title']}'" if ok else "FAILED"
    print(f"### {site}: {status}", flush=True)
    for t in tries:
        print(f"    - {t['url']}\n        -> {t['result']}", flush=True)

summary = os.environ.get("GITHUB_STEP_SUMMARY")
if summary:
    with open(summary, "a", encoding="utf-8") as f:
        f.write("| Site | Result |\n|---|---|\n")
        for site, r in results.items():
            o = r["ok"]
            f.write(f"| {site} | {'✅ ' + str(o['height']) + 'p, ' + str(o['size_mb']) + ' MB' if o else '❌ ' + r['tries'][-1]['result'][:120]} |\n")
print("RESULTS_JSON " + json.dumps(results))
