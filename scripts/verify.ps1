param(
    [ValidateSet('Localhost', 'Lan')]
    [string]$NetworkAccess = 'Localhost',
    [string]$PlanPath,
    [ValidateSet('fast', 'balanced', 'long_context', 'coding_quality')]
    [string]$Lane = 'balanced',
    [string]$Endpoint = 'http://127.0.0.1:11434',
    [string]$ModelsPath = ([Environment]::GetEnvironmentVariable('OLLAMA_MODELS', 'User')),
    [switch]$SkipHarnessChecks,
    [switch]$SkipEnvironmentCheck,
    [switch]$ValidatedQwen35
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$defaultPlan = Join-Path $root 'results\adaptive-plan.json'
if (-not $PlanPath -and -not $ValidatedQwen35 -and (Test-Path -LiteralPath $defaultPlan)) {
    $PlanPath = $defaultPlan
}
if (-not $PlanPath -and -not $ValidatedQwen35) {
    throw 'No adaptive plan found. Run recommend_setup.py first, pass -PlanPath, or use -ValidatedQwen35 for the historical profile.'
}
$baseModel = $null
$safeModel = $null
$dailyModel = $null
$maxModel = $null
$dailyContext = 0
$codexProfileName = $null
$codexLauncherName = $null
$roleModels = @()
$registrationModels = @()
$artifactDirectory = $null
$applyResult = $null
if ($ValidatedQwen35) {
    $baseModel = 'qwen3.5:9b-q4_K_M'
    $safeModel = 'qwen35-tools:safe'
    $dailyModel = 'qwen35-tools:daily'
    $maxModel = 'qwen35-tools:max'
    $dailyContext = 196608
    $codexProfileName = 'qwen35-local.config.toml'
    $codexLauncherName = 'codex-qwen35.ps1'
} else {
    $resolvedPlan = Resolve-Path -LiteralPath $PlanPath
    $plan = Get-Content -LiteralPath $resolvedPlan -Raw | ConvertFrom-Json
    $choice = $plan.lanes.$Lane
    if (-not $choice) { throw "Plan has no recommendation for lane: $Lane" }
    $baseModel = $choice.base_model
    $safeModel = $choice.aliases.safe
    $dailyModel = $choice.roles.agent.alias
    $maxModel = $choice.aliases.max
    $dailyContext = [int]$choice.contexts.daily
    $codexProfileName = 'local-code.config.toml'
    $codexLauncherName = 'codex-local-code.ps1'
    $roleModels = @(
        $choice.roles.PSObject.Properties |
            Where-Object { $_.Name -ne 'agent' -and $null -ne $_.Value } |
            ForEach-Object { $_.Value.alias }
    )
    $registrationModels = @($choice.aliases.daily, $choice.registration.alias, $choice.registration.model_alias)
    $safeId = ($choice.catalog_id -replace '[^A-Za-z0-9_.-]', '-')
    $artifactRoot = Join-Path $root "generated\$Lane-$safeId"
    $candidateResults = @(
        Get-ChildItem -LiteralPath $artifactRoot -Recurse -Filter 'apply-result.json' -File -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTimeUtc -Descending
    )
    foreach ($candidateResult in $candidateResults) {
        $candidate = Get-Content -LiteralPath $candidateResult.FullName -Raw | ConvertFrom-Json
        if ($candidate.lane -eq $Lane -and $candidate.base_model -eq $baseModel) {
            $applyResult = $candidate
            $artifactDirectory = $candidate.artifact_directory
            break
        }
    }
}
$measuredRoot = if ($ValidatedQwen35) {
    Join-Path $root 'evidence\qwen35-24gb\results'
} else {
    Join-Path $root 'results'
}

$version = Invoke-RestMethod -Uri "$Endpoint/api/version" -TimeoutSec 5
$listeners = @(netstat -ano | Select-String -Pattern ':11434\s+.*LISTENING')
$expectedHost = if ($NetworkAccess -eq 'Lan') { '0.0.0.0:11434' } else { '127.0.0.1:11434' }
$listenerPattern = if ($NetworkAccess -eq 'Lan') {
    '^\s*TCP\s+0\.0\.0\.0:11434\s'
} else {
    '^\s*TCP\s+127\.0\.0\.1:11434\s'
}
if (-not ($listeners.Line -match $listenerPattern)) {
    throw "Ollama is not bound to ${expectedHost}: $($listeners.Line -join '; ')"
}
$tags = Invoke-RestMethod -Uri "$Endpoint/api/tags" -TimeoutSec 15
$required = @($baseModel, $safeModel, $dailyModel, $maxModel) + $registrationModels + $roleModels | Select-Object -Unique
$names = @($tags.models.name)
$missing = @($required | Where-Object { $_ -notin $names })
if ($missing) { throw "Missing aliases: $($missing -join ', ')" }

$generationBody = @{
    model = $dailyModel
    prompt = 'Reply with exactly VERIFY_READY'
    stream = $false
    think = $false
    keep_alive = '5m'
    options = @{ temperature = 0; num_predict = 8 }
} | ConvertTo-Json -Depth 5
$generation = Invoke-RestMethod -Method Post -Uri "$Endpoint/api/generate" `
    -ContentType 'application/json' -Body $generationBody -TimeoutSec 180
if ($generation.response.Trim() -ne 'VERIFY_READY') { throw 'Simple daily generation failed' }

$loaded = @((Invoke-RestMethod -Uri "$Endpoint/api/ps" -TimeoutSec 5).models) |
    Where-Object { $_.name -eq $dailyModel } | Select-Object -First 1
if (-not $loaded) { throw 'Daily alias is not loaded after generation' }
if ($loaded.context_length -ne $dailyContext) { throw "Daily context is $($loaded.context_length), expected $dailyContext" }
if ($loaded.size -ne $loaded.size_vram) { throw 'Daily profile is not fully GPU-resident' }

$toolBody = @{
    model = $dailyModel
    stream = $false
    think = $false
    keep_alive = '5m'
    messages = @(@{ role = 'user'; content = 'You must call read_file with path C:/verify.txt. Do not call any other tool and do not answer in prose.' })
    tools = @(
        @{ type = 'function'; function = @{ name = 'read_file'; description = 'Read one file'; parameters = @{ type = 'object'; required = @('path'); properties = @{ path = @{ type = 'string' } } } } },
        @{ type = 'function'; function = @{ name = 'list_directory'; description = 'List a directory'; parameters = @{ type = 'object'; required = @('path'); properties = @{ path = @{ type = 'string' } } } } }
    )
    options = @{ temperature = 0 }
} | ConvertTo-Json -Depth 12
$toolResponse = Invoke-RestMethod -Method Post -Uri "$Endpoint/api/chat" `
    -ContentType 'application/json' -Body $toolBody -TimeoutSec 180
$call = @($toolResponse.message.tool_calls) | Select-Object -First 1
if (-not $call -or $call.function.name -ne 'read_file' -or $call.function.arguments.path -ne 'C:/verify.txt') {
    throw 'Native tool-call verification failed'
}

$codexProfile = Join-Path $env:USERPROFILE ".codex\$codexProfileName"
$codexLauncher = Join-Path $env:APPDATA "npm\$codexLauncherName"
$cline = $null
$integrations = $null
if (-not $SkipHarnessChecks) {
    if ($ValidatedQwen35 -or $applyResult.configure_codex) {
        if (-not (Test-Path -LiteralPath $codexProfile)) { throw "Missing Codex profile: $codexProfile" }
        if (-not (Test-Path -LiteralPath $codexLauncher)) { throw "Missing Codex launcher: $codexLauncher" }
    }
    if ($ValidatedQwen35 -or $applyResult.configure_cline) {
        $cline = & python (Join-Path $PSScriptRoot 'configure-cline.py') inspect --model $dailyModel --context $dailyContext | ConvertFrom-Json
        if (-not $cline.matches) { throw 'Cline does not match the validated local profile' }
    }
    $integrationArtifact = if ($artifactDirectory) { Join-Path $artifactDirectory 'integrations' } else { $null }
    if ($integrationArtifact -and (Test-Path -LiteralPath (Join-Path $integrationArtifact 'integration-result.json'))) {
        $integrations = & python (Join-Path $PSScriptRoot 'integration_manager.py') inspect `
            --artifact-directory $integrationArtifact | ConvertFrom-Json
        if ($integrations.status -eq 'CHANGED') { throw 'One or more managed harness configuration files changed after setup' }
    }
}
$expectedExpose = if ($NetworkAccess -eq 'Lan') { 1 } else { 0 }
$ollamaApp = & python (Join-Path $PSScriptRoot 'configure-ollama-app.py') inspect --expose $expectedExpose | ConvertFrom-Json
if (-not $ollamaApp.matches) { throw 'Ollama desktop network/context defaults do not match' }

$userEnvironment = [ordered]@{}
foreach ($name in @(
    'OLLAMA_HOST', 'OLLAMA_MODELS', 'OLLAMA_KV_CACHE_TYPE', 'OLLAMA_NUM_PARALLEL',
    'OLLAMA_FLASH_ATTENTION', 'OLLAMA_MAX_LOADED_MODELS', 'OLLAMA_KEEP_ALIVE',
    'OLLAMA_NO_CLOUD', 'OLLAMA_CONTEXT_LENGTH'
)) {
    $userEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'User')
}
$expectedEnvironment = [ordered]@{
    OLLAMA_HOST = $expectedHost; OLLAMA_MODELS = $ModelsPath;
    OLLAMA_KV_CACHE_TYPE = 'q8_0'; OLLAMA_NUM_PARALLEL = '1';
    OLLAMA_FLASH_ATTENTION = '1'; OLLAMA_MAX_LOADED_MODELS = '1';
    OLLAMA_KEEP_ALIVE = '5m'; OLLAMA_NO_CLOUD = '1'
}
if (-not $SkipEnvironmentCheck) {
    foreach ($entry in $expectedEnvironment.GetEnumerator()) {
        if ($userEnvironment[$entry.Key] -ne $entry.Value) {
            throw "User environment mismatch for $($entry.Key)"
        }
    }
    if (-not [string]::IsNullOrEmpty($userEnvironment.OLLAMA_CONTEXT_LENGTH)) {
        throw 'A large user-level OLLAMA_CONTEXT_LENGTH is still set'
    }
}

[ordered]@{
    status = 'PASS'
    ollama_version = $version.version
    endpoint = $Endpoint
    network_access = $NetworkAccess
    listener = $expectedHost
    aliases = $required
    simple_generation = $generation.response.Trim()
    daily_context = $loaded.context_length
    daily_size_bytes = $loaded.size
    daily_size_vram_bytes = $loaded.size_vram
    native_tool_call = @{ name = $call.function.name; arguments = $call.function.arguments }
    codex_profile = $codexProfile
    codex_launcher = $codexLauncher
    cline = $cline.settings
    integrations = $integrations
    ollama_app = $ollamaApp
    user_environment = $userEnvironment
    environment_check_skipped = [bool]$SkipEnvironmentCheck
    measured_results = @(
        (Join-Path $measuredRoot 'context-benchmarks.json'),
        (Join-Path $measuredRoot 'long-context-canary.json'),
        (Join-Path $measuredRoot 'tool-call-benchmarks.json')
    )
} | ConvertTo-Json -Depth 8
