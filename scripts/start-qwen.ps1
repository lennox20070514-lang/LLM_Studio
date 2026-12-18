param(
    [ValidateSet("9b", "14b")]
    [string]$Model = "9b",
    [int]$Ctx = 0,
    [switch]$Think,
    [int]$Port = 18080,
    [string]$ApiKey = ""
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Server = Join-Path $Root "data\runtimes\llama.cpp\llama-server.exe"
$ModelDir = Join-Path $Root "data\models\gguf"

if (-not (Test-Path $Server)) {
    Write-Error "未找到 llama-server.exe: $Server"
    exit 1
}

if ($Model -eq "9b") {
    $ModelPath = Join-Path $ModelDir "Qwen3.5-9B-UD-Q4_K_XL.gguf"
    $Alias = "qwen3.5-9b"
    if ($Ctx -le 0) { $Ctx = 32768 }
} else {
    $ModelPath = Join-Path $ModelDir "Qwen3-14B-UD-Q4_K_XL.gguf"
    $Alias = "qwen3-14b"
    if ($Ctx -le 0) { $Ctx = 16384 }
}

if (-not (Test-Path $ModelPath)) {
    Write-Error "未找到模型文件: $ModelPath"
    exit 1
}

$ArgsList = @(
    "-m", $ModelPath,
    "--alias", "$Alias,active",
    "--host", "127.0.0.1",
    "--port", "$Port",
    "-ngl", "99",
    "-c", "$Ctx",
    "-fa", "on",
    "-ctk", "q8_0",
    "-ctv", "q8_0",
    "--jinja",
    "--metrics"
)

if ($Think) {
    $ArgsList += @("--reasoning", "on", "--reasoning-format", "deepseek")
} else {
    $ArgsList += @("--reasoning", "off")
}

if ($ApiKey -ne "") {
    $ArgsList += @("--api-key", $ApiKey)
}

Write-Host "Starting $Alias on http://127.0.0.1:$Port/v1 (ctx=$Ctx, think=$($Think.IsPresent))" -ForegroundColor Cyan
& $Server @ArgsList
