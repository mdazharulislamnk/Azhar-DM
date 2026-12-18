// Azhar Download Manager — Movable Outside-Player Video Download Bar (YouTube + Facebook Reels & Videos)
(function () {
  const api = typeof browser !== "undefined" ? browser : chrome;
  const WRAP_ID = "azhar-dm-media-upper-bar";
  let currentMediaUrl = "";
  let cachedProbe = null;
  let preProbedUrl = "";
  let preProbeTimer = null;
  let activeTab = "video";
  let customPos = null;       // { left, top } when user drags the pill anywhere on screen
  let isDragging = false;
  let dismissedUrl = "";

  function getSiteType() {
    const h = location.hostname.toLowerCase();
    if (h.includes("youtube.com") || h.includes("youtu.be")) return "youtube";
    if (h.includes("facebook.com") || h.includes("fb.watch")) return "facebook";
    return "";
  }

  function isYouTubeVideoPage() {
    return location.pathname.startsWith("/watch") || location.pathname.startsWith("/shorts/");
  }

  function isFacebookMediaUrl(u) {
    return /facebook\.com\/(reel|reels|watch|share\/[rv]|.*\/videos\/)/i.test(u) || /fb\.watch\//i.test(u);
  }

  function findBestFacebookVideo() {
    const videos = Array.from(document.querySelectorAll("video"));
    let best = null;
    let bestScore = 0;
    for (const v of videos) {
      const rect = v.getBoundingClientRect();
      if (rect.width < 180 || rect.height < 140) continue;
      if (rect.bottom < 60 || rect.top > window.innerHeight - 40) continue;
      const visibleH = Math.min(rect.bottom, window.innerHeight) - Math.max(rect.top, 0);
      const area = rect.width * Math.max(0, visibleH);
      const playingBoost = !v.paused && !v.ended ? 2.0 : 1.0;
      const score = area * playingBoost;
      if (score > bestScore) {
        bestScore = score;
        best = v;
      }
    }
    return best;
  }

  function extractFacebookUrlForVideo(videoEl) {
    if (isFacebookMediaUrl(location.href)) return location.href;
    let node = videoEl;
    for (let depth = 0; depth < 14 && node; depth++) {
      if (node.querySelectorAll) {
        const links = node.querySelectorAll('a[href*="/reel/"], a[href*="/videos/"], a[href*="/watch/?v="], a[href*="/watch?v="]');
        for (const a of links) {
          if (a.href && isFacebookMediaUrl(a.href)) {
            return a.href.split("&__cft__")[0];
          }
        }
      }
      node = node.parentElement;
    }
    return location.href;
  }

  function getActiveTarget() {
    const site = getSiteType();
    if (site === "youtube") {
      if (!isYouTubeVideoPage()) return null;
      const player =
        document.querySelector("#movie_player") ||
        document.querySelector("ytd-player #container") ||
        document.querySelector("#shorts-player") ||
        document.querySelector(".html5-video-player");
      return { site: "youtube", element: player, url: location.href };
    }
    if (site === "facebook") {
      const vid = findBestFacebookVideo();
      if (!vid && !isFacebookMediaUrl(location.href)) return null;
      const url = vid ? extractFacebookUrlForVideo(vid) : location.href;
      if (!isFacebookMediaUrl(url) && !vid) return null;
      return { site: "facebook", element: vid, url };
    }
    return null;
  }

  function fmtBytes(n) {
    if (!n || n <= 0) return "Auto";
    const units = ["B", "KB", "MB", "GB"];
    let v = Number(n), i = 0;
    while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
    return (i >= 2 ? v.toFixed(1) : Math.round(v)) + " " + units[i];
  }

  function fmtDur(sec) {
    if (!sec || sec <= 0) return "";
    const h = Math.floor(sec / 3600);
    const m = Math.floor((sec % 3600) / 60);
    const s = sec % 60;
    const pad = (x) => String(x).padStart(2, "0");
    return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
  }

  function clamp(val, min, max) {
    return Math.min(max, Math.max(min, val));
  }

  function applySmartPanelAlignment(wrap, leftPx, topPx, pillW) {
    const panel = wrap.querySelector("#adm-yt-panel");
    if (!panel) return;
    // Align panel left or right depending on screen half so it stays inside the viewport
    const openRight = leftPx + pillW / 2 < window.innerWidth / 2;
    wrap.style.alignItems = openRight ? "flex-start" : "flex-end";
    // Flip panel above the bar if bar is near the bottom of the window
    const openUp = topPx > window.innerHeight - 360;
    wrap.style.flexDirection = openUp ? "column-reverse" : "column";
    panel.style.marginTop = openUp ? "0px" : "6px";
    panel.style.marginBottom = openUp ? "6px" : "0px";
  }

  function positionOutsidePlayer(wrap, target) {
    if (!wrap || isDragging) return;
    if (document.fullscreenElement || !target || (dismissedUrl && dismissedUrl === target.url)) {
      wrap.style.display = "none";
      return;
    }
    wrap.style.display = "flex";

    const barRow = wrap.querySelector("#adm-bar-row");
    const pillW = (barRow && barRow.offsetWidth) || 255;
    const pillH = (barRow && barRow.offsetHeight) || 30;
    const maxLeft = Math.max(8, window.innerWidth - pillW - 8);
    const maxTop = Math.max(8, window.innerHeight - pillH - 8);

    // Respect user's dragged position anywhere on screen
    if (customPos) {
      const leftPx = clamp(customPos.left, 8, maxLeft);
      const topPx = clamp(customPos.top, 8, maxTop);
      wrap.style.left = `${leftPx}px`;
      wrap.style.top = `${topPx}px`;
      applySmartPanelAlignment(wrap, leftPx, topPx, pillW);
      return;
    }

    const el = target.element;
    let leftPx = maxLeft - 8;
    let topPx = 10;

    if (el) {
      const rect = el.getBoundingClientRect();
      if (rect.width > 180 && rect.height > 120 && rect.bottom > 60) {
        const spaceRight = window.innerWidth - rect.right;
        const spaceLeft = rect.left;
        const spaceAbove = rect.top;

        if (spaceAbove >= pillH + 10) {
          // Priority 1: Sit cleanly ABOVE the top-right edge of the video frame (zero overlap!)
          topPx = rect.top - pillH - 4;
          leftPx = clamp(rect.right - pillW, 8, maxLeft);
        } else if (spaceRight >= pillW + 14) {
          // Priority 2: Vertical Reels / Shorts touching top — place OUTSIDE to the right of the video
          leftPx = rect.right + 10;
          topPx = clamp(rect.top + 8, 10, maxTop);
        } else if (spaceLeft >= pillW + 14) {
          // Priority 3: Place OUTSIDE to the left of the video
          leftPx = rect.left - pillW - 10;
          topPx = clamp(rect.top + 8, 10, maxTop);
        } else {
          // Fallback: Perched at very top-right edge of viewport (user can drag anywhere!)
          topPx = 8;
          leftPx = maxLeft - 4;
        }
      }
    }

    leftPx = clamp(leftPx, 8, maxLeft);
    topPx = clamp(topPx, 8, maxTop);
    wrap.style.left = `${leftPx}px`;
    wrap.style.top = `${topPx}px`;
    applySmartPanelAlignment(wrap, leftPx, topPx, pillW);
  }

  function buildOrUpdateUI() {
    const target = getActiveTarget();
    const existing = document.getElementById(WRAP_ID);
    if (!target) {
      if (existing) existing.style.display = "none";
      return;
    }

    if (dismissedUrl && dismissedUrl !== target.url) {
      dismissedUrl = "";
    }

    // Background pre-probe 600ms after landing on a YouTube/FB video so clicking Download is INSTANT!
    if (target.url && target.url !== preProbedUrl) {
      preProbedUrl = target.url;
      if (preProbeTimer) clearTimeout(preProbeTimer);
      const urlToWarm = target.url;
      preProbeTimer = setTimeout(() => {
        api.runtime.sendMessage({ type: "ADM_PROBE_MEDIA", url: urlToWarm, prefetch: true }, (res) => {
          if (res && res.ok) {
            const cur = getActiveTarget();
            if (cur && cur.url === urlToWarm) {
              currentMediaUrl = urlToWarm;
              cachedProbe = res;
            }
          }
        });
      }, 600);
    }

    if (existing) {
      if (target.url !== currentMediaUrl) {
        const panel = existing.querySelector("#adm-yt-panel");
        if (panel && panel.style.display === "none") {
          cachedProbe = null;
        }
      }
      positionOutsidePlayer(existing, target);
      return;
    }

    const wrap = document.createElement("div");
    wrap.id = WRAP_ID;
    Object.assign(wrap.style, {
      position: "fixed",
      top: "10px",
      left: `${Math.max(10, window.innerWidth - 275)}px`,
      zIndex: "2147483647",
      fontFamily: "Segoe UI, system-ui, sans-serif",
      display: "flex",
      flexDirection: "column",
      alignItems: "flex-end",
      userSelect: "none"
    });

    // Sleek movable pill container: [ ⋮⋮ Drag ] [ ↓ Download this video • Azhar DM ▾ ] [ ✕ ]
    const barRow = document.createElement("div");
    barRow.id = "adm-bar-row";
    Object.assign(barRow.style, {
      display: "inline-flex",
      alignItems: "center",
      background: "linear-gradient(135deg, #0284c7 0%, #0ea5e9 55%, #22c55e 100%)",
      color: "#ffffff",
      border: "1px solid rgba(255,255,255,0.32)",
      borderRadius: "8px",
      boxShadow: "0 4px 16px rgba(2, 132, 199, 0.45)",
      overflow: "hidden"
    });

    const dragHandle = document.createElement("span");
    dragHandle.id = "adm-drag-handle";
    dragHandle.title = "Drag to move anywhere • Double-click to reset position";
    dragHandle.textContent = "⋮⋮";
    Object.assign(dragHandle.style, {
      padding: "5px 7px 5px 8px",
      fontSize: "12px",
      fontWeight: "700",
      cursor: "grab",
      opacity: "0.9",
      borderRight: "1px solid rgba(255,255,255,0.22)",
      lineHeight: "1"
    });

    const trigger = document.createElement("button");
    trigger.id = "adm-yt-trigger";
    trigger.title = "Click to choose video/audio quality • Drag to move";
    trigger.innerHTML = `<span style="margin-right:5px;">↓</span>Download this video <span style="opacity:0.9;font-weight:600;margin-left:5px;font-size:11px;">• Azhar DM ▾</span>`;
    Object.assign(trigger.style, {
      background: "transparent",
      color: "#ffffff",
      border: "none",
      padding: "5px 10px",
      fontSize: "12px",
      fontWeight: "700",
      cursor: "pointer",
      display: "inline-flex",
      alignItems: "center",
      letterSpacing: "0.15px",
      whiteSpace: "nowrap"
    });

    const hideBtn = document.createElement("button");
    hideBtn.id = "adm-hide-pill";
    hideBtn.title = "Hide for this video";
    hideBtn.textContent = "✕";
    Object.assign(hideBtn.style, {
      background: "rgba(0,0,0,0.16)",
      color: "#ffffff",
      border: "none",
      borderLeft: "1px solid rgba(255,255,255,0.22)",
      padding: "5px 8px",
      fontSize: "11px",
      fontWeight: "700",
      cursor: "pointer",
      lineHeight: "1"
    });

    barRow.appendChild(dragHandle);
    barRow.appendChild(trigger);
    barRow.appendChild(hideBtn);

    const panel = document.createElement("div");
    panel.id = "adm-yt-panel";
    Object.assign(panel.style, {
      display: "none",
      width: "350px",
      maxHeight: "430px",
      background: "#0b1120",
      color: "#f1f5f9",
      border: "1px solid #26344f",
      borderRadius: "12px",
      boxShadow: "0 16px 42px rgba(0,0,0,0.62)",
      marginTop: "6px",
      overflow: "hidden"
    });

    panel.innerHTML = `
      <div style="padding:11px 14px;background:#111a2e;border-bottom:1px solid #1e293b;display:flex;justify-content:space-between;align-items:center;">
        <div>
          <div style="font-weight:700;font-size:13px;color:#38bdf8;">Azhar Download Manager</div>
          <div id="adm-yt-meta" style="font-size:11px;color:#94a3b8;max-width:268px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">Inspecting available qualities...</div>
        </div>
        <button id="adm-yt-close" style="background:transparent;border:none;color:#94a3b8;font-size:16px;cursor:pointer;">✕</button>
      </div>
      <div style="display:flex;gap:6px;padding:8px 12px;background:#0f172a;border-bottom:1px solid #1e293b;">
        <button id="adm-tab-vid" style="flex:1;padding:6px;border:none;border-radius:7px;background:#0284c7;color:#fff;font-weight:700;font-size:12px;cursor:pointer;">Download Video</button>
        <button id="adm-tab-aud" style="flex:1;padding:6px;border:none;border-radius:7px;background:#1e293b;color:#cbd5e1;font-weight:700;font-size:12px;cursor:pointer;">Download Audio</button>
      </div>
      <div id="adm-yt-list" style="padding:10px 12px;max-height:255px;overflow-y:auto;font-size:12px;"></div>
      <div style="padding:8px 12px;background:#111a2e;border-top:1px solid #1e293b;display:flex;justify-content:space-between;align-items:center;">
        <span id="adm-yt-status" style="font-size:11px;color:#94a3b8;">Ready</span>
        <button id="adm-yt-more" style="background:#1e293b;color:#e2e8f0;border:1px solid #334155;border-radius:6px;padding:4px 9px;font-size:11px;font-weight:600;cursor:pointer;">More Options in App</button>
      </div>
    `;

    wrap.appendChild(barRow);
    wrap.appendChild(panel);
    document.body.appendChild(wrap);
    positionOutsidePlayer(wrap, target);

    // ---- Smooth Drag-and-Drop Movement ----
    let startX = 0, startY = 0, origLeft = 0, origTop = 0, movedDuringPress = false;

    function onPointerDown(e) {
      if (e.button !== 0 || e.target === hideBtn) return;
      const r = wrap.getBoundingClientRect();
      startX = e.clientX;
      startY = e.clientY;
      origLeft = r.left;
      origTop = r.top;
      movedDuringPress = false;

      function onMove(ev) {
        const dx = ev.clientX - startX;
        const dy = ev.clientY - startY;
        if (!isDragging && Math.hypot(dx, dy) > 5) {
          isDragging = true;
          movedDuringPress = true;
          dragHandle.style.cursor = "grabbing";
        }
        if (isDragging) {
          const pillW = barRow.offsetWidth || 255;
          const pillH = barRow.offsetHeight || 30;
          const newLeft = clamp(origLeft + dx, 6, Math.max(6, window.innerWidth - pillW - 6));
          const newTop = clamp(origTop + dy, 6, Math.max(6, window.innerHeight - pillH - 6));
          wrap.style.left = `${newLeft}px`;
          wrap.style.top = `${newTop}px`;
          customPos = { left: newLeft, top: newTop };
          applySmartPanelAlignment(wrap, newLeft, newTop, pillW);
        }
      }

      function onUp() {
        window.removeEventListener("mousemove", onMove, true);
        window.removeEventListener("mouseup", onUp, true);
        dragHandle.style.cursor = "grab";
        if (isDragging) {
          isDragging = false;
          setTimeout(() => { movedDuringPress = false; }, 50);
        }
      }

      window.addEventListener("mousemove", onMove, true);
      window.addEventListener("mouseup", onUp, true);
    }

    barRow.addEventListener("mousedown", onPointerDown);
    dragHandle.addEventListener("dblclick", (e) => {
      e.stopPropagation();
      customPos = null;
      positionOutsidePlayer(wrap, getActiveTarget());
    });

    hideBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const t = getActiveTarget();
      dismissedUrl = (t && t.url) || location.href;
      panel.style.display = "none";
      wrap.style.display = "none";
    });

    const listEl = panel.querySelector("#adm-yt-list");
    const metaEl = panel.querySelector("#adm-yt-meta");
    const statusEl = panel.querySelector("#adm-yt-status");
    const tabVid = panel.querySelector("#adm-tab-vid");
    const tabAud = panel.querySelector("#adm-tab-aud");

    function setTab(tab) {
      activeTab = tab;
      tabVid.style.background = tab === "video" ? "#0284c7" : "#1e293b";
      tabVid.style.color = tab === "video" ? "#ffffff" : "#cbd5e1";
      tabAud.style.background = tab === "audio" ? "#0284c7" : "#1e293b";
      tabAud.style.color = tab === "audio" ? "#ffffff" : "#cbd5e1";
      renderList();
    }

    function setListNotice(text, color, pad = "14px", align = "left") {
      listEl.textContent = "";
      const box = document.createElement("div");
      Object.assign(box.style, { padding: pad, color, textAlign: align });
      box.textContent = text;
      listEl.appendChild(box);
    }

    function createOptionRow(titleText, subtitleText, btnBg, btnColor, onClick) {
      const row = document.createElement("div");
      Object.assign(row.style, {
        display: "flex", justifyContent: "space-between", alignItems: "center",
        padding: "8px 10px", marginBottom: "6px", background: "#162036",
        border: "1px solid #26344f", borderRadius: "8px"
      });

      const info = document.createElement("div");
      const titleDiv = document.createElement("div");
      Object.assign(titleDiv.style, { fontWeight: "700", color: "#f8fafc" });
      titleDiv.textContent = String(titleText || "");

      const subDiv = document.createElement("div");
      Object.assign(subDiv.style, { fontSize: "11px", color: "#94a3b8" });
      subDiv.textContent = String(subtitleText || "");

      info.appendChild(titleDiv);
      info.appendChild(subDiv);

      const dlBtn = document.createElement("button");
      Object.assign(dlBtn.style, {
        background: btnBg, color: btnColor, border: "none", borderRadius: "6px",
        padding: "5px 11px", fontWeight: "700", fontSize: "11px", cursor: "pointer"
      });
      dlBtn.textContent = "↓ Download";
      dlBtn.addEventListener("click", onClick);

      row.appendChild(info);
      row.appendChild(dlBtn);
      return row;
    }

    function renderList() {
      if (!cachedProbe) {
        setListNotice("Fetching real available qualities from Azhar DM...", "#94a3b8", "18px", "center");
        return;
      }
      if (!cachedProbe.ok) {
        setListNotice(cachedProbe.error || "Please open Azhar Download Manager to inspect formats.", "#f87171");
        return;
      }
      metaEl.textContent = `${cachedProbe.title} ${cachedProbe.duration_sec ? "• " + fmtDur(cachedProbe.duration_sec) : ""}`;
      listEl.textContent = "";

      if (activeTab === "video") {
        const opts = cachedProbe.video_options || [];
        if (!opts.length) {
          setListNotice("No downloadable video streams found.", "#94a3b8");
          return;
        }
        opts.forEach((opt) => {
          const row = createOptionRow(
            opt.label,
            `MP4 • ~${fmtBytes(opt.estimated_bytes)}`,
            "#38bdf8",
            "#06101f",
            () => {
              statusEl.textContent = `Starting ${opt.label}...`;
              api.runtime.sendMessage({
                type: "ADM_SEND_URL",
                url: currentMediaUrl,
                filename: cachedProbe.title,
                fileSize: opt.estimated_bytes || 0,
                directMedia: true,
                isAudio: false,
                qualityLabel: opt.label,
                formatSelector: opt.format_selector
              }, (r) => {
                statusEl.textContent = r && r.ok ? `✓ Sent ${opt.label} to Azhar DM!` : "Open Azhar DM first";
              });
            }
          );
          listEl.appendChild(row);
        });
      } else {
        const aopts = cachedProbe.audio_options || [];
        aopts.forEach((opt) => {
          const row = createOptionRow(
            opt.label,
            `Audio Folder • ~${fmtBytes(opt.estimated_bytes)}`,
            "#22c55e",
            "#052e16",
            () => {
              statusEl.textContent = `Starting ${opt.format_name}...`;
              api.runtime.sendMessage({
                type: "ADM_SEND_URL",
                url: currentMediaUrl,
                filename: cachedProbe.title,
                fileSize: opt.estimated_bytes || 0,
                directMedia: true,
                isAudio: true,
                audioFormat: opt.format_name,
                audioBitrate: opt.bitrate === "Original" || opt.bitrate === "Lossless" ? "192k" : opt.bitrate
              }, (r) => {
                statusEl.textContent = r && r.ok ? `✓ Sent ${opt.format_name} to Azhar DM!` : "Open Azhar DM first";
              });
            }
          );
          listEl.appendChild(row);
        });
      }
    }

    function loadProbe() {
      const t = getActiveTarget();
      currentMediaUrl = (t && t.url) || location.href;
      cachedProbe = null;
      statusEl.textContent = "Probing video...";
      renderList();
      api.runtime.sendMessage({ type: "ADM_PROBE_MEDIA", url: currentMediaUrl }, (res) => {
        cachedProbe = res || { ok: false, error: "Could not contact Azhar DM. Is it running?" };
        statusEl.textContent = cachedProbe.ok ? "Select a format to download" : "App not running";
        renderList();
      });
    }

    trigger.addEventListener("click", () => {
      if (movedDuringPress) return;
      const open = panel.style.display !== "none";
      if (open) {
        panel.style.display = "none";
      } else {
        panel.style.display = "block";
        const t = getActiveTarget();
        const urlNow = (t && t.url) || location.href;
        if (!cachedProbe || currentMediaUrl !== urlNow) loadProbe();
      }
    });

    panel.querySelector("#adm-yt-close").addEventListener("click", () => {
      panel.style.display = "none";
    });
    tabVid.addEventListener("click", () => setTab("video"));
    tabAud.addEventListener("click", () => setTab("audio"));
    panel.querySelector("#adm-yt-more").addEventListener("click", () => {
      const t = getActiveTarget();
      const urlNow = (t && t.url) || location.href;
      api.runtime.sendMessage({ type: "ADM_SEND_URL", url: urlNow }, (r) => {
        statusEl.textContent = r && r.ok ? "✓ Opened in Azhar DM!" : "Open Azhar DM first";
      });
    });
  }

  buildOrUpdateUI();
  setInterval(buildOrUpdateUI, 800);
  window.addEventListener("resize", buildOrUpdateUI);
  window.addEventListener("scroll", buildOrUpdateUI, { passive: true });
  document.addEventListener("fullscreenchange", buildOrUpdateUI);
})();
