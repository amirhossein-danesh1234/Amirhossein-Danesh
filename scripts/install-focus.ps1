param([switch]$Startup, [switch]$Open, [switch]$ReplaceIdle, [string]$PeydaFontDirectory)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$target = Join-Path $env:LOCALAPPDATA 'Programs/Focus Tracker'
$work = Join-Path $env:TEMP ('focus-build-' + [guid]::NewGuid().ToString('N'))
$source = Join-Path $root 'focus-tracker'
$exe = Join-Path $target 'Focus Tracker.exe'

New-Item -ItemType Directory -Path $work -Force | Out-Null
Push-Location $work
try {
    python -c "from PIL import Image; import sys; Image.open(sys.argv[1]).save('focus.ico', sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])" (Join-Path $root 'public/focus/icon.png')
    if ($LASTEXITCODE) { throw 'Icon generation failed.' }
    $fontArgs = @()
    if ($PeydaFontDirectory) {
        $fontBundle = Join-Path $work 'peyda'
        New-Item -ItemType Directory -Path $fontBundle | Out-Null
        foreach ($file in 'Peyda-Regular.ttf','Peyda-SemiBold.ttf','Peyda-Bold.ttf') {
            Copy-Item -LiteralPath (Join-Path $PeydaFontDirectory $file) -Destination $fontBundle
        }
        $fontArgs = @('--add-data', "$fontBundle;assets/fonts")
    }
    python -m PyInstaller --noconfirm --clean --windowed --name 'Focus Tracker' --icon focus.ico --add-data "$source/schema.sql;." --add-data "$source/performance_schema.sql;." --add-data "$source/ui;assets" --add-data "$root/public/focus;assets" --collect-data tzdata --collect-all webview --hidden-import webview.platforms.winforms --hidden-import pystray._win32 --exclude-module PySide6 --exclude-module PyQt6 --exclude-module PyQt5 @fontArgs "$source/desktop.py"
    if ($LASTEXITCODE) { throw 'Windows packaging failed.' }
    $running = @(Get-Process -Name 'Focus Tracker' -ErrorAction SilentlyContinue | Where-Object Path -eq $exe)
    if ($running.Count) {
        if (!$ReplaceIdle) { throw 'Exit Focus Tracker from the system tray before upgrading.' }
        $db = Join-Path $env:LOCALAPPDATA 'Focus Tracker/focus.sqlite'
        $checkIdle = @'
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

with closing(sqlite3.connect(Path(sys.argv[1]).as_uri() + "?mode=ro", uri=True)) as db:
    sys.exit(bool(db.execute("SELECT 1 FROM sessions WHERE status != ? LIMIT 1", ("done",)).fetchone()))
'@
        python -c $checkIdle $db
        if ($LASTEXITCODE) { throw 'The existing timer may have an active session. End it before upgrading.' }
        $running | Stop-Process -ErrorAction Stop
        foreach ($process in $running) {
            if (!$process.WaitForExit(8000)) { throw 'The old process did not exit.' }
        }
    }
    New-Item -ItemType Directory -Path $target -Force | Out-Null
    Copy-Item -LiteralPath 'dist/Focus Tracker/Focus Tracker.exe','dist/Focus Tracker/_internal' -Destination $target -Recurse -Force
    $programs = [Environment]::GetFolderPath('Programs')
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut((Join-Path $programs 'Focus Tracker.lnk'))
    $shortcut.TargetPath = $exe
    $shortcut.WorkingDirectory = $target
    $shortcut.IconLocation = "$exe,0"
    $shortcut.Description = 'Focus Tracker'
    $shortcut.Save()
    if ($Startup) {
        $run = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
        if (!(Test-Path -LiteralPath $run)) { New-Item -Path $run | Out-Null }
        New-ItemProperty -Path $run -Name 'Focus Tracker' -PropertyType String -Value ('"' + $exe + '" --startup') -Force | Out-Null
    }
    if ($Open) { Start-Process -FilePath $exe -WorkingDirectory $target -WindowStyle Normal }
    Write-Output $exe
}
finally {
    Pop-Location
    $resolved = (Resolve-Path -LiteralPath $work).Path
    $allowed = [IO.Path]::GetFullPath($env:TEMP).TrimEnd('\') + '\focus-build-'
    if ($resolved.StartsWith($allowed, [StringComparison]::OrdinalIgnoreCase)) {
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
