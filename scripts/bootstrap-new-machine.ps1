param(
    [ValidateSet('fast', 'balanced', 'long_context', 'coding_quality')]
    [string]$Lane = 'balanced',
    [string]$ModelsPath = (Join-Path $env:USERPROFILE '.ollama\models'),
    [bool]$InstallCline = $true,
    [bool]$InstallCodex = $true,
    [switch]$Apply
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$planPath = Join-Path $root 'results\adaptive-plan.json'
$steps = @(
    'Install Python 3.12 when absent (WinGet)',
    'Install Ollama when absent (WinGet)',
    "Persist localhost-only Ollama runtime and model store: $ModelsPath",
    'Start Ollama and detect accelerator/VRAM from its runtime evidence',
    "Generate the $Lane recommendation plan",
    'Pull only the selected base model',
    'Stage and benchmark safe/daily/max aliases before promotion',
    'Install/configure the pinned Cline VS Code extension when requested',
    'Install/configure the Codex CLI local launcher when requested',
    'Retain model, benchmark, backup, and rollback artifacts'
)
if (-not $Apply) {
    [ordered]@{
        mode = 'dry-run'
        platform = 'Windows 10 22H2 or newer'
        lane = $Lane
        models_path = $ModelsPath
        install_cline = $InstallCline
        install_codex = $InstallCodex
        steps = $steps
        note = 'Run with -Apply to authorize installs, the selected model download, and configuration.'
    } | ConvertTo-Json -Depth 5
    return
}

if ($env:OS -ne 'Windows_NT') { throw 'This bootstrap wrapper currently supports Windows. The detector and recommender are cross-platform.' }

function Refresh-ProcessPath {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = "$machine;$user"
}

function Install-WinGetPackage([string]$Id) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "WinGet is required to install $Id. Install Microsoft App Installer, then rerun."
    }
    & winget install --id $Id --exact --silent --accept-package-agreements --accept-source-agreements --disable-interactivity
    if ($LASTEXITCODE -ne 0) { throw "WinGet failed to install $Id" }
    Refresh-ProcessPath
}

Refresh-ProcessPath
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Install-WinGetPackage 'Python.Python.3.12'
}
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Install-WinGetPackage 'Ollama.Ollama'
}
if ($InstallCline -and -not (Get-Command code -ErrorAction SilentlyContinue)) {
    Install-WinGetPackage 'Microsoft.VisualStudioCode'
}
if ($InstallCodex -and -not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Install-WinGetPackage 'OpenJS.NodeJS.LTS'
}

New-Item -ItemType Directory -Force -Path $ModelsPath | Out-Null
$runtime = [ordered]@{
    OLLAMA_HOST = '127.0.0.1:11434'
    OLLAMA_MODELS = $ModelsPath
    OLLAMA_KV_CACHE_TYPE = 'q8_0'
    OLLAMA_NUM_PARALLEL = '1'
    OLLAMA_FLASH_ATTENTION = '1'
    OLLAMA_MAX_LOADED_MODELS = '1'
    OLLAMA_KEEP_ALIVE = '5m'
    OLLAMA_NO_CLOUD = '1'
}
foreach ($entry in $runtime.GetEnumerator()) {
    [Environment]::SetEnvironmentVariable($entry.Key, $entry.Value, 'User')
    Set-Item -Path "Env:$($entry.Key)" -Value $entry.Value
}
[Environment]::SetEnvironmentVariable('OLLAMA_CONTEXT_LENGTH', $null, 'User')
Remove-Item Env:OLLAMA_CONTEXT_LENGTH -ErrorAction SilentlyContinue

$endpoint = 'http://127.0.0.1:11434'
try {
    Invoke-RestMethod -Uri "$endpoint/api/version" -TimeoutSec 3 | Out-Null
} catch {
    $ollamaExe = (Get-Command ollama -ErrorAction Stop).Source
    Start-Process -FilePath $ollamaExe -ArgumentList 'serve' -WindowStyle Hidden | Out-Null
}
$deadline = [DateTime]::UtcNow.AddSeconds(90)
do {
    try {
        Invoke-RestMethod -Uri "$endpoint/api/version" -TimeoutSec 3 | Out-Null
        $ready = $true
    } catch {
        Start-Sleep -Seconds 2
    }
} until ($ready -or [DateTime]::UtcNow -ge $deadline)
if (-not $ready) { throw 'Ollama did not become ready on localhost within 90 seconds.' }

$ollamaDatabase = Join-Path $env:LOCALAPPDATA 'Ollama\db.sqlite'
if (Test-Path -LiteralPath $ollamaDatabase) {
    & python (Join-Path $PSScriptRoot 'configure-ollama-app.py') apply --expose 0 --context-length 32768
    if ($LASTEXITCODE -ne 0) { throw 'Ollama desktop settings configuration failed' }
}

& python (Join-Path $PSScriptRoot 'recommend_setup.py') --lane $Lane --output $planPath
if ($LASTEXITCODE -ne 0) { throw 'Capability detection could not produce a recommendation.' }

$clineReady = $false
if ($InstallCline) {
    & code --install-extension 'saoudrizwan.claude-dev@4.1.6' --force
    if ($LASTEXITCODE -ne 0) { throw 'Cline extension installation failed' }
    $clineDatabase = Join-Path $env:APPDATA 'Code\User\globalStorage\state.vscdb'
    if (-not (Test-Path -LiteralPath $clineDatabase)) {
        Start-Process -FilePath (Get-Command code).Source -ArgumentList @('--new-window', $root) | Out-Null
        $clineDeadline = [DateTime]::UtcNow.AddSeconds(45)
        do { Start-Sleep -Seconds 2 } until ((Test-Path -LiteralPath $clineDatabase) -or [DateTime]::UtcNow -ge $clineDeadline)
    }
    if (-not (Test-Path -LiteralPath $clineDatabase)) {
        throw 'VS Code did not initialize its state database. Open VS Code once, then rerun the bootstrap.'
    }
    $clineReady = $true
}

$codexReady = $false
if ($InstallCodex) {
    if (-not (Get-Command codex -ErrorAction SilentlyContinue)) {
        & npm install --global '@openai/codex'
        if ($LASTEXITCODE -ne 0) { throw 'Codex CLI installation failed' }
        Refresh-ProcessPath
    }
    $codexReady = $true
}

$applyParameters = @{
    PlanPath = $planPath
    Lane = $Lane
    Endpoint = $endpoint
    Apply = $true
    Pull = $true
}
if ($clineReady) { $applyParameters.ConfigureCline = $true }
if ($codexReady) { $applyParameters.ConfigureCodex = $true }
& (Join-Path $PSScriptRoot 'apply-adaptive-setup.ps1') @applyParameters

$selected = (Get-Content -LiteralPath $planPath -Raw | ConvertFrom-Json).lanes.$Lane
$bootstrapResult = [ordered]@{
    status = 'PASS'
    captured_at = [DateTimeOffset]::Now.ToString('o')
    lane = $Lane
    base_model = $selected.base_model
    daily_alias = $selected.aliases.daily
    daily_context = $selected.contexts.daily
    ollama_endpoint = $endpoint
    cline_installed_and_configured = $clineReady
    codex_installed_and_configured = $codexReady
    plan = $planPath
    next_step = if ($clineReady) { 'Reload VS Code once, then open Cline. It will use local Ollama without an API key.' } else { 'No UI reload is required.' }
}
$bootstrapResult | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $root 'results\bootstrap-result.json') -Encoding utf8
$bootstrapResult | ConvertTo-Json -Depth 6
