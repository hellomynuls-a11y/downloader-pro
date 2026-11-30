// Adds an IDM-style "Download" button on YouTube videos.
// Note: YouTube enforces Trusted Types, so no innerHTML here - only DOM APIs.
(() => {
  const infoCache = new Map();

  function el(tag, attrs = {}, children = []) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === "class") n.className = v;
      else if (k === "text") n.textContent = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v);
    }
    for (const c of [].concat(children)) if (c) n.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    return n;
  }

  function send(msg) {
    return new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage(msg, (r) => resolve(r || { ok: false, error: "No response" }));
      } catch (e) {
        resolve({ ok: false, error: "EXT_RELOADED" });
      }
    });
  }

  function currentVideo() {
    const u = new URL(location.href);
    if (u.pathname === "/watch" && u.searchParams.get("v")) {
      const id = u.searchParams.get("v");
      const list = u.searchParams.get("list");
      return { id, url: "https://www.youtube.com/watch?v=" + id, list,
               listUrl: list ? `https://www.youtube.com/watch?v=${id}&list=${list}` : null, shorts: false };
    }
    const m = u.pathname.match(/^\/shorts\/([\w-]{6,})/);
    if (m) return { id: m[1], url: "https://www.youtube.com/shorts/" + m[1], shorts: true };
    return null;
  }

  function downloadIcon() {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("width", "18");
    svg.setAttribute("height", "18");
    const p = document.createElementNS(ns, "path");
    p.setAttribute("fill", "currentColor");
    p.setAttribute("d", "M11 4h2v8.2l3.3-3.3 1.4 1.4L12 16 6.3 10.3l1.4-1.4L11 12.2V4zM5 18h14v2H5z");
    svg.appendChild(p);
    return svg;
  }

  function toast(text, kind = "ok") {
    document.querySelectorAll(".ytd-dl-toast").forEach((t) => t.remove());
    const t = el("div", { class: "ytd-dl-toast ytd-dl-" + kind, text });
    document.body.appendChild(t);
    setTimeout(() => t.classList.add("show"), 10);
    setTimeout(() => { t.classList.remove("show"); setTimeout(() => t.remove(), 300); }, 3500);
  }

  function offlineMessage(err) {
    if (err === "APP_OFFLINE") return "Downloader Pro app is not running. Open it from the Start menu, then try again.";
    if (err === "EXT_RELOADED") return "Extension was updated. Please refresh this page.";
    return err || "Something went wrong";
  }

  function closePanel() {
    document.querySelectorAll(".ytd-dl-panel").forEach((p) => p.remove());
  }

  async function openPanel(anchor) {
    const vid = currentVideo();
    if (!vid) return;
    if (document.querySelector(".ytd-dl-panel")) return closePanel();

    const list = el("div", { class: "ytd-dl-list" }, [el("div", { class: "ytd-dl-loading" }, [
      el("span", { class: "ytd-dl-spin" }), "Getting qualities…"])]);
    const plBox = el("input", { type: "checkbox", id: "ytd-dl-pl" });
    const panel = el("div", { class: "ytd-dl-panel" }, [
      el("div", { class: "ytd-dl-head", text: "Download video" }),
      list,
      vid.list ? el("label", { class: "ytd-dl-pl", for: "ytd-dl-pl" }, [plBox, " Download the whole playlist"]) : null,
    ]);
    panel.addEventListener("click", (e) => e.stopPropagation());
    anchor.parentElement.appendChild(panel);

    let info = infoCache.get(vid.id);
    if (!info) {
      const r = await send({ type: "info", url: vid.url });
      if (!r.ok) {
        list.replaceChildren(el("div", { class: "ytd-dl-err", text: offlineMessage(r.error) }));
        if (r.error !== "APP_OFFLINE" && r.error !== "EXT_RELOADED") {
          // still allow a plain best-quality download
          list.appendChild(optionRow({ quality: "best", label: "Try best quality", size: "" }));
          list.appendChild(optionRow({ quality: "mp3", label: "Try audio MP3", size: "" }));
        }
        return;
      }
      info = r.data;
      infoCache.set(vid.id, info);
    }
    list.replaceChildren(...info.options.map(optionRow));

    function optionRow(o) {
      return el("button", {
        class: "ytd-dl-opt", onclick: async () => {
          const playlist = plBox.checked;
          closePanel();
          const r = await send({ type: "download", url: playlist ? vid.listUrl : vid.url, quality: o.quality, playlist });
          if (r.ok) {
            chrome.storage.local.set({ quality: o.quality });
            toast(playlist ? `Playlist sent to Downloader Pro (${r.data.count} videos)` : "Download started in Downloader Pro ✓");
          } else toast(offlineMessage(r.error), "err");
        }
      }, [el("span", { class: "ytd-dl-q", text: o.label }), el("span", { class: "ytd-dl-size", text: o.size || "" })]);
    }
  }

  function makeButton(extraClass) {
    const b = el("button", { class: "ytd-dl-btn " + extraClass, title: "Download with Downloader Pro" },
      [downloadIcon(), el("span", { text: "Download" })]);
    b.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); openPanel(b); });
    return el("div", { class: "ytd-dl-wrap " + extraClass + "-wrap" }, [b]);
  }

  function ensureButton() {
    const vid = currentVideo();
    const existing = document.querySelector(".ytd-dl-wrap");
    if (!vid) { if (existing) existing.remove(); closePanel(); return; }

    if (!vid.shorts) {
      const player = document.querySelector("ytd-watch-flexy #movie_player") || document.querySelector("#movie_player");
      if (!player) return;
      if (existing && existing.parentElement === player) return;
      if (existing) existing.remove();
      player.appendChild(makeButton("ytd-dl-player"));
    } else {
      if (existing && existing.classList.contains("ytd-dl-float-wrap")) return;
      if (existing) existing.remove();
      document.body.appendChild(makeButton("ytd-dl-float"));
    }
  }

  let lastUrl = "";
  setInterval(() => {
    if (location.href !== lastUrl) { lastUrl = location.href; closePanel(); }
    ensureButton();
  }, 1000);
  document.addEventListener("yt-navigate-finish", ensureButton);
  document.addEventListener("click", closePanel);
})();
