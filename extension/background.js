// Talks to the Downloader Pro desktop app on 127.0.0.1:9614,
// and passes your browser login (cookies) to it so login-required
// videos (YouTube bot-check, Instagram, Facebook) can be downloaded.
const API = "http://127.0.0.1:9614";

// Which cookie domains matter for each site. Everything stays on this PC.
const SITE_DOMAINS = {
  "youtube.com": ["youtube.com", "google.com"],
  "youtu.be": ["youtube.com", "google.com"],
  "instagram.com": ["instagram.com"],
  "facebook.com": ["facebook.com"],
  "fb.watch": ["facebook.com"],
  "tiktok.com": ["tiktok.com"],
  "pinterest.com": ["pinterest.com"],
};
const ALL_DOMAINS = ["youtube.com", "google.com", "instagram.com", "facebook.com",
                     "tiktok.com", "pinterest.com"];

async function call(path, body) {
  const opts = body
    ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
    : {};
  let res;
  try {
    res = await fetch(API + path, opts);
  } catch (e) {
    throw new Error("APP_OFFLINE");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || "Request failed");
  return data;
}

function registrable(host) {
  const p = (host || "").split(".").filter(Boolean);
  return p.length >= 2 ? p.slice(-2).join(".") : host;
}

function toNetscape(cookies) {
  const lines = [];
  for (const c of cookies) {
    if (!c.name) continue;
    const flag = c.domain.startsWith(".") ? "TRUE" : "FALSE";
    const secure = c.secure ? "TRUE" : "FALSE";
    const expiry = Math.floor(c.expirationDate || 0);
    lines.push([c.domain, flag, c.path || "/", secure, expiry, c.name, c.value].join("\t"));
  }
  return lines.join("\n");
}

async function cookiesForDomains(domains) {
  let all = [];
  for (const d of domains) {
    try {
      const got = await chrome.cookies.getAll({ domain: d });
      all = all.concat(got);
    } catch (e) { /* no permission / none */ }
  }
  return all;
}

// Send the login for one video's site to the app, right before using it.
async function syncCookiesFor(url) {
  let host;
  try { host = new URL(url).hostname.toLowerCase(); } catch (e) { return; }
  const key = registrable(host);
  const domains = SITE_DOMAINS[key] || [key];
  const text = toNetscape(await cookiesForDomains(domains));
  if (text) {
    try { await call("/cookies", { host: key, cookies: text }); } catch (e) { /* app offline */ }
  }
}

// Send logins for every supported site at once ("Sync my logins" button).
async function syncAll() {
  const sites = [];
  for (const d of ALL_DOMAINS) {
    const text = toNetscape(await cookiesForDomains([d]));
    if (text) sites.push({ host: d, cookies: text });
  }
  if (!sites.length) throw new Error("No logins found. Log in to the sites in Chrome first.");
  return call("/cookies", { sites });
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  (async () => {
    try {
      if (msg.type === "ping") return reply({ ok: true, data: await call("/ping") });
      if (msg.type === "info") {
        await syncCookiesFor(msg.url);
        return reply({ ok: true, data: await call("/info?url=" + encodeURIComponent(msg.url)) });
      }
      if (msg.type === "download") {
        await syncCookiesFor(msg.url);
        return reply({ ok: true, data: await call("/download", { url: msg.url, quality: msg.quality, playlist: !!msg.playlist }) });
      }
      if (msg.type === "jobs") return reply({ ok: true, data: await call("/jobs") });
      if (msg.type === "control") return reply({ ok: true, data: await call("/control", { id: msg.id, action: msg.action }) });
      if (msg.type === "show") return reply({ ok: true, data: await call("/show", {}) });
      if (msg.type === "syncLogins") return reply({ ok: true, data: await syncAll() });
      reply({ ok: false, error: "Unknown request" });
    } catch (e) {
      reply({ ok: false, error: e.message });
    }
  })();
  return true; // async reply
});

// Right-click menu on supported sites
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: "ytd-link",
      title: "Download with Downloader Pro",
      contexts: ["link", "page", "video"],
      documentUrlPatterns: ["*://*.youtube.com/*", "*://*.instagram.com/*",
        "*://*.facebook.com/*", "*://*.tiktok.com/*", "*://*.pinterest.com/*"],
    });
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const url = info.linkUrl || info.pageUrl || (tab && tab.url);
  if (!url) return;
  const { quality } = await chrome.storage.local.get({ quality: "1080" });
  try {
    await syncCookiesFor(url);
    await call("/download", { url, quality });
    setBadge("✓", "#1e8e3e");
  } catch (e) {
    setBadge("!", "#d93025");
  }
});

function setBadge(text, color) {
  chrome.action.setBadgeText({ text });
  chrome.action.setBadgeBackgroundColor({ color });
  setTimeout(() => chrome.action.setBadgeText({ text: "" }), 3000);
}
