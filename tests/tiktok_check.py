"""Shows which TikTok format the app picks and whether it is watermarked."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import ytdownloader as Y  # noqa: E402
import yt_dlp  # noqa: E402

URLS = [
    "https://www.tiktok.com/@hankgreen1/video/7047596209028074758",
    "https://www.tiktok.com/@tatemcrae/video/7107337212743830830",
    "https://www.tiktok.com/@moxypatch/video/7206382937372134662",
    "https://www.tiktok.com/@pokemonlife22/video/7059698374567611694",
    "https://www.tiktok.com/@leenabhushan/video/6748451240264420610",
]

out = tempfile.mkdtemp()
for q in ("720", "best"):
    for url in URLS:
        opts = Y.build_opts(q, out, False)
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=(q == "720"))
            fmts = info.get("formats") or []
            print(f"=== [{q}] {url}")
            for f in fmts:
                print(f"     {f.get('format_id'):<28} {str(f.get('width'))+'x'+str(f.get('height')):<10} "
                      f"pref={f.get('preference')} note={f.get('format_note')}")
            chosen = info.get("format_id")
            notes = [f.get("format_note") or "" for f in fmts if f.get("format_id") in (chosen or "").split("+")]
            wm = any("watermark" in n for n in notes)
            print(f"  CHOSEN: {chosen}  {info.get('width')}x{info.get('height')}  "
                  f"WATERMARKED={wm}  any_clean_available="
                  f"{any('watermark' not in (f.get('format_note') or '') for f in fmts if f.get('vcodec') != 'none')}")
        except Exception as e:  # noqa: BLE001
            print(f"=== [{q}] {url}\n  ERROR {Y.clean_error(e)[:200]}")
