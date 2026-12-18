"""Build and validate store-ready & offline browser extension ZIP packs for Azhar Download Manager.

Produces POSIX-compliant (forward-slash) ZIP packages with manifest.json at archive root
for Microsoft Edge Add-ons Store, Google Chrome Web Store, Mozilla Firefox (AMO),
Brave, Opera, and other Chromium browsers (Vivaldi, Arc, etc.).

Keeps packages inside:
  1) extension-packages/          (git-tracked in project root + bundled in app/installer)
  2) release/                     (legacy + per-browser mirror for GitHub Releases)
"""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXT_CHROMIUM = ROOT / "extension"
EXT_FIREFOX = ROOT / "extension-firefox"
PACKAGES_DIR = ROOT / "extension-packages"
RELEASE_DIR = ROOT / "release"
RELEASE_PACKAGES_DIR = RELEASE_DIR / "extension-packages"

SHARED_FILES = (
    "background.js",
    "content.js",
    "popup.html",
    "popup.js",
    "icons/icon16.png",
    "icons/icon32.png",
    "icons/icon48.png",
    "icons/icon128.png",
)

IGNORED_NAMES = {".DS_Store", "Thumbs.db", "Desktop.ini"}

# All per-browser store/offline packages written into extension-packages/
BROWSER_PACKAGES: list[tuple[str, Path, str]] = [
    ("AzharDM-Microsoft-Edge-Extension.zip", EXT_CHROMIUM, "Microsoft Edge Add-ons Store (Official Upload) & Offline"),
    ("AzharDM-Google-Chrome-Extension.zip", EXT_CHROMIUM, "Google Chrome Web Store & Offline"),
    ("AzharDM-Mozilla-Firefox-Extension.zip", EXT_FIREFOX, "Mozilla Firefox Add-ons (AMO) & Offline"),
    ("AzharDM-Brave-Extension.zip", EXT_CHROMIUM, "Brave Browser (Chromium MV3)"),
    ("AzharDM-Opera-Extension.zip", EXT_CHROMIUM, "Opera Add-ons / Opera Browser (Chromium MV3)"),
    ("AzharDM-Other-Chromium-Extension.zip", EXT_CHROMIUM, "Vivaldi, Arc, Comet & Other Chromium Browsers (MV3)"),
]

# Backwards-compatible mirrors in release/
RELEASE_COMPAT_ZIPS: list[tuple[str, Path]] = [
    ("AzharDM-Chrome-Edge-Extension.zip", EXT_CHROMIUM),
    ("AzharDM-Firefox-Extension.zip", EXT_FIREFOX),
]


def sync_shared_extension_files() -> None:
    """Keep shared JS/HTML/icon files in extension-firefox/ identical to extension/."""
    for rel in SHARED_FILES:
        src = EXT_CHROMIUM / rel
        dst = EXT_FIREFOX / rel
        if not src.is_file():
            raise FileNotFoundError(f"Missing required extension file: {src}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def validate_extension_dir(ext_dir: Path) -> dict:
    """Validate manifest.json and referenced assets against Edge/Chrome/Firefox store rules."""
    manifest_path = ext_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Missing manifest.json in {ext_dir}")

    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    for req in ("manifest_version", "name", "version", "description"):
        if not data.get(req):
            raise ValueError(f"{manifest_path}: missing required field '{req}'")

    desc = str(data["description"])
    if len(desc) > 132:
        raise ValueError(
            f"{manifest_path}: description is {len(desc)} chars (Edge/Chrome store limit is 132 chars)"
        )

    # Ensure every declared icon exists on disk
    icons = data.get("icons") or {}
    for size_key, rel_icon in icons.items():
        icon_file = ext_dir / rel_icon
        if not icon_file.is_file():
            raise FileNotFoundError(f"{manifest_path}: missing icon '{rel_icon}' for size {size_key}")

    return data


def build_store_zip(src_dir: Path, out_zip: Path) -> int:
    """Create a ZIP archive with manifest.json at root and strict POSIX '/' entry paths."""
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with zipfile.ZipFile(out_zip, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in sorted(src_dir.rglob("*")):
            if path.is_dir() or path.name in IGNORED_NAMES or path.suffix.lower() == ".zip":
                continue
            arcname = path.relative_to(src_dir).as_posix()
            zf.write(path, arcname=arcname)
            count += 1

    # Verify archive integrity and strict POSIX forward-slash paths
    with zipfile.ZipFile(out_zip, mode="r") as zf:
        names = zf.namelist()
        if "manifest.json" not in names:
            raise RuntimeError(f"{out_zip}: manifest.json is not at archive root!")
        bad = [n for n in names if "\\" in n]
        if bad:
            raise RuntimeError(f"{out_zip}: found non-POSIX backslash entries: {bad}")
        if zf.testzip() is not None:
            raise RuntimeError(f"{out_zip}: ZIP CRC integrity check failed!")
    return count


def package_all() -> list[Path]:
    """Sync shared assets, validate manifests, and build all browser extension ZIP packs."""
    sync_shared_extension_files()
    mv3_manifest = validate_extension_dir(EXT_CHROMIUM)
    ff_manifest = validate_extension_dir(EXT_FIREFOX)
    print(
        f"Validated manifests: Chromium MV3 v{mv3_manifest['version']} "
        f"(desc={len(mv3_manifest['description'])} chars), "
        f"Firefox MV2 v{ff_manifest['version']} (desc={len(ff_manifest['description'])} chars)"
    )

    PACKAGES_DIR.mkdir(parents=True, exist_ok=True)
    RELEASE_PACKAGES_DIR.mkdir(parents=True, exist_ok=True)

    built: list[Path] = []
    for zip_name, src_dir, label in BROWSER_PACKAGES:
        dest = PACKAGES_DIR / zip_name
        file_count = build_store_zip(src_dir, dest)
        shutil.copy2(dest, RELEASE_PACKAGES_DIR / zip_name)
        built.append(dest)
        print(f"  [OK] extension-packages/{zip_name} ({dest.stat().st_size:,} bytes, {file_count} files) - {label}")

    for zip_name, src_dir in RELEASE_COMPAT_ZIPS:
        dest = RELEASE_DIR / zip_name
        file_count = build_store_zip(src_dir, dest)
        built.append(dest)
        print(f"  [OK] release/{zip_name} ({dest.stat().st_size:,} bytes, {file_count} files)")

    return built


if __name__ == "__main__":
    package_all()
