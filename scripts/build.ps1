<#
.SYNOPSIS
    Builds Azhar Download Manager (Portable EXE + One-Click Windows Installer).
#>
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

Write-Host "=== [1/4] Verifying required binaries and assets ===" -ForegroundColor Cyan
foreach ($f in @("bin\yt-dlp.exe", "bin\ffmpeg.exe", "bin\qjs.exe", "assets\azhar.ico", "assets\logo.png", "extension\manifest.json", "extension-firefox\manifest.json")) {
    if (-not (Test-Path $f)) { throw "Required file missing: $f" }
}

Write-Host "=== [2/4] Building standalone Qt6 application with PyInstaller ===" -ForegroundColor Cyan
if (Test-Path "build") { Remove-Item -Recurse -Force "build" }
if (Test-Path "dist") { Remove-Item -Recurse -Force "dist" }
if (Test-Path "release\AzharDM-Portable") { Remove-Item -Recurse -Force "release\AzharDM-Portable" }

python -m PyInstaller --noconfirm --clean AzharDM.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }

Write-Host "=== [3/4] Assembling self-contained portable package ===" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path "release" | Out-Null
Move-Item -Path "dist\AzharDM" -Destination "release\AzharDM-Portable"
New-Item -ItemType Directory -Force -Path "release\AzharDM-Portable\bin", "release\AzharDM-Portable\assets", "release\AzharDM-Portable\docs", "release\AzharDM-Portable\Extension Integration Guide" | Out-Null

Copy-Item -Force "bin\yt-dlp.exe" "release\AzharDM-Portable\bin\yt-dlp.exe"
Copy-Item -Force "bin\ffmpeg.exe" "release\AzharDM-Portable\bin\ffmpeg.exe"
Copy-Item -Force "bin\qjs.exe" "release\AzharDM-Portable\bin\qjs.exe"
Copy-Item -Force "assets\azhar.ico" "release\AzharDM-Portable\assets\azhar.ico"
Copy-Item -Force "assets\logo.png" "release\AzharDM-Portable\assets\logo.png"
Copy-Item -Force "Extension Integration Guide\AzharDM-Browser-Integration-Guide.pdf" "release\AzharDM-Portable\Extension Integration Guide\AzharDM-Browser-Integration-Guide.pdf"
Copy-Item -Force "docs\AzharDM-Browser-Integration-Guide.pdf" "release\AzharDM-Portable\docs\AzharDM-Browser-Integration-Guide.pdf"
Copy-Item -Recurse -Force "extension" "release\AzharDM-Portable\extension"
Copy-Item -Recurse -Force "extension-firefox" "release\AzharDM-Portable\extension-firefox"

Write-Host "=== [4/4] Compiling One-Click Windows Installer with Inno Setup ===" -ForegroundColor Cyan
$iscc = @(
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 (ISCC.exe) not found!" }

& $iscc "installer\AzharDM.iss"
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed." }

Remove-Item -Recurse -Force "build", "dist" -ErrorAction SilentlyContinue

Write-Host ""
Write-Host "BUILD COMPLETE!" -ForegroundColor Green
Get-ChildItem "release\*.exe" | Select-Object Name, @{Name="SizeMB";Expression={[math]::Round($_.Length/1MB, 2)}} | Format-Table -AutoSize
