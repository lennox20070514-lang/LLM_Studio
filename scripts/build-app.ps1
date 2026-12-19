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

Write-Host "[3/3] Done!" -ForegroundColor Green
Get-Item "$Root\LLM Station.exe" | Select-Object Name, Length, LastWriteTime
