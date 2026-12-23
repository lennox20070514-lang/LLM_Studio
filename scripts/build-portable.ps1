# Build standalone portable single-file dist\LLM Studio.exe (no Python/uv required on target PC).
# Usage: powershell -ExecutionPolicy Bypass -File scripts\build-portable.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "[1/4] Generating multi-resolution icon..." -ForegroundColor Cyan
uv run python scripts\make_icon.py

Write-Host "[2/4] Packaging standalone single-file LLM Studio.exe via PyInstaller..." -ForegroundColor Cyan
uv run pyinstaller --noconfirm --clean --onefile --windowed `
    --name "LLM Studio" `
    --icon assets\icon.ico `
    --add-data "web;web" `
    --add-data "assets\icon.ico;assets" `
    --collect-data webview --collect-binaries webview `
    --hidden-import webview.platforms.winforms --hidden-import webview.platforms.edgechromium `
    --collect-all pythonnet --collect-all clr_loader `
    --hidden-import uvicorn.logging `
    --hidden-import uvicorn.loops --hidden-import uvicorn.loops.auto --hidden-import uvicorn.loops.asyncio `
    --hidden-import uvicorn.protocols --hidden-import uvicorn.protocols.http --hidden-import uvicorn.protocols.http.auto --hidden-import uvicorn.protocols.http.h11_impl `
    --hidden-import uvicorn.protocols.websockets --hidden-import uvicorn.protocols.websockets.auto `
    --hidden-import uvicorn.lifespan --hidden-import uvicorn.lifespan.on `
    --hidden-import python_multipart --hidden-import multipart `
    --exclude-module tkinter --exclude-module unittest --exclude-module pydoc `
    --exclude-module webview.platforms.android --exclude-module webview.platforms.cocoa `
    --exclude-module webview.platforms.gtk --exclude-module webview.platforms.qt `
    llm_station.py

if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[3/4] Copying portable exe to workspace root & refreshing Windows icon cache..." -ForegroundColor Cyan
Copy-Item "dist\LLM Studio.exe" "$Root\LLM Studio.exe" -Force
Remove-Item "$Root\LLM Station.exe","dist\LLM Station.exe" -Force -ErrorAction SilentlyContinue
ie4uinit.exe -show 2>$null
uv run python -c "import ctypes; ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)"

Write-Host "[4/4] Build complete:" -ForegroundColor Green
Get-Item "dist\LLM Studio.exe" | Select-Object Name, @{n="MB";e={[math]::Round($_.Length/1MB, 1)}}, LastWriteTime
