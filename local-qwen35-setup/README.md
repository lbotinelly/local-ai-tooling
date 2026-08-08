# Local Qwen 3.5 coding setup

This directory contains the reproducible configuration, validation, benchmark,
and rollback assets for the local `qwen3.5:9b-q4_K_M` Ollama setup.

It also contains a hardware-adaptive recommendation layer. It detects usable
VRAM from Ollama's runtime log (with NVIDIA and Apple fallbacks), selects
separate fast/balanced/long-context/coding-quality lanes from a sourced catalog,
and requires measured GPU residency before an unvalidated choice is promoted.
See `ADAPTIVE-SETUP.md` and the generated `results/adaptive-plan.json`.

The validated aliases, exact contexts, benchmark evidence and final commands
are in `SETUP_REPORT.md`. `PROCEDURE.md` is the step-by-step reproduction path;
`DISCOVERIES.md` preserves failed attempts and version-specific behavior.

Safety properties:

- The supplied launcher binds Ollama to `127.0.0.1:11434` only.
- Context size is defined per named model profile, never server-wide.
- Q8 KV cache is server-wide and is enabled only in the supplied launcher and
  the final documented user configuration.
- Existing model blobs are shared by aliases and are never copied or removed.
- Rollback restores the captured environment and configuration files.

Primary commands:

```powershell
.\scripts\bootstrap-new-machine.ps1             # full fresh-machine dry run
.\scripts\bootstrap-new-machine.ps1 -Apply      # install, pull, test, configure
python .\scripts\recommend_setup.py             # detect + write a dry plan
.\scripts\apply-adaptive-setup.ps1              # inspect the plan only
.\scripts\apply-adaptive-setup.ps1 -Apply       # test then promote; no implicit pull
codex-qwen35
.\scripts\verify.ps1
.\rollback.ps1                 # dry run
.\rollback.ps1 -Apply          # restore captured state
```

Cline is configured for the same daily alias. Reload VS Code once before its
first use; no API key is required for the localhost Ollama provider.

The adaptive apply path creates generic `local-code:safe`, `local-code:daily`,
and `local-code:max` aliases. Add `-ConfigureHarnesses` only after its benchmark
gate passes to point Cline and a generated `codex-local-code` launcher at them.
