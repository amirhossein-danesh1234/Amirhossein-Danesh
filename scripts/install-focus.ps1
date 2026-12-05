param([switch]$Startup, [switch]$Open)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$target = Join-Path $env:LOCALAPPDATA 'Programs/Focus Tracker'
$work = Join-Path $env:TEMP ('focus-build-' + [guid]::NewGuid().ToString('N'))
$source = Join-Path $root 'focus-tracker'
$exe = Join-Path $target 'Focus Tracker.exe'

if ((Get-Process -Name 'Focus Tracker' -ErrorAction SilentlyContinue).Path -contains $exe) {
    throw 'Exit Focus Tracker from the system tray before upgrading.'
}
New-Item -ItemType Directory -Path $work -Force | Out-Null
Push-Location $work
try {
    python -c "from PIL import Image; import sys; Image.open(sys.argv[1]).save('focus.ico', sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])" (Join-Path $root 'public/focus/icon.png')
    if ($LASTEXITCODE) { throw 'Icon generation failed.' }
    python -m PyInstaller --noconfirm --clean --windowed --name 'Focus Tracker' --icon focus.ico --add-data "$source/schema.sql;." --add-data "$root/public/focus;assets" --collect-data tzdata --exclude-module PySide6.QtWebEngineCore --exclude-module PySide6.QtWebEngineWidgets --exclude-module PySide6.QtWebEngineQuick "$source/desktop.py"
    if ($LASTEXITCODE) { throw 'Windows packaging failed.' }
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
