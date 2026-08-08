param(
    [string]$PlanPath = (Join-Path (Split-Path -Parent $PSScriptRoot) 'results\adaptive-plan.json'),
    [ValidateSet('fast', 'balanced', 'long_context', 'coding_quality')]
    [string]$Lane = 'balanced',
    [string]$Endpoint = 'http://127.0.0.1:11434',
    [switch]$Apply,
    [switch]$Pull,
    [switch]$ConfigureHarnesses,
    [switch]$ConfigureCline,
    [switch]$ConfigureCodex
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$plan = Get-Content -LiteralPath (Resolve-Path -LiteralPath $PlanPath) -Raw | ConvertFrom-Json
$choice = $plan.lanes.$Lane
if (-not $choice) { throw "Plan has no recommendation for lane: $Lane" }

$summary = [ordered]@{
    mode = if ($Apply) { 'apply' } else { 'dry-run' }
    lane = $Lane
    detected_vram_gib = $plan.host.accelerator.vram_total_gib
    base_model = $choice.base_model
    aliases = $choice.aliases
    contexts = $choice.contexts
    requires_benchmark = $choice.requires_benchmark
    pull_requested = [bool]$Pull
    configure_cline = [bool]($ConfigureHarnesses -or $ConfigureCline)
    configure_codex = [bool]($ConfigureHarnesses -or $ConfigureCodex)
}
if (-not $Apply) {
    $summary | ConvertTo-Json -Depth 8
    return
}

$env:OLLAMA_HOST = ([Uri]$Endpoint).Authority
$existing = @((Invoke-RestMethod -Uri "$Endpoint/api/tags" -TimeoutSec 15).models.name)
if ($choice.base_model -notin $existing) {
    if (-not $Pull) {
        throw "Base model $($choice.base_model) is absent. Re-run with -Pull to download only this selected model."
    }
    & ollama pull $choice.base_model
    if ($LASTEXITCODE -ne 0) { throw "Failed to pull $($choice.base_model)" }
}

$safeId = ($choice.catalog_id -replace '[^A-Za-z0-9_.-]', '-')
$artifactDir = Join-Path $root "generated\$Lane-$safeId"
$backupDir = Join-Path $artifactDir 'before'
New-Item -ItemType Directory -Force -Path $artifactDir, $backupDir | Out-Null
$staging = [ordered]@{}
foreach ($profile in @('safe', 'daily', 'max')) {
    $context = [int]$choice.contexts.$profile
    $stagingAlias = "local-code-candidate:${safeId}-$profile"
    $staging[$profile] = $stagingAlias
    $modelfile = Join-Path $artifactDir "Modelfile.$profile"
    @("FROM $($choice.base_model)", "PARAMETER num_ctx $context") | Set-Content -LiteralPath $modelfile -Encoding utf8
    & ollama create $stagingAlias -f $modelfile
    if ($LASTEXITCODE -ne 0) { throw "Failed to create staging alias $stagingAlias" }
}

$benchmarkOutput = Join-Path $artifactDir 'context-benchmarks.json'
$benchmarkArgs = @(
    (Join-Path $PSScriptRoot 'benchmark_contexts.py'), '--endpoint', $Endpoint,
    '--output', $benchmarkOutput
)
foreach ($profile in @('safe', 'daily', 'max')) {
    $benchmarkArgs += @('--candidate', "$([int]$choice.contexts.$profile)=$($staging[$profile])")
}
& python @benchmarkArgs
if ($LASTEXITCODE -ne 0) { throw "Context allocation/residency benchmark failed; generic aliases were not promoted. See $benchmarkOutput" }

$toolOutput = Join-Path $artifactDir 'tool-call-benchmarks.json'
& python (Join-Path $PSScriptRoot 'tool_call_test.py') --endpoint $Endpoint --model $staging['daily'] --output $toolOutput
if ($LASTEXITCODE -ne 0) { throw "Tool-call benchmark failed; generic aliases were not promoted. See $toolOutput" }

$dailyContext = [int]$choice.contexts.daily
$lineCount = [Math]::Max(200, [Math]::Floor($dailyContext * 0.65 / 71))
$canaryOutput = Join-Path $artifactDir 'long-context-canary.json'
$syntheticOutput = Join-Path $artifactDir 'synthetic-canary.txt'
& python (Join-Path $PSScriptRoot 'long_context_canary.py') --endpoint $Endpoint --model $staging['daily'] `
    --context $dailyContext --line-count $lineCount --output $canaryOutput --synthetic-output $syntheticOutput
if ($LASTEXITCODE -ne 0) { throw "Long-context canary failed; generic aliases were not promoted. See $canaryOutput" }

foreach ($profile in @('safe', 'daily', 'max')) {
    $alias = $choice.aliases.$profile
    if ($alias -in $existing) {
        & ollama show --modelfile $alias | Set-Content -LiteralPath (Join-Path $backupDir "${profile}.Modelfile") -Encoding utf8
    }
    $modelfile = Join-Path $artifactDir "Modelfile.$profile"
    & ollama create $alias -f $modelfile
    if ($LASTEXITCODE -ne 0) { throw "Failed to promote $alias" }
}

$compactLimit = [Math]::Floor($dailyContext * 5 / 6)
$codexProfile = @"
model = "$($choice.aliases.daily)"
model_provider = "ollama"
oss_provider = "ollama"
model_context_window = $dailyContext
model_auto_compact_token_limit = $compactLimit
model_auto_compact_token_limit_scope = "total"
"@
$codexProfile | Set-Content -LiteralPath (Join-Path $artifactDir 'local-code.config.toml') -Encoding utf8
$codexLauncher = @"
param([Parameter(ValueFromRemainingArguments = `$true)][string[]]`$CodexArguments)
& codex --oss --local-provider ollama --model '$($choice.aliases.daily)' --config 'model_context_window=$dailyContext' --config 'model_auto_compact_token_limit=$compactLimit' --config 'model_auto_compact_token_limit_scope="total"' @CodexArguments
exit `$LASTEXITCODE
"@
$codexLauncher | Set-Content -LiteralPath (Join-Path $artifactDir 'codex-local-code.ps1') -Encoding utf8

if ($ConfigureHarnesses -or $ConfigureCline) {
    & python (Join-Path $PSScriptRoot 'configure-cline.py') apply --model $choice.aliases.daily --context $dailyContext `
        --snapshot (Join-Path $artifactDir 'cline-state-before.json') --initialize
    if ($LASTEXITCODE -ne 0) { throw 'Cline configuration failed' }
}
if ($ConfigureHarnesses -or $ConfigureCodex) {
    $codexDirectory = Join-Path $env:USERPROFILE '.codex'
    $launcherDirectory = Join-Path $env:APPDATA 'npm'
    New-Item -ItemType Directory -Force -Path $codexDirectory, $launcherDirectory | Out-Null
    $installedProfile = Join-Path $codexDirectory 'local-code.config.toml'
    $installedLauncher = Join-Path $launcherDirectory 'codex-local-code.ps1'
    if (Test-Path -LiteralPath $installedProfile) {
        Copy-Item -LiteralPath $installedProfile -Destination (Join-Path $backupDir 'local-code.config.toml') -Force
    }
    if (Test-Path -LiteralPath $installedLauncher) {
        Copy-Item -LiteralPath $installedLauncher -Destination (Join-Path $backupDir 'codex-local-code.ps1') -Force
    }
    Copy-Item -LiteralPath (Join-Path $artifactDir 'local-code.config.toml') -Destination $installedProfile -Force
    Copy-Item -LiteralPath (Join-Path $artifactDir 'codex-local-code.ps1') -Destination $installedLauncher -Force
}

$summary.status = 'PASS'
$summary.artifact_directory = $artifactDir
$summary.benchmarks = @($benchmarkOutput, $toolOutput, $canaryOutput)
$summary.rollback = Join-Path $PSScriptRoot 'rollback-adaptive-setup.ps1'
$summary | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath (Join-Path $artifactDir 'apply-result.json') -Encoding utf8
$summary | ConvertTo-Json -Depth 8
