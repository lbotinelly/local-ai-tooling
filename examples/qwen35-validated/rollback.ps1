param(
    [switch]$Apply
)

$ErrorActionPreference = 'Stop'
$exampleRoot = $PSScriptRoot
$repoRoot = Split-Path -Parent (Split-Path -Parent $exampleRoot)
$evidenceRoot = Join-Path $repoRoot 'evidence\qwen35-24gb'
$statePath = Join-Path $evidenceRoot 'results\initial-state.json'

if (-not (Test-Path -LiteralPath $statePath)) {
    throw "State snapshot is missing: $statePath"
}

$state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json -AsHashtable
$currentUser = [Environment]::GetEnvironmentVariables('User')
$oldUser = $state.ollama_environment.user

Write-Output 'Rollback will restore user-scoped OLLAMA_* variables from initial-state.json.'
Write-Output 'It will also restore any backed-up harness files listed in evidence/qwen35-24gb/backups/manifest.json.'
Write-Output 'It will restore only the six Cline fields changed by this setup.'
Write-Output 'It will restore only the two Ollama desktop database fields changed by this setup.'

if (-not $Apply) {
    Write-Output 'Dry run only. Re-run with -Apply to make changes.'
    exit 0
}

$lanState = Join-Path $repoRoot 'results\lan-network-state-before.json'
if (Test-Path -LiteralPath $lanState) {
    & (Join-Path $repoRoot 'scripts\disable-lan-access.ps1') -SkipRestart
    if ($LASTEXITCODE -ne 0) { throw 'LAN-access rollback failed' }
}

foreach ($entry in @($currentUser.GetEnumerator())) {
    if ([string]$entry.Key -like 'OLLAMA_*' -and -not $oldUser.ContainsKey([string]$entry.Key)) {
        [Environment]::SetEnvironmentVariable([string]$entry.Key, $null, 'User')
    }
}
foreach ($entry in $oldUser.GetEnumerator()) {
    [Environment]::SetEnvironmentVariable([string]$entry.Key, [string]$entry.Value, 'User')
}

$manifestPath = Join-Path $evidenceRoot 'backups\manifest.json'
if (Test-Path -LiteralPath $manifestPath) {
    $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
    foreach ($item in $manifest.files) {
        if (Test-Path -LiteralPath $item.backup) {
            Copy-Item -LiteralPath $item.backup -Destination $item.original -Force
            Write-Output "Restored $($item.original)"
        }
    }
    foreach ($item in $manifest.created_files) {
        if (Test-Path -LiteralPath $item) {
            Remove-Item -LiteralPath $item -Force
            Write-Output "Removed setup-created file $item"
        }
    }
}

$clineSnapshot = Join-Path $evidenceRoot 'results\cline-state-before.json'
if (Test-Path -LiteralPath $clineSnapshot) {
    & python (Join-Path $repoRoot 'scripts\configure-cline.py') rollback --snapshot $clineSnapshot
    if ($LASTEXITCODE -ne 0) { throw 'Cline field rollback failed' }
}

$ollamaAppSnapshot = Join-Path $evidenceRoot 'results\ollama-app-state-before.json'
if (Test-Path -LiteralPath $ollamaAppSnapshot) {
    & python (Join-Path $repoRoot 'scripts\configure-ollama-app.py') rollback --snapshot $ollamaAppSnapshot
    if ($LASTEXITCODE -ne 0) { throw 'Ollama desktop field rollback failed' }
}

Write-Output 'Rollback complete. Exit Ollama fully and restart it to inherit restored values.'
