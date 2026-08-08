# Validated Qwen3.5 example

The first complete validation of this toolkit used `qwen3.5:9b-q4_K_M` on an
AMD Radeon RX 7900 XTX with 24 GiB VRAM. It proved three fully GPU-resident Q8
KV profiles:

| Alias | Context | Role |
|---|---:|---|
| `qwen35-tools:safe` | 131,072 | Lower-memory fallback |
| `qwen35-tools:daily` | 196,608 | Daily coding and tools |
| `qwen35-tools:max` | 262,144 | Validated ceiling |

These are reference artifacts, not the model selected for every machine. The
adaptive workflow uses the catalog and detected VRAM to choose among multiple
model families, then exposes the winner through generic `local-code:*` aliases.

The preserved example is organized as follows:

- `examples/qwen35-validated/` — Modelfiles, Codex harness, smoke template, and
  the exact fixed-profile installer/rollback utilities.
- `evidence/qwen35-24gb/results/` — benchmark, tool-call, context-canary, and
  runtime evidence.
- `evidence/qwen35-24gb/backups/manifest.json` — captured rollback manifest.
- `docs/SETUP_REPORT.md` — measured results and final configuration.
- `docs/DISCOVERIES.md` — failed paths and version-specific findings.

Historical verification and rollback commands, from the repository root:

```powershell
.\scripts\verify.ps1 -ValidatedQwen35
.\examples\qwen35-validated\rollback.ps1
.\examples\qwen35-validated\rollback.ps1 -Apply
```

For a new installation, use `setup.ps1`; do not begin with this fixed example.
