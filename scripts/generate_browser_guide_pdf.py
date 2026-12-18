"""Generate a polished, multi-page PDF Browser Integration Guide for Azhar Download Manager."""

from __future__ import annotations

from pathlib import Path
from fpdf import FPDF

ROOT = Path(__file__).resolve().parent.parent
LOGO = ROOT / "assets" / "logo.png"
GUIDE_DIR_PDF = ROOT / "Extension Integration Guide" / "AzharDM-Browser-Integration-Guide.pdf"
OUT_PDF = ROOT / "docs" / "AzharDM-Browser-Integration-Guide.pdf"


class ADMGuidePDF(FPDF):
    def header(self) -> None:
        if self.page_no() == 1:
            return
        self.set_fill_color(11, 17, 32)
        self.rect(0, 0, 210, 14, "F")
        self.set_text_color(56, 189, 248)
        self.set_font("Helvetica", "B", 9)
        self.set_xy(14, 4)
        self.cell(120, 6, "Azhar Download Manager (ADM) - Browser Integration Guide")
        self.set_text_color(148, 163, 184)
        self.set_font("Helvetica", "", 8.5)
        self.cell(0, 6, f"Page {self.page_no()}", align="R")
        self.ln(14)

    def footer(self) -> None:
        self.set_y(-13)
        self.set_draw_color(203, 213, 225)
        self.line(14, self.get_y(), 196, self.get_y())
        self.set_y(-11)
        self.set_font("Helvetica", "", 8)
        self.set_text_color(100, 116, 139)
        self.cell(0, 6, "Azhar Download Manager v1.0.0  |  Built by Azhar  |  Chrome, Edge, Firefox, Brave & Opera", align="C")

    def section_title(self, num: str, title: str) -> None:
        self.ln(3)
        self.set_fill_color(224, 242, 254)
        self.set_text_color(2, 132, 199)
        self.set_font("Helvetica", "B", 11.5)
        self.cell(0, 8.5, f"  {num}. {title}", fill=True, new_x="LMARGIN", new_y="NEXT")
        self.ln(2.5)
        self.set_text_color(15, 23, 42)

    def browser_card(self, name: str, url: str, folder: str, steps: list[str], accent: tuple[int, int, int]) -> None:
        self.set_draw_color(203, 213, 225)
        self.set_fill_color(248, 250, 252)
        y_start = self.get_y()

        # Card header bar
        self.set_fill_color(*accent)
        self.set_text_color(255, 255, 255)
        self.set_font("Helvetica", "B", 10.5)
        self.cell(92, 7.5, f"  {name}", fill=True)
        self.set_font("Courier", "B", 9.0)
        self.cell(0, 7.5, f"{url}  ", fill=True, align="R", new_x="LMARGIN", new_y="NEXT")

        # Body
        self.set_fill_color(248, 250, 252)
        self.set_text_color(30, 41, 59)
        self.set_font("Helvetica", "", 9.3)
        body_y = self.get_y()
        self.ln(2)
        for i, step in enumerate(steps, 1):
            self.set_x(18)
            self.set_font("Helvetica", "B", 9.2)
            self.set_text_color(*accent)
            self.cell(6, 5.4, f"{i}.")
            self.set_font("Helvetica", "", 9.2)
            self.set_text_color(30, 41, 59)
            self.multi_cell(170, 5.4, step, new_x="LMARGIN", new_y="NEXT")

        self.set_x(18)
        self.set_font("Helvetica", "B", 8.8)
        self.set_text_color(71, 85, 105)
        self.cell(28, 5.5, "Folder to pick:")
        self.set_font("Courier", "", 8.6)
        self.set_text_color(2, 132, 199)
        self.cell(0, 5.5, folder, new_x="LMARGIN", new_y="NEXT")
        self.ln(1.5)
        y_end = self.get_y()
        self.set_draw_color(203, 213, 225)
        self.rect(14, y_start, 182, y_end - y_start)
        self.ln(4)

    def info_box(self, title: str, text: str, bg: tuple[int, int, int] = (239, 246, 255), border: tuple[int, int, int] = (59, 130, 246)) -> None:
        y0 = self.get_y()
        self.set_fill_color(*bg)
        self.set_draw_color(*border)
        self.set_xy(17, y0 + 2.5)
        self.set_font("Helvetica", "B", 9.5)
        self.set_text_color(*border)
        self.cell(0, 5.5, title, new_x="LMARGIN", new_y="NEXT")
        self.set_x(17)
        self.set_font("Helvetica", "", 9.0)
        self.set_text_color(30, 41, 59)
        self.multi_cell(176, 5.0, text, new_x="LMARGIN", new_y="NEXT")
        y1 = self.get_y() + 2.5
        # Redraw filled box behind text cleanly using border rect
        self.rect(14, y0, 182, y1 - y0)
        self.set_fill_color(*border)
        self.rect(14, y0, 2.2, y1 - y0, "F")
        self.set_y(y1 + 3)


def generate_pdf() -> Path:
    OUT_PDF.parent.mkdir(parents=True, exist_ok=True)
    pdf = ADMGuidePDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.set_margins(14, 14, 14)

    # =========================================================================
    # PAGE 1: Cover Banner, What It Does, Quick Setup & Default Folder Paths
    # =========================================================================
    pdf.add_page()

    # Hero Header Banner
    pdf.set_fill_color(11, 17, 32)
    pdf.rect(0, 0, 210, 44, "F")
    pdf.set_fill_color(56, 189, 248)
    pdf.rect(0, 44, 210, 1.8, "F")

    if LOGO.exists():
        pdf.image(str(LOGO), x=14, y=9, w=26, h=26)

    pdf.set_xy(45, 11)
    pdf.set_text_color(248, 250, 252)
    pdf.set_font("Helvetica", "B", 19)
    pdf.cell(0, 8, "Azhar Download Manager", new_x="LMARGIN", new_y="NEXT")

    pdf.set_x(45)
    pdf.set_text_color(56, 189, 248)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 7, "Complete Browser Integration Guide", new_x="LMARGIN", new_y="NEXT")

    pdf.set_x(45)
    pdf.set_text_color(148, 163, 184)
    pdf.set_font("Helvetica", "", 9.2)
    pdf.cell(0, 5.5, "Google Chrome  |  Microsoft Edge  |  Mozilla Firefox  |  Brave  |  Opera  |  Other Chromium Browsers")

    pdf.set_y(51)

    # What Browser Integration Unlocks
    pdf.section_title("1", "What Browser Integration Enables")
    bullets = [
        ("Automatic Download Catching:", "Every clicked file download (.zip, .exe, .pdf, .mp4, .iso, GitHub raw files, etc.) is automatically intercepted by Azhar Download Manager and accelerated with up to 32 parallel connections."),
        ("No Duplicate Downloads:", "Once Azhar DM takes ownership, the browser's slower built-in download is automatically cancelled."),
        ("YouTube & Facebook Movable Video Bar:", "Shows a sleek, draggable 'Download this video - Azhar DM' bar cleanly OUTSIDE the video frame on YouTube Videos/Shorts and Facebook Reels/Videos (drag the grip icon to move anywhere) with real resolutions (4K/2K/1080p/720p/480p/360p) and Audio (MP3/M4A/WebM/WAV)."),
        ("Session Cookies & Auto-Launch:", "Passes browser Referer & cookies for logged-in downloads and auto-launches Azhar DM via Native Messaging if the app was closed."),
        ("Live History Sync:", "View recent download progress and toggle per-category interception right from your browser toolbar."),
    ]
    for lead, desc in bullets:
        pdf.set_x(16)
        pdf.set_font("Helvetica", "B", 9.3)
        pdf.set_text_color(2, 132, 199)
        pdf.cell(5, 5.2, ">")
        pdf.set_text_color(15, 23, 42)
        pdf.write(5.2, f"{lead} ")
        pdf.set_font("Helvetica", "", 9.3)
        pdf.set_text_color(51, 65, 85)
        pdf.write(5.2, desc)
        pdf.ln(6.2)

    pdf.ln(2)
    pdf.info_box(
        "Simple 1-Path Universal Setup (Works on Every Windows PC Worldwide)",
        "Folder to select in 'Load unpacked':   C:\\Program Files\\AzharDM\\extension\n"
        "1) Open your browser's Extensions page (edge://extensions, chrome://extensions, brave://extensions, opera://extensions).\n"
        "2) Switch ON 'Developer mode'  ->  3) Click 'Load unpacked'  ->  paste C:\\Program Files\\AzharDM\\extension  ->  Select Folder!\n"
        "Per-user install (no admin): C:\\Users\\<YourUsername>\\AppData\\Local\\Programs\\AzharDM\\extension  (or %LOCALAPPDATA%\\Programs\\AzharDM\\extension)\n"
        "Note: Replace <YourUsername> with your own Windows account name. 'AzharDM' is the application folder name.",
        bg=(240, 253, 244),
        border=(22, 163, 74),
    )

    # Quickest Way inside Azhar DM
    pdf.section_title("2", "Fastest Setup (Directly Inside Azhar Download Manager)")
    quick_steps = [
        "Install and open Azhar Download Manager (keep it running or minimized in the Windows System Tray).",
        "Click 'Setup Browser Integration' on the bottom banner (or go to Options -> Browser Integration).",
        "Click 'Copy Extension Path' - it automatically copies the exact extension folder path on YOUR PC.",
        "Select your browser in the table and click 'Open Selected Browser Extensions Page'.",
        "Turn ON Developer Mode, click 'Load unpacked', paste the copied path, and click Select Folder!",
    ]
    for i, st in enumerate(quick_steps, 1):
        pdf.set_x(16)
        pdf.set_font("Helvetica", "B", 9.5)
        pdf.set_text_color(22, 163, 74)
        pdf.cell(7, 5.8, f"{i}.")
        pdf.set_font("Helvetica", "", 9.4)
        pdf.set_text_color(15, 23, 42)
        pdf.multi_cell(172, 5.8, st, new_x="LMARGIN", new_y="NEXT")

    pdf.ln(3)
    # Default Paths Reference Table
    pdf.section_title("3", "Where Your Extension Folders Are Located")
    pdf.set_fill_color(15, 23, 42)
    pdf.set_text_color(248, 250, 252)
    pdf.set_font("Helvetica", "B", 8.8)
    pdf.cell(32, 7, "  Install Type", border=1, fill=True)
    pdf.cell(82, 7, "  Chrome / Edge / Brave / Opera", border=1, fill=True)
    pdf.cell(68, 7, "  Mozilla Firefox", border=1, fill=True, new_x="LMARGIN", new_y="NEXT")

    rows = [
        ("Standard (All)", r"C:\Program Files\AzharDM\extension", r"C:\Program Files\AzharDM\extension-firefox"),
        ("Per-User", r"C:\Users\<User>\AppData\Local\Programs\AzharDM\extension", r"%LOCALAPPDATA%\Programs\AzharDM\extension-firefox"),
        ("Portable", r"<YourPortableFolder>\extension", r"<YourPortableFolder>\extension-firefox"),
    ]
    for idx, (col1, col2, col3) in enumerate(rows):
        pdf.set_fill_color(248, 250, 252) if idx % 2 == 0 else pdf.set_fill_color(255, 255, 255)
        pdf.set_text_color(15, 23, 42)
        pdf.set_font("Helvetica", "B", 8.0)
        pdf.cell(32, 7.0, f"  {col1}", border=1, fill=True)
        pdf.set_font("Courier", "", 6.2)
        pdf.cell(82, 7.0, f" {col2}", border=1, fill=True)
        pdf.cell(68, 7.0, f" {col3}", border=1, fill=True, new_x="LMARGIN", new_y="NEXT")

    # =========================================================================
    # PAGE 2: Step-by-Step Guides for Edge, Chrome, Brave, Opera & Vivaldi
    # =========================================================================
    pdf.add_page()
    pdf.section_title("4", "Step-by-Step Setup: Edge, Chrome, Brave, Opera & Other Chromium Browsers")

    pdf.browser_card(
        "Microsoft Edge",
        "edge://extensions",
        r"C:\Program Files\AzharDM\extension  (or %LOCALAPPDATA%\Programs\AzharDM\extension)",
        [
            "Open Microsoft Edge, type  edge://extensions  in the address bar, and press Enter.",
            "On the left sidebar (or bottom-left), switch ON the 'Developer mode' toggle.",
            "Click the 'Load unpacked' button near the top of the page.",
            "Paste your extension folder path into the folder dialog and click 'Select Folder'.",
            "Pin the Azhar DM icon to your toolbar (puzzle icon -> eye icon) and press F5 on any open YouTube/Facebook tab.",
        ],
        accent=(0, 120, 212),
    )

    pdf.browser_card(
        "Google Chrome",
        "chrome://extensions",
        r"C:\Program Files\AzharDM\extension  (or %LOCALAPPDATA%\Programs\AzharDM\extension)",
        [
            "Open Google Chrome, type  chrome://extensions  in the address bar, and press Enter.",
            "In the top-right corner, turn ON 'Developer mode'.",
            "Click 'Load unpacked' in the top-left toolbar.",
            "Select your Azhar DM 'extension' folder and click 'Select Folder'.",
            "Refresh any open YouTube or Facebook tab (F5) to activate the movable outside-video download bar.",
        ],
        accent=(26, 115, 232),
    )

    pdf.browser_card(
        "Brave Browser",
        "brave://extensions",
        r"C:\Program Files\AzharDM\extension",
        [
            "Open Brave, type  brave://extensions  in the address bar, and press Enter.",
            "Turn ON 'Developer mode' (top-right toggle).",
            "Click 'Load unpacked' and select the Azhar DM 'extension' folder.",
            "Refresh YouTube/Facebook tabs (F5). Note: Azhar DM works smoothly even with Brave Shields enabled.",
        ],
        accent=(234, 88, 12),
    )

    pdf.browser_card(
        "Opera & Other Chromium Browsers",
        "opera://extensions  |  vivaldi://extensions",
        r"C:\Program Files\AzharDM\extension",
        [
            "Open your browser's Extensions page (opera://extensions or vivaldi://extensions).",
            "Enable 'Developer mode' in the top-right corner.",
            "Click 'Load unpacked' and choose the Azhar DM 'extension' folder.",
            "Reload open YouTube/Facebook tabs to see the 'Download this video - Azhar DM' bar.",
        ],
        accent=(185, 28, 28),
    )

    # =========================================================================
    # PAGE 3: Mozilla Firefox, Verification Checklist, Troubleshooting & Store
    # =========================================================================
    pdf.add_page()
    pdf.section_title("5", "Step-by-Step Setup: Mozilla Firefox")

    pdf.browser_card(
        "Mozilla Firefox",
        "about:debugging#/runtime/this-firefox",
        r"C:\Program Files\AzharDM\extension-firefox\manifest.json",
        [
            "Open Mozilla Firefox and go to  about:debugging#/runtime/this-firefox  in the address bar.",
            "Click the 'Load Temporary Add-on...' button.",
            "Browse into the 'extension-firefox' folder and select the file named  manifest.json.",
            "Azhar Download Manager Integration is now active! Refresh YouTube/Facebook tabs (F5) and test any download link.",
            "Tip for permanent Firefox install: Sign the included extension-packages\\AzharDM-Mozilla-Firefox-Extension.zip for free on addons.mozilla.org (AMO) - once signed (.xpi), drag-and-drop it into Firefox permanently.",
        ],
        accent=(217, 119, 6),
    )

    pdf.section_title("6", "How to Verify Everything Is Working")
    checks = [
        ("Green 'Connected' Badge:", "Click the Azhar DM icon in your browser toolbar - the pill should show 'Connected' in green and list your recent downloads."),
        ("Desktop Status Table:", "Open Azhar Download Manager -> Options -> Browser Integration - your browser row shows 'Connected' and the bottom setup banner auto-hides after 30 seconds."),
        ("YouTube & Facebook Bar:", "Open any YouTube video/Short or Facebook Reel/Video - 'Download this video - Azhar DM' appears outside the video frame so nothing blocks playback. Drag the left grip to move it anywhere, or click it to pick 4K/2K/1080p/720p or MP3/M4A/WAV."),
        ("Click-to-Download Test:", "Click any file download link (.pdf, .zip, .exe, GitHub raw file, etc.). The browser cancels its built-in download and Azhar DM pops up Download File Info + the real-time segmented progress box!"),
    ]
    for lead, body in checks:
        pdf.set_x(16)
        pdf.set_font("Helvetica", "B", 9.2)
        pdf.set_text_color(22, 163, 74)
        pdf.cell(6, 5.2, "[OK]")
        pdf.set_x(24)
        pdf.set_text_color(15, 23, 42)
        pdf.write(5.2, f"{lead} ")
        pdf.set_font("Helvetica", "", 9.1)
        pdf.set_text_color(51, 65, 85)
        pdf.write(5.2, body)
        pdf.ln(6.2)

    pdf.ln(2)
    pdf.section_title("7", "Troubleshooting")
    issues = [
        ("Extension shows 'Disconnected' or 'App Closed'", "Open Azhar Download Manager. Closing its main window minimizes it safely to the System Tray so background interception stays active (re-opening the app brings back your single existing window)."),
        ("Clicked file still downloaded in Edge/Chrome", "1) Open the extension popup and verify 'Enable automatic download interception' is checked and your category (Documents, Programs, Video, etc.) is checked. 2) After reinstalling Azhar DM, click Reload on the extension in edge://extensions or chrome://extensions."),
        ("YouTube or Facebook button does not appear", "Press F5 to refresh the tab after loading the extension. Make sure you are not in Fullscreen mode (the bar hides automatically in Fullscreen so it never blocks video)."),
        ("Want automatic IDM-style browser popups (Online Store + Offline Unpacked)?", "Upload extension-packages\\AzharDM-Microsoft-Edge-Extension.zip to Microsoft Edge Add-ons Store ($0 Free), AzharDM-Google-Chrome-Extension.zip to Chrome Web Store, or AzharDM-Mozilla-Firefox-Extension.zip to AMO. Paste the Store ID into adm\\browser_integration.py and installer\\AzharDM.iss, then rebuild with scripts\\build.ps1. Both online store and offline Load Unpacked work together!"),
    ]
    for prob, fix in issues:
        pdf.set_x(16)
        pdf.set_font("Helvetica", "B", 9.1)
        pdf.set_text_color(185, 28, 28)
        pdf.multi_cell(178, 5.0, f"Issue: {prob}", new_x="LMARGIN", new_y="NEXT")
        pdf.set_x(19)
        pdf.set_font("Helvetica", "", 8.9)
        pdf.set_text_color(30, 41, 59)
        pdf.multi_cell(175, 4.9, f"Solution: {fix}", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)

    GUIDE_DIR_PDF.parent.mkdir(parents=True, exist_ok=True)
    OUT_PDF.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(GUIDE_DIR_PDF))
    pdf.output(str(OUT_PDF))
    return GUIDE_DIR_PDF


if __name__ == "__main__":
    out = generate_pdf()
    print(f"Generated PDF guide:\n  1) {GUIDE_DIR_PDF} ({GUIDE_DIR_PDF.stat().st_size:,} bytes)\n  2) {OUT_PDF} ({OUT_PDF.stat().st_size:,} bytes)")
