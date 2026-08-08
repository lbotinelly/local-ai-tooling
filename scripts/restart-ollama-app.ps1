param(
    [string]$AppExe = 'E:\AI\Ollama\ollama app.exe',
    [string]$ServerExe = 'E:\AI\Ollama\ollama.exe',
    [string]$ModelsPath = 'E:\AI\Models',
    [ValidateSet('127.0.0.1', '0.0.0.0')]
    [string]$ListenAddress = '127.0.0.1'
)

$ErrorActionPreference = 'Stop'
$expected = @($AppExe, $ServerExe)
$running = @(Get-Process | Where-Object { $_.ProcessName -like 'ollama*' })
foreach ($process in $running) {
    if ($process.Path -notin $expected) {
        throw "Refusing to stop unexpected Ollama process $($process.Id): $($process.Path)"
    }
}
if ($running) {
    Stop-Process -Id $running.Id
    foreach ($process in $running) {
        Wait-Process -Id $process.Id -Timeout 15 -ErrorAction SilentlyContinue
    }
}

$env:OLLAMA_HOST = "${ListenAddress}:11434"
$env:OLLAMA_MODELS = $ModelsPath
$env:OLLAMA_LLM = 'rocm'
$env:OLLAMA_KV_CACHE_TYPE = 'q8_0'
$env:OLLAMA_NUM_PARALLEL = '1'
$env:OLLAMA_FLASH_ATTENTION = '1'
$env:OLLAMA_MAX_LOADED_MODELS = '1'
$env:OLLAMA_KEEP_ALIVE = '5m'
$env:OLLAMA_NO_CLOUD = '1'
Remove-Item Env:OLLAMA_CONTEXT_LENGTH -ErrorAction SilentlyContinue

$app = Start-Process -FilePath $AppExe -WindowStyle Hidden -PassThru
$deadline = (Get-Date).AddSeconds(45)
do {
    Start-Sleep -Milliseconds 500
    try {
        $version = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/version' -TimeoutSec 2
    } catch {
        $version = $null
    }
} while (-not $version -and (Get-Date) -lt $deadline)
if (-not $version) { throw 'Ollama desktop app did not become ready within 45 seconds' }

Start-Sleep -Seconds 2
$serverLog = Join-Path $env:LOCALAPPDATA 'Ollama\server.log'
$startup = Get-Content -LiteralPath $serverLog -Tail 30
$listenPattern = if ($ListenAddress -eq '0.0.0.0') {
    'Listening on (\[::\]|0\.0\.0\.0):11434'
} else {
    'Listening on 127\.0\.0\.1:11434'
}
if ($startup -notmatch $listenPattern) {
    throw "Ollama did not bind to $ListenAddress; inspect $serverLog"
}
if ($startup -notmatch 'OLLAMA_KV_CACHE_TYPE:q8_0' -or $startup -notmatch 'OLLAMA_FLASH_ATTENTION:true') {
    throw "Ollama did not inherit the validated cache settings; inspect $serverLog"
}

[ordered]@{
    status = 'PASS'
    app_pid = $app.Id
    version = $version.version
    listen_address = "${ListenAddress}:11434"
    local_endpoint = 'http://127.0.0.1:11434'
    server_log = $serverLog
} | ConvertTo-Json
