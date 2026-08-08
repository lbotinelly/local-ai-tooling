# Reproducing the validated Qwen3.5 run

This is a lab replay of the fixed Qwen3.5 configuration measured on the original
24 GiB Windows host. It exists to preserve evidence and make the result
reproducible. It is not the recommended setup for a new or different machine.

For an adaptive installation, return to the
[`setup.ps1` quick start](../README.md#quick-start). It detects the current host,
selects models that fit, validates them, and configures supported tools.

## Before you begin

The historical procedure assumes:

- Windows 10/11 and PowerShell.
- Python 3.12.
- Ollama and enough free storage for `qwen3.5:9b-q4_K_M`.
- A 24 GiB-class GPU if you intend to reproduce the measured 128–256 KiB
  allocation results.

Commands below can download a model, create Ollama aliases, and change local
Ollama, Cline, and Codex configuration. Read each step before running it and
adjust fixed installation paths for the target machine.

## Reproduction procedure

### 1. Capture the machine and pre-change state

```powershell
.\scripts\snapshot-state.ps1
```

### 2. Back up every configuration that may change

The exact originals and backup manifest from the reference run are retained at
`evidence/qwen35-24gb/backups/manifest.json`. Back up a live SQLite database with
its connection-aware utility, not with a raw file copy.

### 3. Start a controlled localhost calibration server

```powershell
.\scripts\start-ollama-local.ps1
```

This removes any global context override so each candidate alias controls its
own context length.

### 4. Pull and inspect the exact base model

```powershell
ollama pull qwen3.5:9b-q4_K_M
ollama show qwen3.5:9b-q4_K_M
```

### 5. Create and benchmark the 128–256 KiB candidates

```powershell
.\examples\qwen35-validated\create-profiles.ps1
python .\scripts\benchmark_contexts.py `
    --candidate 131072=qwen35-tools:128k `
    --candidate 163840=qwen35-tools:160k `
    --candidate 196608=qwen35-tools:192k `
    --candidate 229376=qwen35-tools:224k `
    --candidate 262144=qwen35-tools:256k
```

Compare the new results with the retained evidence before continuing.

### 6. Publish the measured aliases

The reference run retained 128 KiB as safe, 192 KiB as daily, and 256 KiB as
max. Create those names explicitly from the same measured Modelfiles:

```powershell
ollama create qwen35-tools:safe -f .\examples\qwen35-validated\profiles\Modelfile.128k
ollama create qwen35-tools:daily -f .\examples\qwen35-validated\profiles\Modelfile.192k
ollama create qwen35-tools:max -f .\examples\qwen35-validated\profiles\Modelfile.256k
```

These `qwen35-tools:*` names belong to the historical example. The adaptive
installer uses the stable `local-code:*` aliases instead.

### 7. Run long-context and native tool-call checks

```powershell
python .\scripts\long_context_canary.py --model qwen35-tools:daily --context 196608
python .\scripts\tool_call_test.py --model qwen35-tools:daily
```

### 8. Persist the measured Ollama runtime policy

The reference policy used localhost-only access, the selected model store, Q8
KV cache, flash attention, one parallel request, one loaded model, and no cloud
features. Do not set a user-level `OLLAMA_CONTEXT_LENGTH`; each alias owns its
context.

The retained environment values and creation artifacts are documented in the
[validated Qwen3.5 example](VALIDATED-QWEN35.md).

### 9. Configure the Ollama desktop app

Ollama 0.32.5 stored network exposure and default context in
`AppData\Local\Ollama\db.sqlite` and used them for its child server. The
conservative desktop default protects unrelated models; each named alias
overrides it.

```powershell
python .\scripts\configure-ollama-app.py apply
.\scripts\restart-ollama-app.ps1
```

### 10. Configure the tested Cline 4.1.6 adapter

The utility creates a live SQLite backup and modifies only the six owned
extension fields:

```powershell
python .\scripts\configure-cline.py apply --model qwen35-tools:daily --context 196608
```

Reload VS Code once. Cline should then use Ollama at
`http://127.0.0.1:11434`, model `qwen35-tools:daily`, and a 196,608-token
context.

### 11. Install the named Codex launcher

The launcher sits beside the existing user-level `codex` command and pins OSS
transport, the Ollama provider, the exact alias, context, and compaction. This
prevents cloud fallback or an automatic default-model pull.

```powershell
Copy-Item .\examples\qwen35-validated\codex-qwen35.ps1 "$env:APPDATA\npm\codex-qwen35.ps1"
codex-qwen35
```

### 12. Run the disposable coding-agent smoke test

Use a temporary directory rather than an existing repository:

```powershell
.\examples\qwen35-validated\run-coding-smoke.ps1 -Destination "$env:TEMP\local-qwen35-coding-smoke"
```

### 13. Verify or roll back the historical setup

```powershell
.\scripts\verify.ps1 -ValidatedQwen35
.\examples\qwen35-validated\rollback.ps1          # preview only
.\examples\qwen35-validated\rollback.ps1 -Apply   # restore, then restart Ollama and VS Code
```

## Retained evidence and convenience script

Raw measurements live under `evidence/qwen35-24gb/results/`. The fixed profiles,
launchers, smoke-test template, and historical installer live under
`examples/qwen35-validated/`.

`examples/qwen35-validated/install.ps1` is retained as a convenience replay for
the reference layout. It contains fixed Windows defaults and does not rerun the
expensive benchmarks, so review its parameters and the measured results before
using it. New machines should use `setup.ps1`.
