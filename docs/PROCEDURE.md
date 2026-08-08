# Reproducing the validated Qwen3.5 run

The scripts are Windows PowerShell/Python and assume the measured installation
paths shown below. Change parameters if Ollama or its model store moves.

1. Capture the machine and pre-change state:

   ```powershell
   .\scripts\snapshot-state.ps1
   ```

2. Back up every config that may be changed. The exact originals and backups
   from this run are in `evidence/qwen35-24gb/backups/manifest.json`. SQLite databases must be backed
   up with their connection-aware Python utilities, not a live file copy.

3. Start a controlled calibration server with no global context override:

   ```powershell
   .\scripts\start-ollama-local.ps1
   ```

4. Pull and verify the exact base model:

   ```powershell
   ollama pull qwen3.5:9b-q4_K_M
   ollama show qwen3.5:9b-q4_K_M
   ```

5. Create the context candidates, then benchmark 128–256 KiB:

   ```powershell
   .\examples\qwen35-validated\create-profiles.ps1
   python .\scripts\benchmark_contexts.py `
       --candidate 131072=qwen35-tools:128k `
       --candidate 163840=qwen35-tools:160k `
       --candidate 196608=qwen35-tools:192k `
       --candidate 229376=qwen35-tools:224k `
       --candidate 262144=qwen35-tools:256k
   ```

6. Create the retained aliases from the measured Modelfiles:

   - `qwen35-tools:safe` → 131,072 tokens
   - `qwen35-tools:daily` → 196,608 tokens
   - `qwen35-tools:max` → 262,144 tokens

7. Run the bounded long-context and native tool-call tests:

   ```powershell
   python .\scripts\long_context_canary.py
   python .\scripts\tool_call_test.py
   ```

8. Persist the localhost, model-store, Q8 KV, flash-attention, single-parallel,
   single-loaded-model and no-cloud user environment. Do not set a user-level
   `OLLAMA_CONTEXT_LENGTH`; context belongs to each alias.

9. Configure the desktop app. Ollama 0.32.5 stores its network exposure and
   default context in `AppData\Local\Ollama\db.sqlite` and uses those values for
   its child server. The conservative desktop default protects unrelated models;
   each named alias overrides it.

   ```powershell
   python .\scripts\configure-ollama-app.py apply
   .\scripts\restart-ollama-app.ps1
   ```

10. Configure Cline 4.1.6 for both Plan and Act modes. The utility makes a live
    SQLite backup and modifies only six extension fields:

    ```powershell
    python .\scripts\configure-cline.py apply --model qwen35-tools:daily --context 196608
    ```

    Reload the VS Code window once. Cline will use Ollama,
    `qwen35-tools:daily`, `http://127.0.0.1:11434`, and 196,608 context.

11. Install the named Codex launcher next to the existing user-level `codex`
    command. It pins `--oss`, `--local-provider ollama`, and the exact alias to
    prevent cloud fallback or an automatic default-model pull:

    ```powershell
    Copy-Item .\examples\qwen35-validated\codex-qwen35.ps1 "$env:APPDATA\npm\codex-qwen35.ps1"
    codex-qwen35
    ```

12. Run the disposable coding-agent smoke test outside existing repositories:

    ```powershell
    .\examples\qwen35-validated\run-coding-smoke.ps1 -Destination "$env:TEMP\local-qwen35-coding-smoke"
    ```

13. Verify installed state or roll it back:

    ```powershell
    .\scripts\verify.ps1 -ValidatedQwen35
    .\examples\qwen35-validated\rollback.ps1                 # dry run
    .\examples\qwen35-validated\rollback.ps1 -Apply          # apply rollback, then restart Ollama/VS Code
    ```

For an exact historical reinstall, `examples/qwen35-validated/install.ps1`
packages the persistent setup. It
does not rerun the expensive benchmarks; the measured raw results are retained
under `evidence/qwen35-24gb/results/`.
