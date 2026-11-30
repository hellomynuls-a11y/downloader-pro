// Talks to the Downloader Pro desktop app on 127.0.0.1:9614.
const API = "http://127.0.0.1:9614";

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

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  (async () => {
    try {
      if (msg.type === "ping") return reply({ ok: true, data: await call("/ping") });
      if (msg.type === "info") return reply({ ok: true, data: await call("/info?url=" + encodeURIComponent(msg.url)) });
      if (msg.type === "download") return reply({ ok: true, data: await call("/download", { url: msg.url, quality: msg.quality, playlist: !!msg.playlist }) });
      if (msg.type === "jobs") return reply({ ok: true, data: await call("/jobs") });
      if (msg.type === "control") return reply({ ok: true, data: await call("/control", { id: msg.id, action: msg.action }) });
      if (msg.type === "show") return reply({ ok: true, data: await call("/show", {}) });
      reply({ ok: false, error: "Unknown request" });
    } catch (e) {
      reply({ ok: false, error: e.message });
    }
  })();
  return true; // async reply
});

// Right-click menu on YouTube links / pages
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "ytd-link",
    title: "Download with Downloader Pro",
    contexts: ["link", "page", "video"],
    documentUrlPatterns: ["*://*.youtube.com/*"],
    targetUrlPatterns: ["*://*.youtube.com/*", "*://youtu.be/*"]
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const url = info.linkUrl || info.pageUrl || (tab && tab.url);
  if (!url) return;
  const { quality } = await chrome.storage.local.get({ quality: "1080" });
  try {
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
