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
$partial = $false

foreach ($profile in @('safe', 'daily', 'max')) {
    $alias = $result.aliases.$profile
    $oldModelfile = Join-Path $before "${profile}.Modelfile"
    if (Test-Path -LiteralPath $oldModelfile) {
        $actions.Add("restore prior alias $alias from $oldModelfile")
    } else {
        $actions.Add("remove setup-created alias $alias")
    }
}
if ($result.registration_aliases) {
    foreach ($property in $result.registration_aliases.PSObject.Properties) {
        $oldModelfile = Join-Path $before "registration-$($property.Name).Modelfile"
        if (Test-Path -LiteralPath $oldModelfile) {
            $actions.Add("restore prior registration alias $($property.Value) from $oldModelfile")
        } else {
            $actions.Add("remove setup-created registration alias $($property.Value)")
        }
    }
}
if ($result.role_aliases) {
    foreach ($property in $result.role_aliases.PSObject.Properties) {
        $oldModelfile = Join-Path $before "$($property.Name).Modelfile"
        if (Test-Path -LiteralPath $oldModelfile) {
            $actions.Add("restore prior role alias $($property.Value) from $oldModelfile")
        } else {
            $actions.Add("remove setup-created role alias $($property.Value)")
        }
    }
}
if ($result.disabled_role_aliases) {
    foreach ($property in $result.disabled_role_aliases.PSObject.Properties) {
        $oldModelfile = Join-Path $before "disabled-$($property.Name).Modelfile"
        $actions.Add("restore previously retired role alias $($property.Value) from $oldModelfile")
    }
}
if ($result.configure_cline) {
    $actions.Add('restore Cline fields from the captured field-level snapshot')
}
if ($result.configure_codex) {
    $actions.Add('restore or remove the generated Codex profile and launcher')
}
if ($result.configure_integrations) {
    $actions.Add('restore automatic harness integrations from their transactional snapshots')
}

if (-not $Apply) {
    [ordered]@{ mode = 'dry-run'; artifact_directory = [string]$artifact; actions = $actions } | ConvertTo-Json -Depth 5
    return
}

$env:OLLAMA_HOST = ([Uri]$Endpoint).Authority
$installedAliases = @((Invoke-RestMethod -Uri "$Endpoint/api/tags" -TimeoutSec 15).models.name)
foreach ($profile in @('safe', 'daily', 'max')) {
    $alias = $result.aliases.$profile
    $oldModelfile = Join-Path $before "${profile}.Modelfile"
    if (Test-Path -LiteralPath $oldModelfile) {
        & ollama create $alias -f $oldModelfile
    } elseif ($alias -in $installedAliases) {
        & ollama rm $alias
    } else {
        continue
    }
    if ($LASTEXITCODE -ne 0) { throw "Failed to roll back alias $alias" }
}
if ($result.registration_aliases) {
    foreach ($property in $result.registration_aliases.PSObject.Properties) {
        $oldModelfile = Join-Path $before "registration-$($property.Name).Modelfile"
        if (Test-Path -LiteralPath $oldModelfile) {
            & ollama create $property.Value -f $oldModelfile
        } elseif ($property.Value -in $installedAliases) {
            & ollama rm $property.Value
        } else {
            continue
        }
        if ($LASTEXITCODE -ne 0) { throw "Failed to roll back registration alias $($property.Value)" }
    }
}
if ($result.role_aliases) {
    foreach ($property in $result.role_aliases.PSObject.Properties) {
        $oldModelfile = Join-Path $before "$($property.Name).Modelfile"
        if (Test-Path -LiteralPath $oldModelfile) {
            & ollama create $property.Value -f $oldModelfile
        } elseif ($property.Value -in $installedAliases) {
            & ollama rm $property.Value
        } else {
            continue
        }
        if ($LASTEXITCODE -ne 0) { throw "Failed to roll back role alias $($property.Value)" }
    }
}
if ($result.disabled_role_aliases) {
    foreach ($property in $result.disabled_role_aliases.PSObject.Properties) {
        $oldModelfile = Join-Path $before "disabled-$($property.Name).Modelfile"
        & ollama create $property.Value -f $oldModelfile
        if ($LASTEXITCODE -ne 0) { throw "Failed to restore retired role alias $($property.Value)" }
    }
}

if ($result.configure_integrations) {
    $integrationArtifact = Join-Path $artifact 'integrations'
    if (Test-Path -LiteralPath (Join-Path $integrationArtifact 'integrations-before.json')) {
        $integrationRollback = & python (Join-Path $PSScriptRoot 'integration_manager.py') rollback `
            --artifact-directory $integrationArtifact | Out-String | ConvertFrom-Json
        if ($LASTEXITCODE -ne 0) { throw 'Harness integration rollback failed' }
        if ($integrationRollback.status -ne 'ROLLED_BACK') { $partial = $true }
    }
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

[ordered]@{
    status = if ($partial) { 'PARTIAL' } else { 'ROLLED_BACK' }
    artifact_directory = [string]$artifact
    actions = $actions
    integration_rollback = $integrationRollback
} | ConvertTo-Json -Depth 8
