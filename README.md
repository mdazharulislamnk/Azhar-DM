# Azhar Download Manager (ADM v1.0.0)

A full **IDM-style Windows Download Manager** with **multi-connection dynamic segmented HTTP/HTTPS downloading (up to 32 parallel chunks)**, crash-safe Pause & Resume across restarts, built-in **YouTube & 1,000+ site video/audio grabber**, Chrome/Edge/Brave browser integration extension, batch wildcard downloader, queue scheduler, global & per-file speed limiter, Dark & Light themes, system tray mode, and a **zero-prerequisite one-click Windows installer**.

---

## Screenshots

### Main Window (Dark Mode — Category Tree, Multi-Download Table & Inline Progress)
![Azhar Download Manager — Dark Mode](docs/screenshot-main-dark.png)

### Live IDM 8-Connection Segmented Progress Window
![Azhar Download Manager — Segmented Progress](docs/screenshot-segmented-progress.png)

### Main Window (Light Mode)
![Azhar Download Manager — Light Mode](docs/screenshot-main-light.png)

---

## Table of Contents

1. [Key Features](#1-key-features)
2. [End-User Installation (Zero Prerequisites)](#2-end-user-installation-zero-prerequisites)
3. [Browser Extension Setup (Chrome, Edge, Brave, Opera & Firefox)](#3-browser-extension-setup-chrome-edge-brave-opera--firefox)
4. [Complete Usage Guide](#4-complete-usage-guide)
5. [Developer Setup from Source (A to Z)](#5-developer-setup-from-source-a-to-z)
6. [Running Automated Tests](#6-running-automated-tests)
7. [Building the Portable EXE & One-Click Installer](#7-building-the-portable-exe--one-click-installer)
8. [Publishing to GitHub & Releases](#8-publishing-to-github--releases)
9. [Project Architecture](#9-project-architecture)
10. [Troubleshooting & FAQ](#10-troubleshooting--faq)

---

## 1. Key Features

- **Real IDM Dynamic Segmented Engine (`adm/http_engine.py`)**
  - Splits direct HTTP/HTTPS downloads into **1–32 parallel byte-range connections** (default 8) with **dynamic work-stealing** (when a worker finishes early, it splits the largest remaining active segment in half automatically).
  - Real-time **IDM Segmented Chunk Progress Bar** and per-connection status table inside the live Progress Popup.
  - **SQLite-backed Pause & Resume** across app closures, crashes, and PC restarts with **ETag / Last-Modified remote file consistency verification**, **disk-space pre-checks**, and **expired URL (HTTP 403/410) detection + URL refresh** in Properties.
  - Automatic fallback to single-stream download when servers do not support `Accept-Ranges: bytes`.
  - Auto-retry on transient network drops and token-bucket **Speed Limiter** (global & per-download in KB/s).
- **Complete Browser Integration — Chrome, Edge, Brave, Opera & Firefox (`extension/`, `extension-firefox/`, `extension-packages/`, `adm/browser_integration.py`)**
  - Dedicated **Manifest V3** extension (`v1.2.3`) for Microsoft Edge / Google Chrome / Brave / Opera / Vivaldi and **Gecko** extension for Mozilla Firefox (`azhar-dm@azhar.tools`).
  - Supports **BOTH Official Online Store AND Offline Load Unpacked installations simultaneously**, with store-ready POSIX-compliant ZIP packs kept in `extension-packages/` and rebuilt automatically on every build.
  - Automatic **Native Messaging Host (`com.azhar.dm`)** registration + local HTTP bridge (`127.0.0.1:45789`) with auto-reconnection and live per-browser **Connected / Disconnected** status tracking.
  - Universal **click-to-download interception** (including direct links, installers, archives, PDFs, and GitHub raw files — cancels the browser's duplicate copy once Azhar DM confirms ownership), passing filename, file size, MIME type, HTTP headers, `Referer`, and permitted session cookies.
  - **Synchronized download history** and global/per-category interception toggles right inside the browser extension popup.
- **YouTube, Facebook Reels/Videos & 1,000+ Site Integration (`adm/media_engine.py`, `YouTubeMediaDialog`)**
  - **Movable Outside-Player Download Bar** on YouTube Videos/Shorts and Facebook Reels/Videos — sits cleanly **outside** the video content frame so nothing blocks playback, can be **dragged anywhere on screen** via its `⋮⋮` grip (double-click to reset), and can be hidden per video with `✕`.
  - Shows **ONLY genuinely available resolutions** (2160p 4K, 1440p 2K, 1080p, 720p, 480p, 360p, HD/SD) with real estimated file sizes.
  - **Audio-Only Downloads & Conversion:** MP3 (320k / 256k / 192k / 128k), M4A (AAC), WebM (Opus), and WAV (Lossless) via bundled FFmpeg, plus automatic Video+Audio FFmpeg merging (MP4 / MKV / Original).
  - Full UTF-8 filename preservation (Bangla, Arabic, Hindi, Japanese, Emoji, English).
- **Intelligent Automatic File Organization**
  - Classifies files automatically by metadata, MIME type, and extension into:
    `Video/`, `Audio/`, `Programs/`, `Documents/`, `Compressed/`, `Images/`, `General/`.
  - Keeps partial/temporary fragments strictly isolated inside `Incomplete/` and `Temporary/` so unfinished files never appear inside completed folders.
  - Automatically places the printable **`Extension Integration Guide`** folder + PDF inside `C:\Users\<YourUsername>\Downloads\Azhar Download Manager\Extension Integration Guide\`.
- **Classic IDM Desktop Experience (Qt6 Dark & Light UI)**
  - **Single-Instance Enforcement:** Strictly one running background process and tray icon — reopening Azhar DM from the Desktop, Taskbar, or Start Menu restores and focuses the existing window instead of opening duplicates.
  - **Left Category Tree:** `All Downloads`, `Video`, `Audio`, `Programs`, `Documents`, `Compressed`, `Images`, `General`, `Unfinished`, `Finished`, `Main Queue`, `Secondary Queue`, and **`Extension Integration Guide`** (`Open PDF Guide` / `Open Guide Folder`).
  - **Complete Context Menu:** `Open`, `Open Folder`, `Show Progress Window`, `Resume`, `Pause`, `Restart`, `Retry`, `Copy URL`, `Copy Download Path`, `Delete`, `Properties`.
  - **Dialogs & Tools:** *Download File Info* (with Download Now / Download Later / Download with Options + optional auto-start mode), *YouTube Media Selector*, auto-opening *Real-Time Segmented Progress Popup*, *Batch / Wildcard / TXT Import*, *Scheduler & Queues*, *Browser Integration Settings*, *Clipboard Monitor*, *Floating Drop Target*, and *System Tray* notifications (Started / Completed / Failed / Queue Completed).

---

## 2. End-User Installation (Zero Prerequisites)

- **Requirements:** 64-bit Windows 10 or Windows 11. **No Python, FFmpeg, or external tools required.**

### Standard Installer (Recommended)
1. Download **`AzharDM-Setup-1.0.0.exe`** (from `release\` or GitHub Releases).
2. Double-click **`AzharDM-Setup-1.0.0.exe`**. *(If Windows SmartScreen warns on an unsigned app, click **More info → Run anyway**.)*
3. Choose the **default install folder** or click **Browse** for a custom location.
4. Choose your shortcut & startup options (**Desktop shortcut**, **Add to Start Menu**, and **Pin to Taskbar** are checked by default; **Start with Windows** is optional).
5. Click **Install**, then **Finish** to launch **Azhar Download Manager**.

### Portable Edition
- Run **`release\AzharDM-Portable\AzharDM.exe`** directly without installing.

---

## 3. Browser Extension Setup (Chrome, Edge, Brave, Opera & Firefox)

> **Simple Printable PDF Manual:** Open [**Extension Integration Guide/AzharDM-Browser-Integration-Guide.pdf**](Extension%20Integration%20Guide/AzharDM-Browser-Integration-Guide.pdf) — also automatically created inside your own Windows user Downloads folder (`C:\Users\<YourUsername>\Downloads\Azhar Download Manager\Extension Integration Guide\`), inside `C:\Program Files\AzharDM\Extension Integration Guide\`, directly in the **Main Window sidebar (`Extension Integration Guide`)**, under **Options → Browser Integration**, and in the Windows Start Menu.
>
> **1-Line Universal Load Unpacked Path (Chrome, Edge, Brave, Opera, Vivaldi):** `C:\Program Files\AzharDM\extension`  
> *(For per-user installs without admin rights: `C:\Users\<YourUsername>\AppData\Local\Programs\AzharDM\extension` — replace `<YourUsername>` with your Windows account name, or paste `%LOCALAPPDATA%\Programs\AzharDM\extension`.)*

> **Why is a one-time 15-second setup needed inside your browser?**  
> For user security, Microsoft Edge, Google Chrome, Brave, Opera, and Firefox block Windows installers from silently injecting local extensions without your approval. Activating the bundled extension once connects your browser so **every clicked download opens in Azhar Download Manager** and **YouTube & Facebook Reels/Videos display the movable `↓ Download this video • Azhar DM ▾` bar cleanly outside the video frame**.

### Quickest Way (Directly Inside Azhar Download Manager)
1. Open **Azhar Download Manager**.
2. Click **Setup Browser Integration** on the bottom banner (or go to **Options → Browser Integration**).
3. Click **Copy Extension Path** (this automatically copies your installed `extension` folder path on your PC, e.g. `C:\Program Files\AzharDM\extension` or `C:\Users\<YourUsername>\AppData\Local\Programs\AzharDM\extension`).
4. Select your browser in the table and click **Open Selected Browser Extensions Page**, then follow the 3 steps for your browser below.

---

### Microsoft Edge
1. Open a new tab and go to `edge://extensions`.
2. Turn **ON** **Developer mode** (toggle on the left sidebar).
3. Click **Load unpacked** (top button).
4. Paste your extension folder path (standard: `C:\Program Files\AzharDM\extension`, or per-user: `C:\Users\<YourUsername>\AppData\Local\Programs\AzharDM\extension`) and click **Select Folder**.
5. Refresh any open YouTube or Facebook tab (**F5**). The movable **↓ Download this video • Azhar DM** bar appears cleanly outside the video frame and can be dragged anywhere on screen.

### Google Chrome
1. Open a new tab and go to `chrome://extensions`.
2. Turn **ON** **Developer mode** (toggle in the top-right corner).
3. Click **Load unpacked** (top-left button).
4. Paste your extension folder path (e.g. `C:\Program Files\AzharDM\extension`) and click **Select Folder**.
5. Refresh any open YouTube tab (**F5**).

### Brave Browser
1. Open `brave://extensions`.
2. Turn **ON** **Developer mode** (top-right toggle).
3. Click **Load unpacked** → select your `extension` folder.
4. Refresh any open YouTube tab (**F5**).

### Opera Browser
1. Open `opera://extensions`.
2. Turn **ON** **Developer mode** (top-right toggle).
3. Click **Load unpacked** → select your `extension` folder.
4. Refresh any open YouTube tab (**F5**).

### Mozilla Firefox
1. Open `about:debugging#/runtime/this-firefox`.
2. Click **Load Temporary Add-on...**.
3. Open your `extension-firefox` folder (e.g. `C:\Program Files\AzharDM\extension-firefox`) and select **`manifest.json`**.
4. Refresh any open YouTube tab (**F5**).

---

### How to Verify Browser Integration Is Working
1. Click the **Azhar Download Manager** extension icon in your browser toolbar — the badge should show **`Connected`** (green) and list your recent downloads.
2. Open **Azhar Download Manager → Options → Browser Integration** — your browser row should show **`Connected`** (and the bottom setup notice stays visible for 30 seconds before auto-hiding, or can be dismissed immediately with `✕`).
3. Open any **YouTube video/Short** or **Facebook Reel/Video** — **`↓ Download this video • Azhar DM ▾`** appears **outside the video frame** so nothing blocks playback. Drag the `⋮⋮` grip to move it anywhere on screen, or click it to pick any available Video resolution (4K / 2K / 1080p / 720p / 480p / 360p / HD / SD) or Audio format (MP3 / M4A / WebM / WAV).
4. Click any downloadable file link (`.zip`, `.exe`, `.pdf`, `.mp4`, GitHub raw files, etc.) — **Azhar Download Manager** will automatically intercept it, cancel the browser's duplicate download, and open the real-time IDM segmented progress window.
5. Keep **Azhar Download Manager** running (closing the window minimizes it safely to the **System Tray** so interception stays active; reopening the app brings back your single existing window).

### Publishing Extensions to Official Stores (Keep Both Online Store & Offline Unpacked!)
Store-ready, POSIX-compliant ZIP packages (validated for Edge Partner Center, Chrome Web Store, Firefox AMO, and Opera Add-ons) are kept directly in **`extension-packages/`** (and mirrored into `release\`):

| Browser | Official Store / Offline ZIP Pack | Offline Unpacked Folder |
|---|---|---|
| **Microsoft Edge** | `extension-packages\AzharDM-Microsoft-Edge-Extension.zip` (Free / \$0) | `extension\` |
| **Google Chrome** | `extension-packages\AzharDM-Google-Chrome-Extension.zip` (\$5 one-time) | `extension\` |
| **Mozilla Firefox** | `extension-packages\AzharDM-Mozilla-Firefox-Extension.zip` (Free / \$0) | `extension-firefox\` |
| **Brave Browser** | `extension-packages\AzharDM-Brave-Extension.zip` | `extension\` |
| **Opera Browser** | `extension-packages\AzharDM-Opera-Extension.zip` | `extension\` |
| **Vivaldi / Arc / Other Chromium** | `extension-packages\AzharDM-Other-Chromium-Extension.zip` | `extension\` |

A 300×300 store listing icon and exact-size promotional/screenshot assets are provided in **`extension-packages\store-assets\`**. See [`extension-packages/README.md`](extension-packages/README.md) for the Microsoft Edge Add-ons Store guide.

- **Official Microsoft Edge Store Extension ID (configured):** `plkfkbdjadacdeaknfcbocopkimcfhci` (`https://microsoftedge.microsoft.com/addons/detail/plkfkbdjadacdeaknfcbocopkimcfhci`)
- Wired into **`adm\browser_integration.py`** (`EDGE_STORE_EXT_ID`) and **`installer\AzharDM.iss`** (`#define EdgeStoreExtId`), so both **Online Edge Store automatic prompts** and **Offline Load Unpacked** stay active side by side!

---

## 4. Complete Usage Guide

- **Add a Single Download:** Click **`+ Add URL`**, paste a direct link or YouTube link, click **Check Link** (auto-probed on paste), pick Category/Quality/Save folder, and click **`↓ Start Download`** or **`Download Later (Queue)`**.
- **Watch Live Segments:** Double-click any active download (or right-click → **Show Progress Window**) to view the live IDM segmented chunk bar, per-connection speeds, per-download speed limiter, and completion action.
- **Batch / Wildcard Downloads:** Click **`Batch`** and paste multiple URLs or wildcard patterns like `https://example.com/archive[01-10].zip`.
- **Scheduler & Queues:** Click **`Scheduler`** to schedule automatic start/stop times for `Main Queue` or `Secondary Queue` and optional post-completion actions (`Exit App`, `Sleep PC`, `Shutdown PC`).
- **Speed Limiter:** Toggle **`Speed Limiter`** in the toolbar or configure the exact KB/s limit in **Options → Connection & Speed**.
- **System Tray & Single Instance:** Closing the window minimizes Azhar DM to the system tray so downloads continue uninterrupted. Reopening Azhar DM from the Desktop, Start Menu, or Taskbar restores your single running window instead of creating duplicates. Right-click the tray icon → **Exit** to quit completely.

---

## 5. Developer Setup from Source (A to Z)

### Prerequisites
- Python 3.10+ (64-bit)
- Inno Setup 6 (only needed to compile the Windows installer)

### Steps
```powershell
# 1. Clone repo
git clone https://github.com/<your-username>/Azhar-DM.git
cd Azhar-DM

# 2. Create virtual environment (recommended)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install Python dependencies
pip install -r requirements.txt

# 4. Download bundled standalone binaries (yt-dlp.exe, qjs.exe, ffmpeg.exe)
powershell -ExecutionPolicy Bypass -File scripts\fetch-binaries.ps1

# 5. Launch from source
python main.py
```

---

## 6. Running Automated Tests

```powershell
python -m unittest discover -s tests -v
```
Verifies:
- 8-connection segmented HTTP download + dynamic work-stealing + byte-for-byte SHA-256 integrity + Bangla RFC 5987 filename parsing
- Mid-flight Pause → SQLite persistence → Resume + SHA-256 integrity
- SQLite crash recovery (`Downloading` → `Paused`)
- Batch wildcard expansion & auto-categorization
- Qt6 MainWindow lifecycle, auto-opening real-time ProgressPopupDialog, single-instance Windows mutex + `/activate` tray-window restore, and local browser bridge (`http://127.0.0.1:45789/ping`)

---

## 7. Building the Portable EXE & One-Click Installer

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build.ps1
```
Produces:
- **`release\AzharDM-Portable\AzharDM.exe`** — ready-to-run portable directory
- **`release\AzharDM-Setup-1.0.0.exe`** — compressed one-click Windows installer (~75 MB)

---

## 8. Publishing to GitHub & Releases

1. Push your clean source code (`bin/*.exe` and `release/` are automatically excluded by `.gitignore` so you never hit GitHub's 100 MB file limit):
   ```powershell
   git init
   git add .
   git commit -m "Initial release v1.0.0"
   git branch -M main
   git remote add origin https://github.com/<your-username>/Azhar-DM.git
   git push -u origin main
   ```
2. On GitHub, go to **Releases → Draft a new release**, tag `v1.0.0`, and attach **`release\AzharDM-Setup-1.0.0.exe`**.

---

## 9. Project Architecture

```text
Azhar-DM/
├── adm/
│   ├── __init__.py          # Version metadata
│   ├── config.py            # Categories, presets, persistent settings, Dark & Light QSS
│   ├── storage.py           # Thread-safe SQLite database with WAL & crash recovery
│   ├── utils.py             # URL classifier, RFC 5987 filename parser, batch wildcards
│   ├── binaries.py          # Bundled yt-dlp / FFmpeg / QuickJS resolver & direct updater
│   ├── http_engine.py       # Dynamic multi-segment HTTP engine + token-bucket speed limiter
│   ├── media_engine.py      # YouTube & 1,000+ site streaming grabber (UTF-8)
│   ├── manager.py           # Queue orchestrator, scheduler, and local browser bridge
│   ├── browser_integration.py # Browser detection & HKCU Native Messaging Host registry manager
│   ├── native_host.py       # Chrome / Edge / Brave / Firefox Native Messaging stdio host
│   ├── widgets.py           # Azhar breathing badge, IDM segmented bar, table delegate, drop target
│   ├── dialogs.py           # File Info, Segmented Progress, Complete, Batch, Scheduler, Options
│   └── main_window.py       # Full IDM main window, category tree, tray icon & clipboard monitor
├── extension/               # Chrome / Edge / Brave / Opera / Vivaldi MV3 unpacked extension (v1.2.3)
├── extension-firefox/       # Mozilla Firefox unpacked extension (azhar-dm@azhar.tools, v1.2.3)
├── extension-packages/      # Store-ready & offline ZIP packs for Edge, Chrome, Firefox, Brave, Opera & Other Chromium + 300x300 store logo
├── Extension Integration Guide/ # Printable multi-browser PDF integration guide
├── assets/                  # azhar.ico & logo.png
├── bin/                     # yt-dlp.exe, ffmpeg.exe, qjs.exe (fetched via script)
├── docs/                    # Real app screenshots
├── installer/               # AzharDM.iss & version_info.txt
├── scripts/                 # build.ps1, package_extensions.py, fetch-binaries.ps1 & generate_browser_guide_pdf.py
├── tests/                   # Automated test suite
├── main.py
├── AzharDM.spec
├── requirements.txt
├── .gitignore
└── README.md
```

---

## 10. Troubleshooting & FAQ

- **Browser extension says "App Closed":** Open Azhar Download Manager (minimizing it to the system tray keeps the local bridge on `127.0.0.1:45789` active).
- **YouTube downloads fail after a YouTube site update:** Open **Options → Browser Integration → Check & Update Engine** for a 1-click `yt-dlp.exe` update.
- **Server shows `Resume Capability: No`:** Some servers disable HTTP `Range` requests; Azhar DM automatically falls back to a clean single-stream download.
- **DRM content (Netflix, Spotify, etc.):** Just like commercial IDM, DRM-encrypted platforms are not supported.
