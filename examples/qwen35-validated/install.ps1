param(
    [string]$OllamaExe = 'E:\AI\Ollama\ollama.exe',
    [string]$ModelsPath = 'E:\AI\Models',
    [switch]$SkipModelPull,
    [switch]$SkipCline
)

$ErrorActionPreference = 'Stop'
$exampleRoot = $PSScriptRoot
$repoRoot = Split-Path -Parent (Split-Path -Parent $exampleRoot)

if (-not (Test-Path -LiteralPath $OllamaExe)) {
    throw "Ollama executable not found: $OllamaExe"
}

$userVariables = [ordered]@{
    OLLAMA_HOST = '127.0.0.1:11434'
    OLLAMA_MODELS = $ModelsPath
    OLLAMA_KV_CACHE_TYPE = 'q8_0'
    OLLAMA_NUM_PARALLEL = '1'
    OLLAMA_FLASH_ATTENTION = '1'
    OLLAMA_MAX_LOADED_MODELS = '1'
    OLLAMA_KEEP_ALIVE = '5m'
    OLLAMA_NO_CLOUD = '1'
}
foreach ($entry in $userVariables.GetEnumerator()) {
    [Environment]::SetEnvironmentVariable($entry.Key, $entry.Value, 'User')
    Set-Item -Path "Env:$($entry.Key)" -Value $entry.Value
}
Remove-Item Env:OLLAMA_CONTEXT_LENGTH -ErrorAction SilentlyContinue
[Environment]::SetEnvironmentVariable('OLLAMA_CONTEXT_LENGTH', $null, 'User')

& python (Join-Path $repoRoot 'scripts\configure-ollama-app.py') apply
if ($LASTEXITCODE -ne 0) { throw 'Ollama desktop configuration failed' }

$env:OLLAMA_HOST = '127.0.0.1:11434'
if (-not $SkipModelPull) {
    & $OllamaExe pull 'qwen3.5:9b-q4_K_M'
    if ($LASTEXITCODE -ne 0) { throw 'Model pull failed' }
}
& (Join-Path $exampleRoot 'create-profiles.ps1')

$codexDirectory = Join-Path $env:USERPROFILE '.codex'
New-Item -ItemType Directory -Path $codexDirectory -Force | Out-Null
$codexProfile = Join-Path $codexDirectory 'qwen35-local.config.toml'
if (Test-Path -LiteralPath $codexProfile) {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    Copy-Item -LiteralPath $codexProfile -Destination "$codexProfile.local-qwen35.$stamp.bak"
}
Copy-Item -LiteralPath (Join-Path $exampleRoot 'harness\qwen35-local.config.toml') -Destination $codexProfile -Force

$commandDirectory = Join-Path $env:APPDATA 'npm'
New-Item -ItemType Directory -Path $commandDirectory -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $exampleRoot 'codex-qwen35.ps1') `
    -Destination (Join-Path $commandDirectory 'codex-qwen35.ps1') -Force

if (-not $SkipCline) {
    & python (Join-Path $repoRoot 'scripts\configure-cline.py') apply --model qwen35-tools:daily --context 196608
    if ($LASTEXITCODE -ne 0) { throw 'Cline configuration failed' }
}

& (Join-Path $repoRoot 'scripts\restart-ollama-app.ps1')
if ($LASTEXITCODE -ne 0) { throw 'Ollama desktop restart verification failed' }

Write-Output 'Installed. Reload the VS Code window before using Cline.'
Write-Output 'Codex: codex --profile qwen35-local'
Write-Output 'Cline: Ollama / qwen35-tools:daily / http://127.0.0.1:11434 / 196608 context'
