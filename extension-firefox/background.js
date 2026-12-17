// Azhar Download Manager — Chrome / Edge / Brave / Opera / Firefox Background Worker
const api = typeof browser !== "undefined" ? browser : chrome;
const BRIDGE_BASE = "http://127.0.0.1:45789";
const NATIVE_HOST = "com.azhar.dm";

function detectBrowserName() {
  const ua = (navigator.userAgent || "").toLowerCase();
  if (ua.includes("firefox")) return "firefox";
  if (ua.includes("edg/")) return "edge";
  if (ua.includes("opr/") || ua.includes("opera")) return "opera";
  if (navigator.brave) return "brave";
  return "chrome";
}
const SOURCE_BROWSER = detectBrowserName();
const EXT_ID = (api.runtime && api.runtime.id) || "";

const CATEGORY_EXTS = {
  Video: [".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".m4v", ".flv", ".3gp", ".ts"],
  Audio: [".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg", ".opus", ".wma"],
  Programs: [".exe", ".msi", ".msix", ".apk", ".dmg", ".deb", ".rpm", ".jar", ".appimage"],
  Documents: [".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".epub", ".csv", ".txt"],
  Compressed: [".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso", ".img"],
  Images: [".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp", ".avif"]
};

const DEFAULT_CATEGORIES = {
  Video: true, Audio: true, Programs: true, Documents: true,
  Compressed: true, Images: true, General: true
};

let cachedState = {
  connected: false,
  interceptionEnabled: true,
  interceptCategories: { ...DEFAULT_CATEGORIES }
};

const handledDownloadIds = new Set();

function classifyDownload(item) {
  const fn = (item.filename || "").toLowerCase();
  const urlPath = ((item.finalUrl || item.url || "").split("?")[0] || "").toLowerCase();
  for (const [cat, exts] of Object.entries(CATEGORY_EXTS)) {
    if (exts.some((ext) => fn.endsWith(ext) || urlPath.endsWith(ext))) {
      return cat;
    }
  }
  const mime = (item.mime || "").toLowerCase();
  if (mime.startsWith("video/")) return "Video";
  if (mime.startsWith("audio/")) return "Audio";
  if (mime.startsWith("image/")) return "Images";
  if (mime.includes("zip") || mime.includes("rar") || mime.includes("compressed") || mime.includes("iso") || mime.includes("x-7z")) return "Compressed";
  if (mime.includes("msdownload") || mime.includes("executable") || mime.includes("android.package") || mime.includes("msi")) return "Programs";
  if (mime.includes("pdf") || mime.includes("document") || mime.includes("spreadsheet") || mime.includes("text/")) return "Documents";
  return "General";
}

function tryNativeMessage(payload) {
  return new Promise((resolve) => {
    try {
      if (!api.runtime || !api.runtime.sendNativeMessage) return resolve(null);
      api.runtime.sendNativeMessage(NATIVE_HOST, payload, (resp) => {
        if (api.runtime.lastError) return resolve(null);
        resolve(resp || null);
      });
    } catch {
      resolve(null);
    }
  });
}

async function fetchWithTimeout(url, options = {}, ms = 2500) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), ms);
  try {
    return await fetch(url, { ...options, signal: ctrl.signal });
  } finally {
    clearTimeout(timer);
  }
}

async function pingDesktop() {
  try {
    const qs = `browser=${encodeURIComponent(SOURCE_BROWSER)}&extId=${encodeURIComponent(EXT_ID)}`;
    const resp = await fetchWithTimeout(`${BRIDGE_BASE}/ping?${qs}`, {}, 1000);
    if (resp.ok) {
      const data = await resp.json();
      cachedState.connected = !!data.ok;
      if (typeof data.interceptionEnabled === "boolean") {
        cachedState.interceptionEnabled = data.interceptionEnabled;
      }
      if (data.interceptCategories) {
        cachedState.interceptCategories = { ...DEFAULT_CATEGORIES, ...data.interceptCategories };
      }
      api.storage.local.set({ admState: cachedState });
      return { ok: true, data };
    }
  } catch {
    const nat = await tryNativeMessage({ action: "ping", browser: SOURCE_BROWSER, extId: EXT_ID });
    if (nat && nat.ok) {
      cachedState.connected = true;
      return { ok: true, data: nat };
    }
  }
  cachedState.connected = false;
  return { ok: false, data: null };
}

async function getCookiesForUrl(url) {
  try {
    const list = await api.cookies.getAll({ url });
    return (list || []).map((c) => `${c.name}=${c.value}`).join("; ");
  } catch {
    return "";
  }
}

async function sendDownloadToDesktop(payload) {
  const cookies = payload.cookies || (await getCookiesForUrl(payload.url));
  const body = {
    action: "add",
    url: payload.url,
    filename: payload.filename || "",
    fileSize: payload.fileSize || 0,
    mimeType: payload.mimeType || "",
    referer: payload.referer || "",
    userAgent: navigator.userAgent || "",
    cookies,
    sourceBrowser: SOURCE_BROWSER,
    extId: EXT_ID,
    directMedia: !!payload.directMedia,
    isAudio: !!payload.isAudio,
    qualityLabel: payload.qualityLabel || "",
    formatSelector: payload.formatSelector || "",
    audioFormat: payload.audioFormat || "M4A",
    audioBitrate: payload.audioBitrate || "192k"
  };

  try {
    const resp = await fetchWithTimeout(
      `${BRIDGE_BASE}/add`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      },
      1200
    );
    if (resp.ok) return true;
  } catch {
    // Native Messaging Host auto-launches AzharDM.exe --minimized silently in tray if closed!
    const nat = await tryNativeMessage(body);
    if (nat && nat.ok) return true;
  }
  return false;
}

async function probeMediaFromDesktop(url, isPrefetch = false) {
  const body = { action: "probe-media", url, sourceBrowser: SOURCE_BROWSER };
  try {
    const resp = await fetchWithTimeout(
      `${BRIDGE_BASE}/probe-media`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      },
      35000
    );
    if (resp.ok) return await resp.json();
  } catch {
    // If user clicked the button while ADM was closed, wake ADM silently via Native Messaging!
    if (!isPrefetch) {
      const nat = await tryNativeMessage(body);
      if (nat && (nat.ok || nat.video_options)) return nat;
    }
  }
  return { ok: false, error: "Starting Azhar Download Manager... click again in a second." };
}

async function fetchHistoryFromDesktop() {
  try {
    const resp = await fetchWithTimeout(`${BRIDGE_BASE}/history?browser=${SOURCE_BROWSER}`, {}, 3000);
    if (resp.ok) return await resp.json();
  } catch {
    const nat = await tryNativeMessage({ action: "history", browser: SOURCE_BROWSER });
    if (nat) return nat;
  }
  return { ok: false, items: [] };
}

async function updateSettingsOnDesktop(patch) {
  if (typeof patch.interceptionEnabled === "boolean") {
    cachedState.interceptionEnabled = patch.interceptionEnabled;
  }
  if (patch.interceptCategories) {
    cachedState.interceptCategories = { ...cachedState.interceptCategories, ...patch.interceptCategories };
  }
  api.storage.local.set({ admState: cachedState });
  try {
    const resp = await fetchWithTimeout(
      `${BRIDGE_BASE}/settings`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...patch, sourceBrowser: SOURCE_BROWSER })
      },
      3000
    );
    if (resp.ok) return await resp.json();
  } catch {}
  return { ok: true, ...cachedState };
}

async function resolveDownloadUrl(item) {
  const raw = item.finalUrl || item.url || "";
  if (/^https?:\/\//i.test(raw)) return raw;

  // Handle GitHub "Download raw file" button (which creates a blob:https://github.com/... download)
  if (/^blob:https:\/\/github\.com\//i.test(raw)) {
    let ref = item.referrer || "";
    if (!ref || !ref.includes("/blob/")) {
      try {
        const tabs = await api.tabs.query({ active: true, lastFocusedWindow: true });
        if (tabs && tabs[0] && tabs[0].url) ref = tabs[0].url;
      } catch {}
    }
    if (ref && /^https:\/\/github\.com\/[^/]+\/[^/]+\/blob\//i.test(ref)) {
      return ref.replace(/\/blob\//i, "/raw/");
    }
  }
  return "";
}

async function interceptDownloadItem(item, resolvedFilename, suggestFn) {
  const releaseBrowser = () => {
    if (typeof suggestFn === "function") {
      try { suggestFn(); } catch {}
    }
    try { api.downloads.resume(item.id); } catch {}
  };

  if (!item || handledDownloadIds.has(item.id)) {
    if (typeof suggestFn === "function") {
      try { suggestFn(); } catch {}
    }
    return false;
  }

  const dlUrl = await resolveDownloadUrl(item);
  if (!dlUrl) {
    releaseBrowser();
    return false;
  }

  handledDownloadIds.add(item.id);
  setTimeout(() => handledDownloadIds.delete(item.id), 30000);

  const ping = await pingDesktop();
  // Even if ping failed, try native host handoff if interception is enabled locally
  if (!cachedState.interceptionEnabled) {
    releaseBrowser();
    return false;
  }

  const effectiveItem = { ...item, url: dlUrl, filename: resolvedFilename || item.filename || "" };
  const category = classifyDownload(effectiveItem);
  if (cachedState.interceptCategories[category] === false) {
    releaseBrowser();
    return false;
  }

  if (!ping.ok) {
    // Try sending via Native Messaging (which auto-launches Azhar DM)
    const baseName = effectiveItem.filename ? effectiveItem.filename.replace(/^.*[\\/]/, "") : "";
    const okNat = await sendDownloadToDesktop({
      url: dlUrl,
      filename: baseName,
      fileSize: item.fileSize > 0 ? item.fileSize : 0,
      mimeType: item.mime || "",
      referer: item.referrer || ""
    });
    if (okNat) {
      try { await api.downloads.cancel(item.id); } catch {}
      try { await api.downloads.erase({ id: item.id }); } catch {}
      if (typeof suggestFn === "function") { try { suggestFn(); } catch {} }
      return true;
    }
    releaseBrowser();
    return false;
  }

  const baseName = effectiveItem.filename
    ? effectiveItem.filename.replace(/^.*[\\/]/, "")
    : "";

  const handedOff = await sendDownloadToDesktop({
    url: dlUrl,
    filename: baseName,
    fileSize: item.fileSize > 0 ? item.fileSize : 0,
    mimeType: item.mime || "",
    referer: item.referrer || ""
  });

  if (handedOff) {
    try { await api.downloads.cancel(item.id); } catch {}
    try { await api.downloads.erase({ id: item.id }); } catch {}
    if (typeof suggestFn === "function") {
      try { suggestFn(); } catch {}
    }
    return true;
  }

  releaseBrowser();
  return false;
}

// Chromium: returning true from onDeterminingFilename HOLDS the download until we cancel or suggest()!
if (api.downloads && api.downloads.onDeterminingFilename) {
  api.downloads.onDeterminingFilename.addListener((item, suggest) => {
    interceptDownloadItem(item, item.filename, suggest);
    return true;
  });
}

// Firefox (lacks onDeterminingFilename) + Chromium safety net
if (api.downloads && api.downloads.onCreated) {
  api.downloads.onCreated.addListener((item) => {
    if (!api.downloads.onDeterminingFilename) {
      interceptDownloadItem(item, item.filename, null);
    }
  });
}

function initExtension() {
  api.storage.local.get({ admState: cachedState }, (res) => {
    if (res && res.admState) {
      cachedState = { ...cachedState, ...res.admState };
    }
    pingDesktop();
  });

  try {
    api.contextMenus.removeAll(() => {
      api.contextMenus.create({
        id: "adm-download-link",
        title: "Download with Azhar DM",
        contexts: ["link", "video", "audio", "image", "page"]
      });
    });
  } catch {}

  try {
    if (api.alarms) {
      api.alarms.create("adm-heartbeat", { periodInMinutes: 0.5 });
    }
  } catch {}
}

api.runtime.onInstalled.addListener(initExtension);
if (api.runtime.onStartup) api.runtime.onStartup.addListener(initExtension);
if (api.alarms) {
  api.alarms.onAlarm.addListener((alarm) => {
    if (alarm.name === "adm-heartbeat") pingDesktop();
  });
}
pingDesktop();

api.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId !== "adm-download-link") return;
  const url = info.linkUrl || info.srcUrl || info.pageUrl || (tab && tab.url);
  if (!url) return;
  await sendDownloadToDesktop({ url, referer: (tab && tab.url) || "" });
});

api.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || !msg.type) return;

  if (msg.type === "ADM_PING") {
    pingDesktop().then((r) => sendResponse({ ...r, state: cachedState, browser: SOURCE_BROWSER }));
    return true;
  }
  if (msg.type === "ADM_SEND_URL") {
    sendDownloadToDesktop({
      ...msg,
      referer: msg.referer || (sender.tab && sender.tab.url) || ""
    }).then((ok) => sendResponse({ ok }));
    return true;
  }
  if (msg.type === "ADM_PROBE_MEDIA") {
    probeMediaFromDesktop(msg.url, !!msg.prefetch).then((res) => sendResponse(res));
    return true;
  }
  if (msg.type === "ADM_HISTORY") {
    fetchHistoryFromDesktop().then((res) => sendResponse(res));
    return true;
  }
  if (msg.type === "ADM_SAVE_SETTINGS") {
    updateSettingsOnDesktop(msg.patch || {}).then((res) => sendResponse(res));
    return true;
  }
});
