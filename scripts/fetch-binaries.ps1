<#
.SYNOPSIS
    Downloads yt-dlp.exe, qjs.exe, and ffmpeg.exe into bin/ for fresh Git clones.
#>
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$BinDir = Join-Path $ProjectRoot "bin"
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null

Write-Host "[1/3] Downloading latest standalone yt-dlp.exe..." -ForegroundColor Cyan
Invoke-WebRequest -Uri "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe" `
    -OutFile (Join-Path $BinDir "yt-dlp.exe") -UseBasicParsing

Write-Host "[2/3] Downloading latest QuickJS-NG (qjs.exe)..." -ForegroundColor Cyan
$qjsResp = Invoke-WebRequest -Uri "https://github.com/quickjs-ng/quickjs/releases/latest" `
    -UseBasicParsing -MaximumRedirection 5
$qjsTag = ($qjsResp.BaseResponse.ResponseUri.AbsolutePath -split '/')[-1]
Invoke-WebRequest -Uri "https://github.com/quickjs-ng/quickjs/releases/download/$qjsTag/qjs-windows-x86_64.exe" `
    -OutFile (Join-Path $BinDir "qjs.exe") -UseBasicParsing

$ffmpegDest = Join-Path $BinDir "ffmpeg.exe"
if (-not (Test-Path $ffmpegDest)) {
    Write-Host "[3/3] Downloading static FFmpeg essentials build..." -ForegroundColor Cyan
    $tmpZip = Join-Path $env:TEMP "ffmpeg-release-essentials.zip"
    $tmpExtract = Join-Path $env:TEMP "ffmpeg-extract"
    if (Test-Path $tmpExtract) { Remove-Item -Recurse -Force $tmpExtract }
    Invoke-WebRequest -Uri "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" `
        -OutFile $tmpZip -UseBasicParsing
    Expand-Archive -Path $tmpZip -DestinationPath $tmpExtract -Force
    $found = Get-ChildItem -Path $tmpExtract -Recurse -Filter "ffmpeg.exe" | Select-Object -First 1
    Copy-Item -Force $found.FullName $ffmpegDest
    Remove-Item -Force $tmpZip -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force $tmpExtract -ErrorAction SilentlyContinue
}

Write-Host "All binaries ready in bin\." -ForegroundColor Green
