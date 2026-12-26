param(
    [string]$PythonExe = "python"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

Write-Host "[1/3] Generating high-DPI voice.ico..."
& $PythonExe "scripts\make_icon.py"

Write-Host "[2/3] Building standalone Windows desktop executable (MusicTagStudio.exe)..."
& $PythonExe -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name "MusicTagStudio" `
    --icon "app\static\voice.ico" `
    --add-data "app\static;app\static" `
    --hidden-import "uvicorn.logging" `
    --hidden-import "uvicorn.loops.auto" `
    --hidden-import "uvicorn.protocols.http.auto" `
    --hidden-import "uvicorn.protocols.websockets.auto" `
    --hidden-import "uvicorn.lifespan.on" `
    --hidden-import "uvicorn.lifespan.off" `
    --hidden-import "multipart" `
    --collect-submodules "mutagen" `
    --collect-all "webview" `
    --collect-all "pythonnet" `
    --collect-all "clr_loader" `
    "desktop_main.py"

$ExePath = Join-Path $RepoRoot "dist\MusicTagStudio.exe"
if (-not (Test-Path $ExePath)) {
    throw "Build finished but MusicTagStudio.exe not found at $ExePath"
}

$SizeMB = [math]::Round((Get-Item $ExePath).Length / 1MB, 2)
Write-Host "[3/3] SUCCESS! Built $ExePath ($SizeMB MB)"
