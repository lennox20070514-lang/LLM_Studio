$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "[1/3] Generating icon..." -ForegroundColor Cyan
uv run python scripts\make_icon.py

Write-Host "[2/3] Compiling native zero-console launcher (LLM Station.exe)..." -ForegroundColor Cyan
$Csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $Csc)) {
    Write-Error "未找到 Windows .NET 编译器: $Csc"
    exit 1
}

& $Csc /nologo /optimize /target:winexe `
    /win32icon:"$Root\assets\icon.ico" `
    /reference:System.Windows.Forms.dll `
    /out:"$Root\LLM Station.exe" `
    "$Root\launcher\Launcher.cs"

if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[3/3] Refreshing Windows icon cache..." -ForegroundColor Cyan
ie4uinit.exe -show 2>$null
uv run python -c "import ctypes; ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)"

Get-Item "$Root\LLM Station.exe" | Select-Object Name, Length, LastWriteTime
