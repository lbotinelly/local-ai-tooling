param(
    [Parameter(Mandatory)]
    [string]$ArtifactDirectory,
    [string]$Endpoint = 'http://127.0.0.1:11434',
    [switch]$Apply
)

$ErrorActionPreference = 'Stop'
$artifact = Resolve-Path -LiteralPath $ArtifactDirectory
$resultPath = Join-Path $artifact 'apply-result.json'
$result = Get-Content -LiteralPath $resultPath -Raw | ConvertFrom-Json
$before = Join-Path $artifact 'before'
$actions = [System.Collections.Generic.List[string]]::new()

foreach ($profile in @('safe', 'daily', 'max')) {
    $alias = $result.aliases.$profile
    $oldModelfile = Join-Path $before "${profile}.Modelfile"
    if (Test-Path -LiteralPath $oldModelfile) {
        $actions.Add("restore prior alias $alias from $oldModelfile")
    } else {
        $actions.Add("remove setup-created alias $alias")
    }
}
if ($result.configure_cline) {
    $actions.Add('restore Cline fields from the captured field-level snapshot')
}
if ($result.configure_codex) {
    $actions.Add('restore or remove the generated Codex profile and launcher')
}

if (-not $Apply) {
    [ordered]@{ mode = 'dry-run'; artifact_directory = [string]$artifact; actions = $actions } | ConvertTo-Json -Depth 5
    return
}

$env:OLLAMA_HOST = ([Uri]$Endpoint).Authority
foreach ($profile in @('safe', 'daily', 'max')) {
    $alias = $result.aliases.$profile
    $oldModelfile = Join-Path $before "${profile}.Modelfile"
    if (Test-Path -LiteralPath $oldModelfile) {
        & ollama create $alias -f $oldModelfile
    } else {
        & ollama rm $alias
    }
    if ($LASTEXITCODE -ne 0) { throw "Failed to roll back alias $alias" }
}

if ($result.configure_cline) {
    $clineSnapshot = Join-Path $artifact 'cline-state-before.json'
    if (Test-Path -LiteralPath $clineSnapshot) {
        & python (Join-Path $PSScriptRoot 'configure-cline.py') rollback --snapshot $clineSnapshot
        if ($LASTEXITCODE -ne 0) { throw 'Cline rollback failed' }
    }
}
if ($result.configure_codex) {
    $installedProfile = Join-Path $env:USERPROFILE '.codex\local-code.config.toml'
    $installedLauncher = Join-Path $env:APPDATA 'npm\codex-local-code.ps1'
    $oldProfile = Join-Path $before 'local-code.config.toml'
    $oldLauncher = Join-Path $before 'codex-local-code.ps1'
    if (Test-Path -LiteralPath $oldProfile) { Copy-Item -LiteralPath $oldProfile -Destination $installedProfile -Force }
    elseif (Test-Path -LiteralPath $installedProfile) { Remove-Item -LiteralPath $installedProfile -Force }
    if (Test-Path -LiteralPath $oldLauncher) { Copy-Item -LiteralPath $oldLauncher -Destination $installedLauncher -Force }
    elseif (Test-Path -LiteralPath $installedLauncher) { Remove-Item -LiteralPath $installedLauncher -Force }
}

[ordered]@{ status = 'ROLLED_BACK'; artifact_directory = [string]$artifact; actions = $actions } | ConvertTo-Json -Depth 5
