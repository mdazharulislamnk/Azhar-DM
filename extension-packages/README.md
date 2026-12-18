# Azhar Download Manager — Browser Extension ZIP Packs (Online Stores & Offline)

All ZIP packs in this folder are **100% store-ready** (POSIX `/` paths, `manifest.json` at root, `<= 132`-char description, `16/32/48/128` icons, zero unsafe `innerHTML` assignments) and automatically rebuilt whenever you run `scripts\package_extensions.py` or `scripts\build.ps1`.

## Included Extension Packages

| Browser | Ready-to-Upload ZIP Pack | Offline "Load Unpacked" Folder |
|---|---|---|
| **Microsoft Edge** | `AzharDM-Microsoft-Edge-Extension.zip` | `..\extension\` |
| **Google Chrome** | `AzharDM-Google-Chrome-Extension.zip` | `..\extension\` |
| **Mozilla Firefox** | `AzharDM-Mozilla-Firefox-Extension.zip` | `..\extension-firefox\` |
| **Brave Browser** | `AzharDM-Brave-Extension.zip` | `..\extension\` |
| **Opera Browser** | `AzharDM-Opera-Extension.zip` | `..\extension\` |
| **Vivaldi / Arc / Other Chromium** | `AzharDM-Other-Chromium-Extension.zip` | `..\extension\` |

Store Logo for Partner Center: `store-assets\edge-store-logo-300x300.png` (300×300 PNG).

---

## Publishing Officially to Microsoft Edge Add-ons Store (Free / \$0)

1. Go to **[Microsoft Partner Center — Edge Add-ons](https://partner.microsoft.com/dashboard/microsoftedge/overview)** and sign in with your Microsoft account.
2. Click **Create new extension**.
3. Upload **`extension-packages\AzharDM-Microsoft-Edge-Extension.zip`**.
4. In **Properties / Store listings**:
   - Category: **Productivity** (or **Developer Tools**)
   - Upload **`store-assets\edge-store-logo-300x300.png`** as the 300×300 store logo.
   - Add screenshots from `..\docs\` (`screenshot-main-dark.png`, `screenshot-segmented-progress.png`).
   - Justification for `nativeMessaging`, `downloads`, `cookies`, and `<all_urls>`:
     > Connects locally to the user's installed Azhar Download Manager desktop app (`127.0.0.1:45789` / Native Messaging Host `com.azhar.dm`) to accelerate clicked downloads with multi-connection segmented downloading and provide a YouTube/Facebook quality picker. No data is ever sent to any external server.
5. Submit for certification. Once approved, Microsoft Edge Add-ons assigns your official **32-character Store Extension ID** (e.g., `abcdefghijklmnopqrstuvwxyzabcdef`) and Store URL (`https://microsoftedge.microsoft.com/addons/detail/<your-id>`).

---

## Official Microsoft Edge Add-ons Store (Configured!)

- **Official Edge CRX / Extension ID:** `plkfkbdjadacdeaknfcbocopkimcfhci`
- **Microsoft Edge Add-ons Store URL:** `https://microsoftedge.microsoft.com/addons/detail/plkfkbdjadacdeaknfcbocopkimcfhci`
- **Wired into:** `adm/browser_integration.py` (`EDGE_STORE_EXT_ID`) and `installer/AzharDM.iss` (`#define EdgeStoreExtId`).

Both modes now work simultaneously on every PC:
- **Online Install (Automatic IDM-Style Prompt):** Windows Installer registers the Edge Store update key (`HKCU\Software\Microsoft\Edge\Extensions\plkfkbdjadacdeaknfcbocopkimcfhci`) so Edge automatically prompts users to enable your official signed extension, and `com.azhar.dm.chromium.json` pre-whitelists `plkfkbdjadacdeaknfcbocopkimcfhci`.
- **Offline Unpacked Install (Developer Mode):** `extension\` and `extension-firefox\` remain bundled in both the portable build and installer, and `com.azhar.dm.chromium.json` ALSO keeps all unpacked extension IDs whitelisted (and auto-whitelists any new unpacked ID on first ping)!

To also add Chrome Web Store or Firefox AMO once published, paste those IDs/URLs into `adm/browser_integration.py` and `installer/AzharDM.iss` and re-run `scripts\build.ps1`.
