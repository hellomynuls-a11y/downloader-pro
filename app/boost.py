"""
Speed Boost - IDM-style multi-connection downloading for yt-dlp.

A file is split into small chunks that several connections download at the
same time. Progress, pause and resume keep working: finished chunks are
remembered in a small "<file>.part.boost.ytdl" file, so a paused download
continues where it stopped.

It plugs into yt-dlp's normal HTTP downloader and is only used when the
`boost_connections` option is > 1 and the server supports byte ranges.
Anything unexpected falls back to yt-dlp's own single-connection download.
"""

import json
import os
import queue
import threading
import time

from yt_dlp.downloader.http import HttpFD
from yt_dlp.networking import Request

MIN_SIZE = 3 * 1024 * 1024  # smaller files are not worth splitting
_original_real_download = HttpFD.real_download


class _Abort(Exception):
    pass


def _probe_size(fd, url, headers):
    """Return total size if the server supports ranges, else None."""
    h = dict(headers)
    h["Range"] = "bytes=0-0"
    with fd.ydl.urlopen(Request(url, headers=h)) as r:
        cr = r.headers.get("Content-Range") or ""
        r.read()
        if r.status == 206 and "/" in cr:
            total = cr.rsplit("/", 1)[1].strip()
            if total.isdigit():
                return int(total)
    return None


def _boost_download(self, filename, info_dict, conns):
    url = info_dict["url"]
    headers = dict(info_dict.get("http_headers") or {})
    total = info_dict.get("filesize") or None
    try:
        probed = _probe_size(self, url, headers)
    except Exception:  # noqa: BLE001
        probed = None
    if not probed:
        return None  # no range support -> use normal download
    total = probed
    if total < MIN_SIZE:
        return None

    tmp = self.temp_name(filename)
    state_file = tmp + ".boost.ytdl"
    chunk = max(1 << 20, min(8 << 20, total // (conns * 4)))
    chunks = [(i, s, min(s + chunk, total) - 1) for i, s in enumerate(range(0, total, chunk))]

    done = set()
    if os.path.exists(tmp) and os.path.exists(state_file):
        try:
            with open(state_file, encoding="utf-8") as f:
                st = json.load(f)
            if st.get("total") == total and st.get("chunk") == chunk:
                done = set(st.get("done", []))
        except (OSError, ValueError):
            done = set()
    if not done or not os.path.exists(tmp) or os.path.getsize(tmp) != total:
        done = set()
        with open(tmp, "wb") as f:
            f.truncate(total)

    self.report_destination(filename)
    lock = threading.Lock()
    stop = threading.Event()
    errors = []
    got = [sum(e - s + 1 for i, s, e in chunks if i in done)]
    work = queue.Queue()
    for c in chunks:
        if c[0] not in done:
            work.put(c)

    def save_state():
        try:
            with open(state_file, "w", encoding="utf-8") as f:
                json.dump({"total": total, "chunk": chunk, "done": sorted(done)}, f)
        except OSError:
            pass

    def worker():
        with open(tmp, "r+b") as out:
            while not stop.is_set():
                try:
                    idx, s, e = work.get_nowait()
                except queue.Empty:
                    return
                pos, tries = s, 0
                while pos <= e and not stop.is_set():
                    h = dict(headers)
                    h["Range"] = f"bytes={pos}-{e}"
                    try:
                        with self.ydl.urlopen(Request(url, headers=h)) as r:
                            if r.status != 206:
                                raise _Abort(f"server ignored range (HTTP {r.status})")
                            while pos <= e:
                                if stop.is_set():
                                    return
                                data = r.read(min(256 * 1024, e - pos + 1))
                                if not data:
                                    break
                                out.seek(pos)
                                out.write(data)
                                pos += len(data)
                                with lock:
                                    got[0] += len(data)
                    except _Abort as ex:
                        errors.append(str(ex))
                        stop.set()
                        return
                    except Exception as ex:  # noqa: BLE001 - network hiccup, retry
                        tries += 1
                        if tries > 5:
                            errors.append(f"chunk {idx}: {ex}")
                            stop.set()
                            return
                        time.sleep(min(2 * tries, 8))
                if pos > e:
                    with lock:
                        done.add(idx)

    threads = [threading.Thread(target=worker, daemon=True)
               for _ in range(min(conns, max(1, work.qsize())))]
    for t in threads:
        t.start()

    start = time.time()
    samples = [(start, got[0])]
    last_save = start
    try:
        while any(t.is_alive() for t in threads):
            time.sleep(0.4)
            now = time.time()
            cur = got[0]
            samples.append((now, cur))
            samples[:] = [x for x in samples if now - x[0] <= 3] or [(now, cur)]
            t0, b0 = samples[0]
            speed = (cur - b0) / (now - t0) if now > t0 else None
            eta = (total - cur) / speed if speed else None
            # our progress hook raises here when the user presses Pause / Cancel
            self._hook_progress({
                "status": "downloading", "downloaded_bytes": cur, "total_bytes": total,
                "filename": filename, "tmpfilename": tmp, "speed": speed, "eta": eta,
                "elapsed": now - start,
            }, info_dict)
            if now - last_save > 1.5:
                with lock:
                    save_state()
                last_save = now
    except BaseException:
        stop.set()
        for t in threads:
            t.join(timeout=10)
        with lock:
            save_state()
        raise

    for t in threads:
        t.join()
    if errors or len(done) != len(chunks):
        save_state()
        raise _Abort("; ".join(errors[:2]) or "incomplete")

    try:
        os.remove(state_file)
    except OSError:
        pass
    self.try_rename(tmp, filename)
    self._hook_progress({
        "status": "finished", "downloaded_bytes": total, "total_bytes": total,
        "filename": filename, "elapsed": time.time() - start,
    }, info_dict)
    return True


def _patched_real_download(self, filename, info_dict):
    conns = int(self.params.get("boost_connections") or 0)
    # only plain whole-file downloads (not fragments of DASH/HLS, which have their own parallelism)
    if conns > 1 and type(self) is HttpFD and filename != "-" \
            and info_dict.get("protocol", "https") in ("http", "https"):
        try:
            r = _boost_download(self, filename, info_dict, conns)
            if r is not None:
                return r
        except _Abort as e:
            self.report_warning(f"Speed boost not possible ({e}); using normal download")
            tmp = self.temp_name(filename)
            for f in (tmp, tmp + ".boost.ytdl"):
                try:
                    os.remove(f)
                except OSError:
                    pass
    return _original_real_download(self, filename, info_dict)


def install():
    if HttpFD.real_download is not _patched_real_download:
        HttpFD.real_download = _patched_real_download
