const $ = (id) => document.getElementById(id);
const send = (msg) => new Promise((r) => chrome.runtime.sendMessage(msg, (x) => r(x || { ok: false })));

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

function fmtSize(n) {
  if (!n) return "";
  const u = ["B", "KB", "MB", "GB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return n.toFixed(i < 2 ? 0 : 1) + " " + u[i];
}

let tabUrl = null;

async function init() {
  const { quality } = await chrome.storage.local.get({ quality: "1080" });
  $("q").value = quality;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (tab && /(youtube\.com\/(watch|shorts)|youtu\.be\/|instagram\.com\/(reel|p|tv)|facebook\.com|fb\.watch|tiktok\.com\/.*\/video|pinterest\.[a-z.]+\/pin)/.test(tab.url || "")) {
    tabUrl = tab.url;
    $("cur").textContent = (tab.title || "").replace(/ - YouTube$/, "").replace(/ \| Instagram$/, "");
    $("go").disabled = false;
  }
  $("sync").onclick = async () => {
    $("sync").disabled = true;
    $("sync").textContent = "Syncing…";
    const r = await send({ type: "syncLogins" });
    $("sync").textContent = r.ok ? "Login synced ✓" : (r.error || "Failed");
    setTimeout(() => { $("sync").textContent = "🔑 Sync my logins"; $("sync").disabled = false; refresh(); }, 2000);
  };
  $("go").onclick = async () => {
    $("go").disabled = true;
    const quality = $("q").value;
    chrome.storage.local.set({ quality });
    const r = await send({ type: "download", url: tabUrl, quality });
    $("go").textContent = r.ok ? "Added ✓" : "Failed";
    setTimeout(() => { $("go").textContent = "Download"; $("go").disabled = false; }, 1500);
    refresh();
  };
  $("open").onclick = () => send({ type: "show" });
  refresh();
  setInterval(refresh, 1000);
}

async function refresh() {
  const p = await send({ type: "ping" });
  if (p.ok) {
    const has = p.data && p.data.has_cookies;
    $("loginstate").textContent = has ? "✓ active" : "not set";
    $("loginstate").style.color = has ? "#1e8e3e" : "#5f6368";
  }
  const r = await send({ type: "jobs" });
  if (!r.ok) {
    $("state").textContent = "Offline";
    $("offline").style.display = "block";
    $("quick").style.display = "none";
    $("login").style.display = "none";
    return;
  }
  $("state").textContent = "Connected";
  $("offline").style.display = "none";
  $("quick").style.display = "block";
  $("login").style.display = "block";
  const jobs = r.data.jobs.slice(0, 8);
  const box = $("jobs");
  if (!jobs.length) { box.textContent = "No downloads yet."; return; }
  box.replaceChildren(...jobs.map((j) => {
    const cls = j.status === "Completed" ? "done" : j.status === "Error" ? "err" : "";
    const d = el("div", "job " + cls);
    d.appendChild(el("div", "t", j.title));
    const bar = el("div", "bar");
    const fill = el("i");
    fill.style.width = (j.progress || 0).toFixed(1) + "%";
    bar.appendChild(fill);
    d.appendChild(bar);
    const meta = el("div", "meta");
    const left = [j.status, (j.progress || 0).toFixed(0) + "%", fmtSize(j.size),
                  j.speed ? fmtSize(j.speed) + "/s" : ""].filter(Boolean).join(" · ");
    meta.appendChild(el("span", null, left));
    const ctl = el("span", "ctl");
    const add = (label, action) => {
      const b = el("button", null, label);
      b.onclick = () => send({ type: "control", id: j.id, action }).then(refresh);
      ctl.appendChild(b);
    };
    if (["Downloading", "Starting", "Queued", "Processing"].includes(j.status)) add("Pause", "pause");
    if (["Paused", "Error", "Canceled"].includes(j.status)) add("Resume", "resume");
    if (!["Completed", "Canceled"].includes(j.status)) add("Cancel", "cancel");
    meta.appendChild(ctl);
    d.appendChild(meta);
    if (j.status === "Error" && j.error) d.title = j.error;
    return d;
  }));
}

init();
