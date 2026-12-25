<#
.SYNOPSIS
  Builds the release app and assembles a portable folder: dist\ONI-Rust\

.DESCRIPTION
  dist\ONI-Rust\
    oni.exe                      release build, Windows GUI subsystem (no console), ONI icon + version info
    ffmpeg.exe                   copied from -FfmpegDir when present (video playback); optional
    assets\sensor-themes\        the built-in sensor themes (ONI APEX ...), found next to oni.exe at run time
    LICENSE.txt                  ONI (MIT)
    licenses\                    Inter (SIL OFL 1.1), FFmpeg notice + LGPL-2.1 / GPL-3.0 texts, FFmpeg's own files
    README.txt

  Nothing is installed, no registry value is written and no running ONI is touched.
  The script stops with an error if any check fails (see "Verify" at the end).

.PARAMETER FfmpegDir
  Folder that holds ffmpeg.exe (directly or in bin\). Default: C:\ONI LCD\oni-rs\ffmpeg

.PARAMETER SkipBuild
  Package the existing target\release\oni.exe instead of building it.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File tools\package.ps1
#>
[CmdletBinding()]
param(
    [string]$FfmpegDir = "C:\ONI LCD\oni-rs\ffmpeg",
    [string]$OutDir = "",
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
if (-not $OutDir) { $OutDir = Join-Path $root "dist\ONI-Rust" }

function Step($m) { Write-Host "==> $m" -ForegroundColor Cyan }
function Fail($m) { Write-Host "FAILED: $m" -ForegroundColor Red; exit 1 }

# ---------------------------------------------------------------- build
Push-Location $root
try {
    if (-not $SkipBuild) {
        Step "cargo build --release -p oni-app --bin oni"
        & cargo build --release -p oni-app --bin oni
        if ($LASTEXITCODE -ne 0) { Fail "cargo build" }
    }
} finally { Pop-Location }

$exe = Join-Path $root "target\release\oni.exe"
if (-not (Test-Path $exe)) { Fail "missing $exe (build first or drop -SkipBuild)" }

# ---------------------------------------------------------------- assemble
Step "Assembling $OutDir"
if (Test-Path $OutDir) {
    # only ever clear our own output folder
    if ((Split-Path -Leaf $OutDir) -ne "ONI-Rust") { Fail "refusing to clear $OutDir (expected a folder named ONI-Rust)" }
    Remove-Item -Recurse -Force $OutDir
}
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$lic = Join-Path $OutDir "licenses"
New-Item -ItemType Directory -Force -Path $lic | Out-Null

Copy-Item $exe (Join-Path $OutDir "oni.exe")

$themes = Join-Path $root "crates\oni-themes\assets\sensor-themes"
if (-not (Test-Path $themes)) { Fail "missing built-in themes at $themes" }
New-Item -ItemType Directory -Force -Path (Join-Path $OutDir "assets") | Out-Null
Copy-Item -Recurse $themes (Join-Path $OutDir "assets\sensor-themes")

Copy-Item (Join-Path $root "LICENSE") (Join-Path $OutDir "LICENSE.txt")
Copy-Item (Join-Path $root "assets\fonts\Inter-LICENSE.txt") (Join-Path $lic "Inter-OFL-1.1.txt")
Copy-Item (Join-Path $root "packaging\licenses\LGPL-2.1.txt") (Join-Path $lic "FFmpeg-LGPL-2.1.txt")
Copy-Item (Join-Path $root "packaging\licenses\GPL-3.0.txt") (Join-Path $lic "FFmpeg-GPL-3.0.txt")

# ---------------------------------------------------------------- ffmpeg (optional)
$ffmpeg = $null
foreach ($c in @((Join-Path $FfmpegDir "ffmpeg.exe"), (Join-Path $FfmpegDir "bin\ffmpeg.exe"))) {
    if (Test-Path $c) { $ffmpeg = $c; break }
}
$ffmpegLine = "FFmpeg: not bundled. Photos and GIFs work; for video put ffmpeg.exe next to oni.exe (or on PATH, or set ONI_LCD_FFMPEG)."
if ($ffmpeg) {
    Step "Bundling $ffmpeg"
    Copy-Item $ffmpeg (Join-Path $OutDir "ffmpeg.exe")
    # the build's own license / readme files (gyan.dev and BtbN builds ship them next to bin\)
    $ffroot = Split-Path -Parent $ffmpeg
    if ((Split-Path -Leaf $ffroot) -ieq "bin") { $ffroot = Split-Path -Parent $ffroot }
    Get-ChildItem -Path $ffroot -File -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '^(LICENSE|COPYING|README)' } |
        ForEach-Object { Copy-Item $_.FullName (Join-Path $lic ("FFmpeg-build-" + $_.Name)) }
    $version = (& $ffmpeg -hide_banner -version 2>$null | Select-Object -First 1)
    $config = (& $ffmpeg -hide_banner -version 2>$null | Where-Object { $_ -like "configuration:*" } | Select-Object -First 1)
    $gpl = $config -match "--enable-gpl"
    $licName = if ($gpl) { "GPL-3.0 (this build was configured with --enable-gpl)" } else { "LGPL-2.1-or-later" }
    $ffmpegLine = "FFmpeg: bundled ffmpeg.exe ($version) is licensed under $licName."
    @"
FFmpeg notice
=============

ffmpeg.exe in this folder is an unmodified build of FFmpeg (https://ffmpeg.org).
ONI runs it as a separate program (it is not linked into oni.exe) to decode video for the LCDs.

$version
License: $licName
Build configuration:
$config

FFmpeg source code: https://ffmpeg.org/download.html (the exact source for a given build is linked
from the build provider's page; files named FFmpeg-build-* in this folder come with the build).
License texts: FFmpeg-LGPL-2.1.txt and FFmpeg-GPL-3.0.txt.
"@ | Set-Content -Encoding UTF8 (Join-Path $lic "FFmpeg-NOTICE.txt")
} else {
    Write-Host "    (no ffmpeg.exe in $FfmpegDir - packaging without it)" -ForegroundColor Yellow
    @"
FFmpeg notice
=============

This package does not include FFmpeg. ONI looks for ffmpeg.exe next to oni.exe, then in ffmpeg\ or bin\
next to it, then the ONI_LCD_FFMPEG environment variable and PATH. FFmpeg is licensed under the
LGPL-2.1-or-later (or GPL for --enable-gpl builds): see FFmpeg-LGPL-2.1.txt / FFmpeg-GPL-3.0.txt.
"@ | Set-Content -Encoding UTF8 (Join-Path $lic "FFmpeg-NOTICE.txt")
}

# ---------------------------------------------------------------- README
$appVersion = (Get-Item (Join-Path $OutDir "oni.exe")).VersionInfo.ProductVersion
@"
ONI Thermal LCD Control (Rust) $appVersion
==========================================

Portable build for the Thermalright Trofeo Vision 9.16" (0416:5408) and 6.86" (0416:5302) LCDs.

Start:        oni.exe
Tray only:    oni.exe --start-to-tray      (LCD output runs, the window opens from the tray icon)
Open a page:  oni.exe --page settings      (also forwards to an instance that is already running)
Quit:         oni.exe --quit               (graceful: settings saved, LCD sessions closed)

Settings and themes live in %LOCALAPPDATA%\OniThermalLcd (shared with the Python app).
Keep the assets\ folder next to oni.exe: it holds the built-in sensor themes.

$ffmpegLine

Licenses: LICENSE.txt (ONI, MIT) and the licenses\ folder (Inter font: SIL OFL 1.1; FFmpeg).
"@ | Set-Content -Encoding UTF8 (Join-Path $OutDir "README.txt")

# ---------------------------------------------------------------- verify
Step "Verify"
$problems = @()
foreach ($f in @("oni.exe", "README.txt", "LICENSE.txt", "licenses\Inter-OFL-1.1.txt", "licenses\FFmpeg-NOTICE.txt", "licenses\FFmpeg-LGPL-2.1.txt", "assets\sensor-themes")) {
    if (-not (Test-Path (Join-Path $OutDir $f))) { $problems += "missing $f" }
}
if ((Get-ChildItem -Directory (Join-Path $OutDir "assets\sensor-themes")).Count -lt 1) { $problems += "no built-in sensor themes" }

# PE header: Subsystem 2 = Windows GUI (3 would open a console window)
$bytes = [System.IO.File]::ReadAllBytes((Join-Path $OutDir "oni.exe"))
$pe = [BitConverter]::ToInt32($bytes, 0x3C)
$subsystem = [BitConverter]::ToUInt16($bytes, $pe + 24 + 68)
if ($subsystem -ne 2) { $problems += "oni.exe subsystem is $subsystem (expected 2 = Windows GUI)" }

$vi = (Get-Item (Join-Path $OutDir "oni.exe")).VersionInfo
if ($vi.ProductName -ne "ONI Thermal LCD Control") { $problems += "oni.exe has no version information" }

# the icon resource (ExtractIconEx with index -1 returns how many icons the file holds)
Add-Type -Namespace OniPkg -Name Shell -MemberDefinition '[DllImport("shell32.dll", CharSet = CharSet.Unicode)] public static extern uint ExtractIconEx(string file, int index, System.IntPtr[] large, System.IntPtr[] small, uint count);'
if ([OniPkg.Shell]::ExtractIconEx((Join-Path $OutDir "oni.exe"), -1, $null, $null, 0) -lt 1) { $problems += "oni.exe has no embedded icon" }

if ($problems.Count -gt 0) { $problems | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }; Fail "package check" }

$size = "{0:N1} MB" -f ((Get-ChildItem -Recurse -File $OutDir | Measure-Object Length -Sum).Sum / 1MB)
Write-Host ""
Write-Host "OK  $OutDir  ($size)" -ForegroundColor Green
Write-Host "    oni.exe $($vi.ProductVersion) - GUI subsystem - icon + version info"
Write-Host "    $ffmpegLine"
