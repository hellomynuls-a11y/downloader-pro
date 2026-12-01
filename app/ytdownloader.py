"""
Downloader Pro - an IDM-style video downloader for Windows.
Developed by Mynul Hasan.  Copyright (c) 2026 Mynul Hasan. All rights reserved.

* Desktop window with a download queue (pause / resume / cancel)
* Runs a tiny local server on 127.0.0.1:9614 so the Chrome extension
  can send videos to it
* Uses yt-dlp + ffmpeg + deno (bundled by the installer)
"""

import ctypes
import glob
import json
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import tkinter.font as tkfont

import yt_dlp
from yt_dlp.utils import DownloadCancelled

import boost

boost.install()

APP_NAME = "Downloader Pro"
APP_ID = "DownloaderPro"
OLD_APP_ID = "YTDownloader"
DEVELOPER = "Mynul Hasan"
COPYRIGHT = "\u00a9 2026 Mynul Hasan. All rights reserved."
VERSION = "1.0.0"
PORT = 9614
REPO_URL = "https://github.com/hellomynuls-a11y/downloader-pro"

IS_WIN = sys.platform.startswith("win")

# ----------------------------------------------------------------- paths


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def resource_dir():
    return getattr(sys, "_MEIPASS", app_dir())


def data_dir():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    d = os.path.join(base, APP_ID)
    old = os.path.join(base, OLD_APP_ID)
    if not os.path.isdir(d) and os.path.isdir(old):
        # carry over settings / download list from the old "YT Downloader" name
        import shutil
        try:
            shutil.copytree(old, d)
        except OSError:
            pass
    os.makedirs(d, exist_ok=True)
    return d


def find_tool(name):
    """Find a bundled helper (ffmpeg / deno) next to the exe, else on PATH."""
    exe = name + (".exe" if IS_WIN else "")
    for d in (os.path.join(app_dir(), "bin"), app_dir(),
              os.path.join(resource_dir(), "bin")):
        p = os.path.join(d, exe)
        if os.path.isfile(p):
            return p
    from shutil import which
    return which(name)


FFMPEG = find_tool("ffmpeg")
DENO = find_tool("deno")

SETTINGS_FILE = os.path.join(data_dir(), "settings.json")
JOBS_FILE = os.path.join(data_dir(), "downloads.json")
COOKIE_DIR = os.path.join(data_dir(), "cookies")
COOKIE_FILE = os.path.join(data_dir(), "cookies.txt")


def registrable_domain(host):
    """youtube.com from www.youtube.com, youtu.be stays youtu.be."""
    host = (host or "").lower().strip().split(":")[0]
    parts = [p for p in host.split(".") if p]
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def save_cookies(host, text):
    """Store cookies for one site and rebuild the combined cookies.txt."""
    os.makedirs(COOKIE_DIR, exist_ok=True)
    key = registrable_domain(host) or "site"
    key = {"youtu.be": "youtube.com", "fb.watch": "facebook.com"}.get(key, key)
    safe = "".join(c if c.isalnum() or c in ".-" else "_" for c in key)
    body = "\n".join(l for l in (text or "").splitlines() if l and not l.startswith("#"))
    path = os.path.join(COOKIE_DIR, safe + ".txt")
    if body.strip():
        with open(path, "w", encoding="utf-8") as f:
            f.write(body + "\n")
    combined = ["# Netscape HTTP Cookie File", "# Saved by Downloader Pro from your browser"]
    for fn in sorted(os.listdir(COOKIE_DIR)):
        if fn.endswith(".txt"):
            try:
                with open(os.path.join(COOKIE_DIR, fn), encoding="utf-8") as f:
                    combined.append(f.read().rstrip("\n"))
            except OSError:
                pass
    with open(COOKIE_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(combined) + "\n")
    return key


def have_cookies():
    try:
        return os.path.getsize(COOKIE_FILE) > 80
    except OSError:
        return False


def default_download_dir():
    d = os.path.join(os.path.expanduser("~"), "Downloads", "Downloader Pro")
    return d


DEFAULT_SETTINGS = {
    "download_dir": default_download_dir(),
    "max_concurrent": 3,
    "default_quality": "1080",
    "subtitles": False,
    "speed_boost": "boost",
    "start_with_windows": False,
}


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            s.update(json.load(f))
    except Exception:
        pass
    return s


def save_settings(s):
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=2)
    except Exception:
        pass


# ------------------------------------------------------------- qualities

QUALITIES = [
    ("best", "Best available"),
    ("2160", "2160p (4K)"),
    ("1440", "1440p (2K)"),
    ("1080", "1080p (Full HD)"),
    ("720", "720p (HD)"),
    ("480", "480p"),
    ("360", "360p"),
    ("240", "240p"),
    ("144", "144p"),
    ("mp3", "Audio only - MP3"),
    ("m4a", "Audio only - M4A"),
]
QUALITY_LABEL = dict(QUALITIES)

BOOST_MODES = [
    ("off", "Normal (1 connection)", 1),
    ("boost", "Boost (8 connections)", 8),
    ("max", "Max (16 connections)", 16),
]
BOOST_LABEL = {k: l for k, l, _ in BOOST_MODES}
BOOST_CONNS = {k: n for k, _, n in BOOST_MODES}
LABEL_QUALITY = {v: k for k, v in QUALITIES}


def human_size(n):
    if not n:
        return ""
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024


def human_eta(s):
    if s is None:
        return ""
    s = int(s)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def base_opts():
    o = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "windowsfilenames": True,
        "retries": 10,
        "fragment_retries": 10,
        "concurrent_fragment_downloads": 4,
        "continuedl": True,
        "remote_components": ["ejs:github"],
    }
    if FFMPEG:
        o["ffmpeg_location"] = FFMPEG
    if DENO:
        o["js_runtimes"] = {"deno": {"path": DENO}}
    if have_cookies():
        o["cookiefile"] = COOKIE_FILE
    return o


def build_opts(quality, folder, subtitles, speed="boost"):
    o = base_opts()
    n = BOOST_CONNS.get(speed, 8)
    o["boost_connections"] = n
    o["concurrent_fragment_downloads"] = max(4, n)
    if n <= 1:
        # single connection: ask in 10 MB pieces so sites cannot slow it down
        o["http_chunk_size"] = 10 * 1024 * 1024
    o["outtmpl"] = os.path.join(folder, "%(title).180B.%(ext)s")
    if quality in ("mp3", "m4a"):
        o["format"] = "ba[ext=m4a]/ba/b" if quality == "m4a" else "ba/b"
        o["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": quality,
            "preferredquality": "192",
        }]
    else:
        o["format"] = "bv*+ba/b"
        res = "res" if quality == "best" else f"res:{quality}"
        o["format_sort"] = [res, "vcodec:h264", "acodec:m4a"]
        o["merge_output_format"] = "mp4"
        if subtitles:
            o["writesubtitles"] = True
            o["subtitleslangs"] = ["en.*", "bn.*"]
            o["postprocessors"] = [{"key": "FFmpegSubtitlesConvertor", "format": "srt"}]
    return o


# ------------------------------------------------------------- downloads

class StopSignal(DownloadCancelled):
    msg = "Stopped by user"


class Job:
    FIELDS = ("id", "url", "title", "quality", "status", "progress", "size",
              "filename", "error", "created", "folder", "also_mp3", "mp3_file")

    def __init__(self, url, quality, folder, title=None, also_mp3=False):
        self.id = uuid.uuid4().hex[:12]
        self.also_mp3 = bool(also_mp3) and quality not in ("mp3", "m4a")
        self.mp3_file = ""
        self.url = url
        self.title = title or url
        self.quality = quality
        self.folder = folder
        self.status = "Queued"
        self.progress = 0.0
        self.size = 0
        self.speed = None
        self.eta = None
        self.filename = ""
        self.error = ""
        self.created = time.time()
        self.stop = None  # "pause" | "cancel"
        self.tmpfiles = set()
        self.thread = None

    def to_dict(self):
        d = {k: getattr(self, k) for k in self.FIELDS}
        d["speed"] = self.speed
        d["eta"] = self.eta
        return d

    @classmethod
    def from_dict(cls, d):
        j = cls(d["url"], d.get("quality", "best"), d.get("folder") or default_download_dir())
        for k in cls.FIELDS:
            if k in d:
                setattr(j, k, d[k])
        if j.status == "Converting to MP3":
            j.status = "Completed"
        if j.status not in ("Completed", "Error", "Canceled"):
            j.status = "Paused"
        return j

    @property
    def active(self):
        return self.status in ("Downloading", "Processing", "Starting")


class Manager:
    def __init__(self, settings, notify):
        self.settings = settings
        self.notify = notify  # callable(title, message)
        self.lock = threading.RLock()
        self.jobs = []
        self._dirty = True
        self._load()

    # persistence
    def _load(self):
        try:
            with open(JOBS_FILE, encoding="utf-8") as f:
                self.jobs = [Job.from_dict(d) for d in json.load(f)]
        except Exception:
            self.jobs = []

    def save(self):
        with self.lock:
            data = [j.to_dict() for j in self.jobs]
        try:
            with open(JOBS_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1)
        except Exception:
            pass

    def get(self, jid):
        with self.lock:
            for j in self.jobs:
                if j.id == jid:
                    return j
        return None

    # adding
    def add(self, url, quality=None, playlist=False, also_mp3=False):
        url = (url or "").strip()
        if not url.startswith("http"):
            raise ValueError("Please enter a valid video link")
        quality = quality or self.settings["default_quality"]
        folder = self.settings["download_dir"]
        os.makedirs(folder, exist_ok=True)
        if playlist and "list=" in url:
            entries = self._expand_playlist(url)
            sub = entries["title"] or "Playlist"
            folder = os.path.join(folder, sanitize(sub))
            os.makedirs(folder, exist_ok=True)
            jobs = [Job(u, quality, folder, t, also_mp3) for u, t in entries["items"]]
        else:
            jobs = [Job(url, quality, folder, also_mp3=also_mp3)]
        with self.lock:
            self.jobs.extend(jobs)
            self._dirty = True
        self.schedule()
        return jobs

    def _expand_playlist(self, url):
        o = base_opts()
        o.update({"noplaylist": False, "extract_flat": "in_playlist"})
        with yt_dlp.YoutubeDL(o) as ydl:
            info = ydl.extract_info(url, download=False)
        items = []
        for e in info.get("entries") or []:
            if not e:
                continue
            u = e.get("url") or ("https://www.youtube.com/watch?v=" + e.get("id", ""))
            if u.startswith("http"):
                items.append((u, e.get("title") or u))
        if not items:
            raise ValueError("No videos found in this playlist")
        return {"title": info.get("title"), "items": items}

    # scheduling
    def schedule(self):
        with self.lock:
            running = sum(1 for j in self.jobs if j.active)
            limit = max(1, int(self.settings.get("max_concurrent", 3)))
            for j in self.jobs:
                if running >= limit:
                    break
                if j.status == "Queued":
                    j.status = "Starting"
                    j.stop = None
                    j.thread = threading.Thread(target=self._run, args=(j,), daemon=True)
                    j.thread.start()
                    running += 1
            self._dirty = True

    def _run(self, job):
        def hook(d):
            if job.stop:
                raise StopSignal()
            info = d.get("info_dict") or {}
            if info.get("title") and job.title == job.url:
                job.title = info["title"]
            for k in ("tmpfilename", "filename"):
                if d.get(k):
                    job.tmpfiles.add(d[k])
            if d["status"] == "downloading":
                job.status = "Downloading"
                done = d.get("downloaded_bytes") or 0
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                # combine video + audio parts into one progress figure
                parts = info.get("requested_formats") or []
                sizes = [p.get("filesize") or p.get("filesize_approx") or 0 for p in parts]
                if len(parts) > 1 and all(sizes):
                    idx = next((i for i, p in enumerate(parts)
                                if p.get("format_id") == info.get("format_id")), 0)
                    grand = sum(sizes)
                    job.size = grand
                    job.progress = min(99.9, 100.0 * (sum(sizes[:idx]) + done) / grand)
                else:
                    if total:
                        job.size = total
                        job.progress = min(99.9, 100.0 * done / total)
                job.speed = d.get("speed")
                job.eta = d.get("eta")
            elif d["status"] == "finished":
                job.speed = None
                job.eta = None
            self._dirty = True

        def pphook(d):
            if d["status"] == "started":
                job.status = "Processing"
                job.speed = None
                job.eta = None
                self._dirty = True
            fp = (d.get("info_dict") or {}).get("filepath")
            if fp:
                job.filename = fp

        opts = build_opts(job.quality, job.folder, self.settings.get("subtitles"),
                          self.settings.get("speed_boost", "boost"))
        opts["progress_hooks"] = [hook]
        opts["postprocessor_hooks"] = [pphook]
        try:
            os.makedirs(job.folder, exist_ok=True)
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(job.url, download=True)
                if info:
                    job.title = info.get("title") or job.title
                    fp = None
                    if info.get("requested_downloads"):
                        fp = info["requested_downloads"][-1].get("filepath")
                    job.filename = fp or job.filename or ydl.prepare_filename(info)
                    if job.filename and os.path.exists(job.filename):
                        job.size = os.path.getsize(job.filename)
            job.progress = 100.0
            job.error = ""
            if job.also_mp3 and job.filename and os.path.exists(job.filename):
                self._to_mp3(job)
            job.status = "Completed"
            self.notify("Download complete", job.title)
        except Exception as e:  # noqa: BLE001
            if job.stop == "pause":
                job.status = "Paused"
            elif job.stop == "cancel":
                job.status = "Canceled"
                job.progress = 0
                self._cleanup(job)
            else:
                job.status = "Error"
                job.error = clean_error(e)
        finally:
            job.speed = None
            job.eta = None
            job.stop = None
            self._dirty = True
            self.save()
            self.schedule()

    def _to_mp3(self, job):
        """Convert the downloaded video file to an MP3 next to it (video is kept)."""
        if not FFMPEG:
            job.error = "ffmpeg is missing, cannot make MP3"
            return False
        src = job.filename
        dst = os.path.splitext(src)[0] + ".mp3"
        job.status = "Converting to MP3"
        self._dirty = True
        flags = 0x08000000 if IS_WIN else 0  # CREATE_NO_WINDOW
        r = subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-i", src,
                            "-vn", "-c:a", "libmp3lame", "-b:a", "192k", dst],
                           capture_output=True, creationflags=flags)
        if r.returncode == 0 and os.path.exists(dst):
            job.mp3_file = dst
            return True
        job.error = "MP3 conversion failed: " + r.stderr.decode("utf-8", "ignore")[-200:]
        return False

    def convert_mp3(self, jid, done=None):
        """Make an MP3 from an already downloaded video (runs in background)."""
        j = self.get(jid)
        if not j or j.status != "Completed" or j.quality in ("mp3", "m4a"):
            return False
        if not (j.filename and os.path.exists(j.filename)):
            return False

        def work():
            ok = self._to_mp3(j)
            j.status = "Completed"
            self._dirty = True
            self.save()
            if ok:
                self.notify("MP3 ready", os.path.basename(j.mp3_file))
            if done:
                done(j, ok)

        threading.Thread(target=work, daemon=True).start()
        return True

    def _cleanup(self, job):
        for f in list(job.tmpfiles):
            for cand in glob.glob(glob.escape(f) + "*"):
                if cand.endswith((".part", ".ytdl")) or ".part-Frag" in cand or cand == f:
                    try:
                        os.remove(cand)
                    except OSError:
                        pass
        job.tmpfiles.clear()

    # controls
    def pause(self, jid):
        j = self.get(jid)
        if not j:
            return
        if j.active:
            j.stop = "pause"
        elif j.status == "Queued":
            j.status = "Paused"
        self._dirty = True

    def resume(self, jid):
        j = self.get(jid)
        if j and j.status in ("Paused", "Error", "Canceled"):
            j.status = "Queued"
            j.error = ""
            self.schedule()

    def cancel(self, jid):
        j = self.get(jid)
        if not j:
            return
        if j.active:
            j.stop = "cancel"
        elif j.status in ("Queued", "Paused", "Error"):
            j.status = "Canceled"
            j.progress = 0
            self._cleanup(j)
        self._dirty = True

    def remove(self, jid):
        j = self.get(jid)
        if not j:
            return
        if j.active:
            j.stop = "cancel"
        with self.lock:
            self.jobs = [x for x in self.jobs if x.id != jid]
            self._dirty = True
        self.save()

    def clear_finished(self):
        with self.lock:
            self.jobs = [j for j in self.jobs if j.status not in ("Completed", "Canceled")]
            self._dirty = True
        self.save()

    def stop_all(self):
        with self.lock:
            for j in self.jobs:
                if j.active:
                    j.stop = "pause"

    # info for the extension
    def video_info(self, url):
        o = base_opts()
        with yt_dlp.YoutubeDL(o) as ydl:
            info = ydl.extract_info(url, download=False)
        fmts = info.get("formats") or []
        audio = [f for f in fmts if f.get("vcodec") == "none" and f.get("acodec") != "none"]
        best_audio = max((f.get("filesize") or f.get("filesize_approx") or 0 for f in audio
                          if f.get("ext") == "m4a"), default=0)
        heights = {}
        for f in fmts:
            h = f.get("height")
            if not h or f.get("vcodec") in (None, "none"):
                continue
            size = f.get("filesize") or f.get("filesize_approx") or 0
            # prefer the h264 size since that is what we download for <=1080
            key = min((int(q) for q, _ in QUALITIES if q.isdigit() and int(q) >= h),
                      default=None)
            if key is None:
                key = 2160
            heights.setdefault(key, 0)
            heights[key] = max(heights[key], size)
        options = []
        for q, label in QUALITIES:
            if q.isdigit() and int(q) in heights:
                s = heights[int(q)]
                options.append({"quality": q, "label": label,
                                "size": human_size(s + best_audio) if s else ""})
        options.append({"quality": "mp3", "label": "Audio - MP3",
                        "size": human_size(best_audio * 1.4) if best_audio else ""})
        options.append({"quality": "m4a", "label": "Audio - M4A",
                        "size": human_size(best_audio) if best_audio else ""})
        return {
            "title": info.get("title"),
            "thumbnail": info.get("thumbnail"),
            "duration": info.get("duration"),
            "channel": info.get("channel") or info.get("uploader"),
            "options": options,
        }


def sanitize(name):
    bad = '<>:"/\\|?*'
    return "".join("_" if c in bad else c for c in name).strip(" .")[:120] or "Playlist"


def clean_error(e):
    msg = str(e).replace("ERROR: ", "")
    if "\x1b[" in msg:
        import re
        msg = re.sub(r"\x1b\[[0-9;]*m", "", msg)
    low = msg.lower()
    if "sign in to confirm" in low or ("login required" in low) or "rate-limit" in low \
            or "requested content is not available" in low or "age" in low and "confirm" in low:
        msg = ("This video needs you to be logged in. Open the site in Chrome, log in, "
               "then click the extension's 'Sync my logins' once and try again.")
    return msg.strip()[:300]


# ------------------------------------------------------------ local server

def make_server(manager, ui_queue):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _origin_ok(self):
            origin = self.headers.get("Origin")
            return (not origin) or origin.startswith("chrome-extension://") \
                or origin.startswith("moz-extension://")

        def _send(self, code, obj):
            body = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            origin = self.headers.get("Origin")
            if origin and self._origin_ok():
                self.send_header("Access-Control-Allow-Origin", origin)
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            self.send_response(204)
            if self._origin_ok() and self.headers.get("Origin"):
                self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Allow-Private-Network", "true")
            self.end_headers()

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if not n:
                return {}
            return json.loads(self.rfile.read(n).decode("utf-8") or "{}")

        def do_GET(self):
            if not self._origin_ok():
                return self._send(403, {"error": "forbidden"})
            u = urlparse(self.path)
            q = parse_qs(u.query)
            try:
                if u.path == "/ping":
                    return self._send(200, {"app": APP_ID, "version": VERSION,
                                            "has_cookies": have_cookies()})
                if u.path == "/info":
                    return self._send(200, manager.video_info(q.get("url", [""])[0]))
                if u.path == "/jobs":
                    with manager.lock:
                        jobs = [j.to_dict() for j in manager.jobs[-30:]]
                    return self._send(200, {"jobs": list(reversed(jobs))})
                return self._send(404, {"error": "not found"})
            except Exception as e:  # noqa: BLE001
                return self._send(500, {"error": clean_error(e)})

        def do_POST(self):
            if not self._origin_ok():
                return self._send(403, {"error": "forbidden"})
            u = urlparse(self.path)
            try:
                data = self._body()
                if u.path == "/download":
                    jobs = manager.add(data.get("url"), data.get("quality"),
                                       bool(data.get("playlist")))
                    ui_queue.put(("added", len(jobs)))
                    return self._send(200, {"ok": True, "count": len(jobs)})
                if u.path == "/control":
                    action = data.get("action")
                    fn = {"pause": manager.pause, "resume": manager.resume,
                          "cancel": manager.cancel, "remove": manager.remove}.get(action)
                    if fn:
                        fn(data.get("id"))
                    return self._send(200, {"ok": True})
                if u.path == "/cookies":
                    sites = data.get("sites") or []
                    if data.get("host") and data.get("cookies"):
                        sites = [{"host": data["host"], "cookies": data["cookies"]}]
                    saved = []
                    for it in sites:
                        if it.get("cookies"):
                            saved.append(save_cookies(it.get("host", ""), it["cookies"]))
                    ui_queue.put(("cookies", saved))
                    return self._send(200, {"ok": True, "saved": saved})
                if u.path == "/show":
                    ui_queue.put(("show", None))
                    return self._send(200, {"ok": True})
                return self._send(404, {"error": "not found"})
            except Exception as e:  # noqa: BLE001
                return self._send(400, {"error": clean_error(e)})

    return ThreadingHTTPServer(("127.0.0.1", PORT), Handler)


def ping_existing():
    import urllib.request
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/show", data=b"{}",
                                     method="POST")
        with urllib.request.urlopen(req, timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


# ------------------------------------------------------------ autostart

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def set_autostart(enabled):
    if not IS_WIN:
        return
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as k:
            try:
                winreg.DeleteValue(k, OLD_APP_ID)
            except FileNotFoundError:
                pass
            if enabled:
                exe = sys.executable if getattr(sys, "frozen", False) else \
                    f'{sys.executable}" "{os.path.abspath(__file__)}'
                winreg.SetValueEx(k, APP_ID, 0, winreg.REG_SZ, f'"{exe}" --minimized')
            else:
                try:
                    winreg.DeleteValue(k, APP_ID)
                except FileNotFoundError:
                    pass
    except OSError:
        pass


def get_autostart():
    if not IS_WIN:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_ID)
            return True
    except OSError:
        return False


def open_path(p):
    if not p:
        return
    if IS_WIN:
        os.startfile(p)  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p])


def reveal_file(p):
    if IS_WIN and p and os.path.exists(p):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(p)])
    else:
        open_path(os.path.dirname(p) if p else None)


# ------------------------------------------------------------------- UI

ACCENT = "#1a73e8"
BG = "#f4f6fa"


class App:
    def __init__(self, start_minimized=False):
        self.settings = load_settings()
        self.ui_queue = queue.Queue()
        self.tray = None
        self.manager = Manager(self.settings, self.notify)

        self.root = tk.Tk()
        self.root.title(f"{APP_NAME}  v{VERSION}")
        self.root.geometry("1120x620")
        self.root.minsize(980, 420)
        self.root.configure(bg=BG)
        ico = os.path.join(resource_dir(), "assets", "icon.ico")
        if IS_WIN and os.path.exists(ico):
            try:
                self.root.iconbitmap(ico)
            except tk.TclError:
                pass
        self._style()
        self._build()
        self._start_server()
        self._start_tray()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.manager.schedule()
        self.root.after(300, self._poll)
        if start_minimized and self.tray:
            self.root.withdraw()

    # ---- look
    def _style(self):
        st = ttk.Style(self.root)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        font = ("Segoe UI", 10)
        st.configure(".", font=font, background=BG)
        st.configure("TFrame", background=BG)
        st.configure("Card.TFrame", background="white")
        st.configure("TLabel", background=BG)
        st.configure("Card.TLabel", background="white")
        st.configure("Title.TLabel", background="white", font=("Segoe UI Semibold", 11))
        st.configure("Status.TLabel", background="#e8ebf2", foreground="#444",
                     padding=(10, 4))
        st.configure("TButton", padding=(12, 6), width=-6, relief="raised", background="white",
                     bordercolor="#c3c9d4", lightcolor="white", darkcolor="#c3c9d4",
                     foreground="#1f2937")
        st.map("TButton",
               background=[("pressed", "#d6e4fd"), ("active", "#e8f0fe")],
               bordercolor=[("active", ACCENT), ("focus", ACCENT)],
               foreground=[("disabled", "#9aa0a6")])
        st.configure("Accent.TButton", background=ACCENT, foreground="white",
                     font=("Segoe UI Semibold", 10), bordercolor=ACCENT, lightcolor=ACCENT,
                     darkcolor="#1558b0", padding=(18, 7))
        st.map("Accent.TButton", background=[("pressed", "#1558b0"), ("active", "#1765cc"),
                                             ("disabled", "#9bbcf0")],
               foreground=[("disabled", "white")], bordercolor=[("active", "#1558b0")])
        st.configure("Mp3.TButton", background="#7b1fa2", foreground="white",
                     font=("Segoe UI Semibold", 10), bordercolor="#7b1fa2", lightcolor="#7b1fa2",
                     darkcolor="#5e1580", padding=(14, 7))
        st.map("Mp3.TButton", background=[("pressed", "#5e1580"), ("active", "#6a1b9a"),
                                          ("disabled", "#c9a3d9")],
               foreground=[("disabled", "white")])
        st.configure("Tool.TButton", padding=(10, 5), width=-4, background="white", bordercolor="#c3c9d4",
                     lightcolor="white", darkcolor="#c3c9d4", foreground="#1f2937")
        st.map("Tool.TButton", background=[("pressed", "#d6e4fd"), ("active", "#e8f0fe")],
               bordercolor=[("active", ACCENT)])
        self.list_font = tkfont.Font(family="Segoe UI", size=10)
        st.configure("Treeview", rowheight=30, background="white", fieldbackground="white",
                     font=self.list_font,
                     bordercolor="#e1e4ea")
        st.configure("Treeview.Heading", font=("Segoe UI Semibold", 9),
                     background="#eef1f6", relief="flat", padding=(6, 5))
        st.map("Treeview", background=[("selected", "#d6e4fd")],
               foreground=[("selected", "#000")])
        st.configure("TEntry", padding=6)
        st.configure("TCombobox", padding=5)
        st.map("TCombobox", fieldbackground=[("readonly", "white")],
               selectbackground=[("readonly", "white")], selectforeground=[("readonly", "#1f2937")])
        st.configure("Card.TCheckbutton", background="white")

    def _build(self):
        r = self.root
        # --- add bar
        card = ttk.Frame(r, style="Card.TFrame", padding=14)
        card.pack(fill="x", padx=12, pady=(12, 6))
        ttk.Label(card, text="Paste a video link  (YouTube, TikTok, Facebook, Instagram, Pinterest…)", style="Title.TLabel").grid(
            row=0, column=0, columnspan=6, sticky="w", pady=(0, 8))
        self.url_var = tk.StringVar()
        self.url_entry = ttk.Entry(card, textvariable=self.url_var, font=("Segoe UI", 10))
        self.url_entry.grid(row=1, column=0, sticky="ew", ipady=2)
        self.url_entry.bind("<Return>", lambda e: self.add_download())
        ttk.Button(card, text="📋 Paste", command=self.paste, cursor="hand2").grid(
            row=1, column=1, padx=(6, 0))
        self.q_var = tk.StringVar(value=QUALITY_LABEL.get(self.settings["default_quality"],
                                                          QUALITIES[0][1]))
        qbox = ttk.Combobox(card, textvariable=self.q_var, state="readonly", width=20,
                            values=[l for _, l in QUALITIES])
        qbox.grid(row=1, column=2, padx=6)
        self.pl_var = tk.BooleanVar(value=False)
        self.mp3_var = tk.BooleanVar(value=self.settings.get("also_mp3", False))
        opts = ttk.Frame(card, style="Card.TFrame")
        opts.grid(row=1, column=3, padx=(0, 8))
        ttk.Checkbutton(opts, text="Whole playlist", variable=self.pl_var, cursor="hand2",
                        style="Card.TCheckbutton").pack(anchor="w")
        ttk.Checkbutton(opts, text="Also save MP3", variable=self.mp3_var, cursor="hand2",
                        style="Card.TCheckbutton", command=self._save_mp3_pref).pack(anchor="w")
        self.add_btn = ttk.Button(card, text="⬇  Download", style="Accent.TButton",
                                  command=self.add_download, cursor="hand2")
        self.add_btn.grid(row=1, column=4)
        self.mp3_btn = ttk.Button(card, text="🎵  MP3", style="Mp3.TButton",
                                  command=lambda: self.add_download(force_quality="mp3"),
                                  cursor="hand2")
        self.mp3_btn.grid(row=1, column=5, padx=(6, 0))
        card.columnconfigure(0, weight=1)

        # --- toolbar
        tb = ttk.Frame(r, padding=(12, 2))
        tb.pack(fill="x")

        def tool(text, cmd, side, tip=None):
            b = ttk.Button(tb, text=text, style="Tool.TButton", command=cmd, cursor="hand2")
            b.pack(side=side, padx=(0, 4) if side == "left" else (4, 0))
            return b

        tool("▶ Resume", lambda: self._each(self.manager.resume), "left")
        tool("⏸ Pause", lambda: self._each(self.manager.pause), "left")
        tool("✖ Cancel", lambda: self._each(self.manager.cancel), "left")
        tool("🗑 Remove", self.remove_selected, "left")
        tool("🎵 To MP3", self.convert_selected, "left")
        tool("🧹 Clear done", self.manager.clear_finished, "left")
        tool("ℹ About", self.show_about, "right")
        tool("⚙ Settings", self.open_settings, "right")
        tool("🧩 Extension", self.show_extension_help, "right")
        tool("📂 Folder", lambda: open_path(self.settings["download_dir"]), "right")

        # --- list
        wrap = ttk.Frame(r, padding=(12, 4, 12, 8))
        wrap.pack(fill="both", expand=True)
        cols = ("name", "quality", "size", "progress", "speed", "eta", "status")
        self.tree = ttk.Treeview(wrap, columns=cols, show="headings", selectmode="extended")
        heads = {"name": ("File name", 340, "w"), "quality": ("Quality", 105, "w"),
                 "size": ("Size", 80, "e"), "progress": ("Progress", 190, "w"),
                 "speed": ("Speed", 90, "e"), "eta": ("Time left", 75, "e"),
                 "status": ("Status", 150, "w")}
        for c in cols:
            t, w, a = heads[c]
            self.tree.heading(c, text=t, anchor=a)
            self.tree.column(c, width=w, minwidth=60 if c != "name" else 160, anchor=a,
                             stretch=(c == "name"))
        self._trim_cache = {}
        self._last_name_w = 0
        # re-trim titles when the window or a column is resized
        self.tree.bind("<Configure>", lambda e: self._mark_dirty(), add="+")
        self.tree.bind("<ButtonRelease-1>", lambda e: self._mark_dirty(), add="+")
        sb = ttk.Scrollbar(wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.tag_configure("done", foreground="#1e7e34")
        self.tree.tag_configure("error", foreground="#c62828")
        self.tree.tag_configure("muted", foreground="#888")
        self.tree.bind("<Double-1>", lambda e: self.open_selected())
        self.tree.bind("<Button-3>", self._context_menu)
        self.tree.bind("<Delete>", lambda e: self.remove_selected())

        self.menu = tk.Menu(r, tearoff=0)
        self.menu.add_command(label="Open file", command=self.open_selected)
        self.menu.add_command(label="Show in folder", command=self.reveal_selected)
        self.menu.add_command(label="Convert to MP3", command=self.convert_selected)
        self.menu.add_separator()
        self.menu.add_command(label="Resume", command=lambda: self._each(self.manager.resume))
        self.menu.add_command(label="Pause", command=lambda: self._each(self.manager.pause))
        self.menu.add_command(label="Cancel", command=lambda: self._each(self.manager.cancel))
        self.menu.add_command(label="Remove from list", command=self.remove_selected)
        self.menu.add_separator()
        self.menu.add_command(label="Copy link", command=self.copy_link)
        self.menu.add_command(label="Show error", command=self.show_error)

        self.status = ttk.Label(r, style="Status.TLabel", anchor="w")
        self.status.pack(fill="x", side="bottom")

    # ---- helpers
    def selected(self):
        return [self.manager.get(i) for i in self.tree.selection() if self.manager.get(i)]

    def _each(self, fn):
        for j in self.selected():
            fn(j.id)

    def paste(self):
        try:
            self.url_var.set(self.root.clipboard_get().strip())
        except tk.TclError:
            pass

    def _save_mp3_pref(self):
        self.settings["also_mp3"] = self.mp3_var.get()
        save_settings(self.settings)

    def convert_selected(self):
        sel = [j for j in self.selected() if j.status == "Completed"]
        if not sel:
            messagebox.showinfo(APP_NAME, "Select a completed video in the list first.")
            return
        started = 0
        for j in sel:
            if j.quality in ("mp3", "m4a"):
                continue
            if self.manager.convert_mp3(j.id):
                started += 1
        self.set_status(f"Making {started} MP3 file(s)…" if started else
                        "Nothing to convert (file missing or already audio)")

    def add_download(self, force_quality=None):
        url = self.url_var.get().strip()
        if not url:
            self.paste()
            url = self.url_var.get().strip()
        q = force_quality or LABEL_QUALITY.get(self.q_var.get(), "best")
        pl = self.pl_var.get()
        also = self.mp3_var.get() and not force_quality
        self.add_btn.state(["disabled"])
        self.mp3_btn.state(["disabled"])
        self.set_status("Getting video details…")

        def work():
            try:
                jobs = self.manager.add(url, q, pl, also)
                self.ui_queue.put(("added", len(jobs)))
                self.ui_queue.put(("clear_url", None))
            except Exception as e:  # noqa: BLE001
                self.ui_queue.put(("error", clean_error(e)))
            finally:
                self.ui_queue.put(("enable_add", None))

        threading.Thread(target=work, daemon=True).start()

    def remove_selected(self):
        sel = self.selected()
        if not sel:
            return
        active = [j for j in sel if j.active]
        if active and not messagebox.askyesno(APP_NAME, "Stop and remove the running downloads?"):
            return
        for j in sel:
            self.manager.remove(j.id)

    def open_selected(self):
        for j in self.selected()[:1]:
            if j.status == "Completed" and j.filename and os.path.exists(j.filename):
                open_path(j.filename)
            else:
                open_path(j.folder)

    def reveal_selected(self):
        for j in self.selected()[:1]:
            if j.filename and os.path.exists(j.filename):
                reveal_file(j.filename)
            else:
                open_path(j.folder)

    def copy_link(self):
        sel = self.selected()
        if sel:
            self.root.clipboard_clear()
            self.root.clipboard_append("\n".join(j.url for j in sel))

    def show_error(self):
        for j in self.selected()[:1]:
            messagebox.showinfo(APP_NAME, j.error or "No error for this download.")

    def _context_menu(self, e):
        row = self.tree.identify_row(e.y)
        if row:
            if row not in self.tree.selection():
                self.tree.selection_set(row)
            self.menu.tk_popup(e.x_root, e.y_root)

    def set_status(self, msg=None):
        active = sum(1 for j in self.manager.jobs if j.active)
        queued = sum(1 for j in self.manager.jobs if j.status == "Queued")
        speed = sum((j.speed or 0) for j in self.manager.jobs if j.active)
        base = (f"  ●  Browser link: {'ON' if self.server else 'OFF'} (port {PORT})"
                f"     Active: {active}   Queued: {queued}"
                f"     Speed: {human_size(speed) + '/s' if speed else '-'}"
                f"  ({BOOST_LABEL.get(self.settings.get('speed_boost', 'boost'), '').split(' (')[0]})"
                f"     Saving to: {self.settings['download_dir']}")
        if have_cookies():
            base += "     🔑 Browser login active"
        if not FFMPEG:
            base += "     ⚠ ffmpeg missing"
        self.status.configure(text=(f"  {msg}   |" if msg else "") + base)

    # ---- refresh loop
    def _poll(self):
        try:
            while True:
                kind, val = self.ui_queue.get_nowait()
                if kind == "added":
                    self.set_status(f"Added {val} download(s)")
                    self.show_window(focus=False)
                elif kind == "error":
                    self.set_status()
                    messagebox.showerror(APP_NAME, val)
                elif kind == "enable_add":
                    self.add_btn.state(["!disabled"])
                    self.mp3_btn.state(["!disabled"])
                elif kind == "clear_url":
                    self.url_var.set("")
                elif kind == "cookies":
                    if val:
                        self.set_status("Browser login synced for: " + ", ".join(val))
                elif kind == "show":
                    self.show_window()
                elif kind == "quit":
                    self.quit()
                    return
        except queue.Empty:
            pass
        if self.manager._dirty:
            self.manager._dirty = False
            self._refresh()
        self.root.after(400, self._poll)

    def _mark_dirty(self):
        self.manager._dirty = True

    def _fit(self, text, width):
        """Shorten text with '…' so it fits in `width` pixels."""
        key = (text, width)
        if key in self._trim_cache:
            return self._trim_cache[key]
        m = self.list_font.measure
        out = text
        if m(text) > width:
            lo, hi = 0, len(text)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if m(text[:mid].rstrip() + "…") <= width:
                    lo = mid
                else:
                    hi = mid - 1
            out = text[:lo].rstrip() + "…"
        if len(self._trim_cache) > 2000:
            self._trim_cache.clear()
        self._trim_cache[key] = out
        return out

    def _refresh(self):
        with self.manager.lock:
            jobs = list(self.manager.jobs)
        ids = [j.id for j in jobs]
        existing = set(self.tree.get_children())
        for iid in existing - set(ids):
            self.tree.delete(iid)
        for idx, j in enumerate(jobs):
            name_w = max(60, int(self.tree.column("name", "width")) - 18)
            bar_n = int(round(j.progress / 12.5))
            bar = "█" * bar_n + "░" * (8 - bar_n)
            pct = "100%" if j.progress >= 100 else f"{j.progress:.1f}%"
            status = j.status
            if j.status == "Completed" and j.mp3_file:
                status = "Completed + MP3"
            if j.status == "Error":
                status = "Error – " + (j.error[:60] if j.error else "")
            qual = QUALITY_LABEL.get(j.quality, j.quality).split(" (")[0]
            qual = qual.replace("Audio only - ", "")
            if j.also_mp3:
                qual += " + MP3"
            status_w = max(40, int(self.tree.column("status", "width")) - 12)
            vals = (self._fit(j.title, name_w), self._fit(qual, int(self.tree.column("quality", "width")) - 12),
                    human_size(j.size), f"{pct:>6}  {bar}",
                    (human_size(j.speed) + "/s") if j.speed else "",
                    human_eta(j.eta), self._fit(status, status_w))
            tag = ("done",) if j.status == "Completed" else ("error",) if j.status == "Error" \
                else ("muted",) if j.status in ("Paused", "Canceled", "Queued") else ()
            if j.id in existing:
                self.tree.item(j.id, values=vals, tags=tag)
                if self.tree.index(j.id) != idx:
                    self.tree.move(j.id, "", idx)
            else:
                self.tree.insert("", idx, iid=j.id, values=vals, tags=tag)
        self.set_status()

    # ---- server / tray
    def _start_server(self):
        self.server = None
        try:
            self.server = make_server(self.manager, self.ui_queue)
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
        except OSError:
            self.server = None

    def _start_tray(self):
        try:
            import pystray
            from PIL import Image
        except Exception:
            return
        png = os.path.join(resource_dir(), "assets", "icon.png")
        try:
            img = Image.open(png)
        except Exception:
            img = Image.new("RGB", (64, 64), ACCENT)
        menu = pystray.Menu(
            pystray.MenuItem("Open Downloader Pro", lambda: self.ui_queue.put(("show", None)),
                             default=True),
            pystray.MenuItem("Quit", lambda: self.ui_queue.put(("quit", None))),
        )
        self.tray = pystray.Icon(APP_ID, img, APP_NAME, menu)
        try:
            self.tray.run_detached()
        except Exception:
            self.tray = None

    def notify(self, title, msg):
        if self.tray:
            try:
                self.tray.notify(msg[:200], title)
            except Exception:
                pass

    def show_window(self, focus=True):
        self.root.deiconify()
        if focus:
            self.root.lift()
            self.root.attributes("-topmost", True)
            self.root.after(200, lambda: self.root.attributes("-topmost", False))
            self.root.focus_force()

    def on_close(self):
        if self.tray:
            self.root.withdraw()
            if not self.settings.get("_tray_hint_shown"):
                self.settings["_tray_hint_shown"] = True
                save_settings(self.settings)
                self.notify(APP_NAME, "Still running in the tray so the Chrome button keeps "
                            "working. Right-click the tray icon to quit.")
        else:
            self.quit()

    def quit(self):
        self.manager.stop_all()
        time.sleep(0.3)
        self.manager.save()
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
        if self.server:
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        self.root.destroy()

    # ---- dialogs
    def open_settings(self):
        s = self.settings
        w = tk.Toplevel(self.root)
        w.title("Settings")
        w.configure(bg="white")
        w.transient(self.root)
        w.resizable(False, False)
        f = ttk.Frame(w, style="Card.TFrame", padding=18)
        f.pack(fill="both", expand=True)

        ttk.Label(f, text="Download folder", style="Card.TLabel").grid(row=0, column=0, sticky="w")
        dir_var = tk.StringVar(value=s["download_dir"])
        ttk.Entry(f, textvariable=dir_var, width=48).grid(row=1, column=0, sticky="ew")
        ttk.Button(f, text="Browse…", command=lambda: dir_var.set(
            filedialog.askdirectory(initialdir=dir_var.get()) or dir_var.get())).grid(
            row=1, column=1, padx=(6, 0))

        ttk.Label(f, text="Default quality", style="Card.TLabel").grid(row=2, column=0, sticky="w",
                                                                       pady=(14, 0))
        q_var = tk.StringVar(value=QUALITY_LABEL.get(s["default_quality"], QUALITIES[0][1]))
        ttk.Combobox(f, textvariable=q_var, state="readonly",
                     values=[l for _, l in QUALITIES]).grid(row=3, column=0, sticky="w")

        ttk.Label(f, text="Downloads at the same time", style="Card.TLabel").grid(
            row=4, column=0, sticky="w", pady=(14, 0))
        n_var = tk.IntVar(value=s["max_concurrent"])
        ttk.Spinbox(f, from_=1, to=8, textvariable=n_var, width=6).grid(row=5, column=0, sticky="w")

        ttk.Label(f, text="Speed boost (more connections = faster on slow sites)",
                  style="Card.TLabel").grid(row=6, column=0, sticky="w", pady=(14, 0))
        b_var = tk.StringVar(value=BOOST_LABEL.get(s.get("speed_boost", "boost")))
        ttk.Combobox(f, textvariable=b_var, state="readonly", width=26,
                     values=[l for _, l, _ in BOOST_MODES]).grid(row=7, column=0, sticky="w")
        sub_var = tk.BooleanVar(value=s.get("subtitles", False))
        ttk.Checkbutton(f, text="Also download subtitles (English / Bangla, if available)",
                        variable=sub_var, style="Card.TCheckbutton").grid(
            row=8, column=0, columnspan=2, sticky="w", pady=(14, 0))
        auto_var = tk.BooleanVar(value=get_autostart())
        ttk.Checkbutton(f, text="Start with Windows (keeps the Chrome button working)",
                        variable=auto_var, style="Card.TCheckbutton").grid(
            row=9, column=0, columnspan=2, sticky="w", pady=(6, 0))

        def save():
            s["download_dir"] = dir_var.get().strip() or default_download_dir()
            s["default_quality"] = LABEL_QUALITY.get(q_var.get(), "1080")
            try:
                s["max_concurrent"] = max(1, min(8, int(n_var.get())))
            except (tk.TclError, ValueError):
                pass
            s["subtitles"] = sub_var.get()
            s["speed_boost"] = next((k for k, l, _ in BOOST_MODES if l == b_var.get()), "boost")
            s["start_with_windows"] = auto_var.get()
            set_autostart(auto_var.get())
            save_settings(s)
            self.q_var.set(QUALITY_LABEL[s["default_quality"]])
            self.manager.schedule()
            self.set_status("Settings saved")
            w.destroy()

        btns = ttk.Frame(f, style="Card.TFrame")
        btns.grid(row=10, column=0, columnspan=2, sticky="e", pady=(18, 0))
        ttk.Button(btns, text="Cancel", command=w.destroy).pack(side="right")
        ttk.Button(btns, text="Save", style="Accent.TButton", command=save).pack(
            side="right", padx=(0, 6))
        w.grab_set()

    def show_extension_help(self):
        ext = os.path.join(app_dir(), "extension")
        if not os.path.isdir(ext):
            ext = os.path.join(resource_dir(), "extension")
        w = tk.Toplevel(self.root)
        w.title("Add the Chrome extension")
        w.configure(bg="white")
        w.transient(self.root)
        w.resizable(False, False)
        f = ttk.Frame(w, style="Card.TFrame", padding=18)
        f.pack(fill="both", expand=True)
        steps = (
            "1.  Open Chrome and go to:  chrome://extensions   (copied for you)\n"
            "2.  Turn ON  'Developer mode'  (top-right corner).\n"
            "3.  Click  'Load unpacked'  and choose this folder:\n"
            f"        {ext}\n"
            "4.  Open any YouTube video – a blue  'Download'  button appears\n"
            "     under the video. Keep this app running (it lives in the tray).\n\n"
            "For Instagram / locked Facebook videos, or when YouTube asks to sign in:\n"
            "log in to that site in Chrome, click the Downloader Pro extension icon,\n"
            "and press  'Sync my logins'  once.  🔑 Browser login active will show below."
        )
        ttk.Label(f, text="Chrome extension setup", style="Title.TLabel").pack(anchor="w")
        ttk.Label(f, text=steps, style="Card.TLabel", justify="left").pack(anchor="w", pady=10)
        b = ttk.Frame(f, style="Card.TFrame")
        b.pack(anchor="e")
        ttk.Button(b, text="Open extension folder", style="Accent.TButton",
                   command=lambda: open_path(ext)).pack(side="left", padx=(0, 6))
        ttk.Button(b, text="Close", command=w.destroy).pack(side="left")
        self.root.clipboard_clear()
        self.root.clipboard_append("chrome://extensions")

    def show_about(self):
        w = tk.Toplevel(self.root)
        w.title("About " + APP_NAME)
        w.configure(bg="white")
        w.transient(self.root)
        w.resizable(False, False)
        f = ttk.Frame(w, style="Card.TFrame", padding=(36, 24))
        f.pack(fill="both", expand=True)
        try:
            from PIL import Image, ImageTk
            img = Image.open(os.path.join(resource_dir(), "assets", "icon.png")).resize((88, 88))
            self._about_img = ImageTk.PhotoImage(img)
            ttk.Label(f, image=self._about_img, style="Card.TLabel").pack()
        except Exception:
            pass
        ttk.Label(f, text=APP_NAME, style="Card.TLabel",
                  font=("Segoe UI Semibold", 18)).pack(pady=(10, 0))
        ttk.Label(f, text=f"Version {VERSION}", style="Card.TLabel",
                  foreground="#666").pack()
        ttk.Label(f, text=f"Developed by {DEVELOPER}", style="Card.TLabel").pack(pady=(14, 0))
        ttk.Label(f, text=COPYRIGHT, style="Card.TLabel", foreground="#666").pack(pady=(2, 16))
        ttk.Button(f, text="Close", style="Accent.TButton", command=w.destroy).pack()
        w.grab_set()

    def run(self, show_hints=True):
        if not self.server and show_hints:
            messagebox.showwarning(
                APP_NAME, f"Port {PORT} is busy, so the Chrome button will not work.\n"
                          "Close other copies of Downloader Pro and restart.")
        if show_hints and not self.settings.get("_ext_hint_shown"):
            self.settings["_ext_hint_shown"] = True
            save_settings(self.settings)
            self.root.after(800, self.show_extension_help)
        self.set_status()
        self.root.mainloop()


def main():
    # A windowed .exe has no console: send output to a log file instead of nowhere
    if sys.stdout is None or sys.stderr is None:
        try:
            log = open(os.path.join(data_dir(), "log.txt"), "a", encoding="utf-8", buffering=1)
        except OSError:
            log = open(os.devnull, "w")
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log
    if IS_WIN:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass
    # single instance: if already running, bring it to front and quit
    if ping_existing():
        return
    minimized = "--minimized" in sys.argv
    App(start_minimized=minimized).run(show_hints=not minimized)


if __name__ == "__main__":
    main()
