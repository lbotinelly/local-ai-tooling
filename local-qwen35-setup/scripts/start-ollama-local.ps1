param(
    [string]$OllamaExe = "E:\AI\Ollama\ollama.exe",
    [string]$ModelsPath = "E:\AI\Models",
    [string]$WorkingDirectory = (Split-Path -Parent $PSScriptRoot)
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path -LiteralPath $OllamaExe)) {
    throw "Ollama executable not found: $OllamaExe"
}

$listener = Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue
if ($listener) {
    throw "Port 11434 already has a listener; refusing to start a second server."
}

$env:OLLAMA_HOST = '127.0.0.1:11434'
$env:OLLAMA_MODELS = $ModelsPath
$env:OLLAMA_LLM = 'rocm'
$env:OLLAMA_KV_CACHE_TYPE = 'q8_0'
$env:OLLAMA_NUM_PARALLEL = '1'
$env:OLLAMA_FLASH_ATTENTION = '1'
$env:OLLAMA_MAX_LOADED_MODELS = '1'
$env:OLLAMA_KEEP_ALIVE = '5m'
$env:OLLAMA_NO_CLOUD = '1'
$env:OLLAMA_DEBUG = 'INFO'
Remove-Item Env:OLLAMA_CONTEXT_LENGTH -ErrorAction SilentlyContinue

$logDirectory = Join-Path $WorkingDirectory 'results\server'
New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
$stdout = Join-Path $logDirectory 'ollama-serve.stdout.log'
$stderr = Join-Path $logDirectory 'ollama-serve.stderr.log'

$process = Start-Process -FilePath $OllamaExe -ArgumentList 'serve' -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput $stdout -RedirectStandardError $stderr

$deadline = (Get-Date).AddMinutes(2)
do {
    Start-Sleep -Milliseconds 500
    if ($process.HasExited) {
        throw "Ollama server exited with code $($process.ExitCode). See $stderr"
    }
    try {
        $version = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/version' -TimeoutSec 2
        [pscustomobject]@{
            pid = $process.Id
            version = $version.version
            endpoint = 'http://127.0.0.1:11434'
            stdout = $stdout
            stderr = $stderr
        } | ConvertTo-Json
        exit 0
    } catch {
        # Continue until the bounded startup deadline.
    }
} while ((Get-Date) -lt $deadline)

Stop-Process -Id $process.Id -ErrorAction SilentlyContinue
throw 'Timed out waiting for the localhost Ollama API.'

