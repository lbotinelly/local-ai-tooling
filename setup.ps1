[CmdletBinding()]
param(
    [ValidateSet('fast', 'balanced', 'long_context', 'coding_quality')]
    [string]$Lane = 'balanced',
    [string]$ModelsPath,
    [bool]$InstallCline = $true,
    [bool]$InstallCodex = $true
)

$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($ModelsPath)) {
    $ModelsPath = $env:OLLAMA_MODELS
    if ([string]::IsNullOrWhiteSpace($ModelsPath)) {
        $ModelsPath = [Environment]::GetEnvironmentVariable('OLLAMA_MODELS', 'User')
    }
    if ([string]::IsNullOrWhiteSpace($ModelsPath)) {
        $ModelsPath = Join-Path $env:USERPROFILE '.ollama\models'
    }
}
$bootstrap = Join-Path $PSScriptRoot 'scripts\bootstrap-new-machine.ps1'
$parameters = @{
    Lane = $Lane
    ModelsPath = $ModelsPath
    InstallCline = $InstallCline
    InstallCodex = $InstallCodex
}

$previewJson = & $bootstrap @parameters | Out-String
$preview = $previewJson | ConvertFrom-Json

Write-Host ''
Write-Host 'Local AI Tooling setup'
Write-Host '----------------------'
Write-Host "Goal:        $($preview.lane)"
Write-Host "Model store: $($preview.models_path)"
Write-Host "Cline:       $(if ($preview.install_cline) { 'install if absent; configure when supported' } else { 'leave unchanged' })"
Write-Host "Codex:       $(if ($preview.install_codex) { 'install and configure' } else { 'leave unchanged' })"
Write-Host "Harnesses:   $($preview.harnesses -join ', ')"
Write-Host 'Model roles: agent, plus autocomplete/embeddings when VRAM allows'
Write-Host ''
Write-Host 'Planned actions:'
for ($index = 0; $index -lt $preview.steps.Count; $index++) {
    Write-Host "  $($index + 1). $($preview.steps[$index])"
}
Write-Host ''
Write-Host 'Recommended models will be downloaded and validation will use substantial GPU memory.'
$confirmation = [string](Read-Host 'Continue? [y/N]')
if ($confirmation.Trim() -notmatch '^(y|yes)$') {
    Write-Host 'Setup cancelled. No changes were made.'
    return
}

Write-Host ''
Write-Host 'Starting setup...'
$parameters.Apply = $true
$parameters.FriendlyOutput = $true
& $bootstrap @parameters
