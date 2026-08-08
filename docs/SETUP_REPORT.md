# Local Qwen 3.5 setup report

Status: **PASS**, with one documented Cline UI reload/manual smoke step.

## Machine summary

| Item | Detected value |
|---|---|
| OS | Windows 11 Pro 10.0.26200, x64 |
| CPU | Intel Core i7-12700KF, 12 cores / 20 logical processors |
| RAM | 68,523,835,392 bytes (64 GiB) |
| GPU | AMD Radeon RX 7900 XTX |
| VRAM | 24.0 GiB observed by Ollama; 23.8 GiB initially available |
| Driver | 32.0.31021.5001, dated 2026-06-27 |
| Ollama backend | ROCm `gfx1100`, library `rocm_v7_1` |
| GPU diagnostics | `clinfo` and `vulkaninfo`; no AMD/ROCm SMI or `rocminfo` |
| Model-store disk | `E:` currently has 242,220,412,928 bytes free |

The stated 12 GiB starting assumption was incorrect; backend logs—not the
Windows `AdapterRAM` field—established the card's actual 24 GiB.

## Ollama and installed model

- Base: `qwen3.5:9b-q4_K_M`, Qwen 3.5 9.7B, Q4_K_M, native 262,144 context.
- Model manifest digest: `6488c96fa5faab64bb65cbd30d4289e20e6130ef535a93ef9a49f42eda893ea7`.
- Weight digest: `sha256-dec52a44569a2a25341c4e4d3fee25846eed4f6f0b936278e3a3c900bb99d37c`.
- Reported model size: 6,594,474,711 bytes; capabilities are completion,
  vision, tools and thinking.
- Ollama: 0.32.5 native Windows desktop app at `E:\AI\Ollama`, with its child
  server listening only on `http://127.0.0.1:11434`.
- Runtime: Q8 K/V cache, flash attention, one parallel request, one loaded model,
  five-minute keep-alive, cloud disabled, model store `E:\AI\Models`.
- Sampling: temperature 0.6, top-p 0.95, top-k 20, min-p 0,
  presence penalty 0, repeat penalty 1.0; maximum output 16,384 tokens.

## Configuration changes

| Setting | Old | New | Scope and reason | Rollback |
|---|---|---|---|---|
| Ollama bind | `0.0.0.0:11434` | `127.0.0.1:11434` | User/app; remove LAN exposure | Restore user env/app snapshot |
| `OLLAMA_KV_CACHE_TYPE` | Unset | `q8_0` | User/server; quality-first reduced KV memory | Restore initial env |
| `OLLAMA_NUM_PARALLEL` | Unset | `1` | User/server; avoid multiplying KV use | Restore initial env |
| `OLLAMA_FLASH_ATTENTION` | Unset | `1` | User/server; verified on ROCm | Restore initial env |
| `OLLAMA_MAX_LOADED_MODELS` | Unset | `1` | User/server; prevent VRAM contention | Restore initial env |
| `OLLAMA_KEEP_ALIVE` | Unset | `5m` | User/server; keep measured model available | Restore initial env |
| `OLLAMA_NO_CLOUD` | App config only | `1` plus app config | User/app; local-only inference | Restore initial env/files |
| Ollama model path | Process/app value `E:\AI\Models` | Persisted same value | User; preserve the existing store | Restore initial env |
| Global context | Desktop app 262,144; user env unset | Desktop default 32,768; user env unset | App/aliases; prevent huge context for unrelated models | Restore two DB fields |
| Ollama network toggle | `expose=1` | `expose=0` | App SQLite; enforce localhost | Restore two DB fields |
| Cline local provider fields | Absent | Ollama/daily/localhost/196,608 | Six merged VS Code state fields | Field-level snapshot restore |
| Codex cloud default | `gpt-5.6-sol` | Unchanged | New `codex-qwen35` command only | Remove created launcher/profile |

Timestamped JSON/TOML/editor backups are listed in
`evidence/qwen35-24gb/backups/manifest.json`.
The database backups are
`state.vscdb.local-qwen35.20260807-173306.bak` and
`db.sqlite.local-qwen35.20260807-173842.bak`; rollback deliberately restores
only changed fields so newer chats/history are not lost.

Retained profiles:

| Alias | Exact context | Role |
|---|---:|---|
| `qwen35-tools:safe` | 131,072 | Lowest-memory fallback |
| `qwen35-tools:daily` | 196,608 | Recommended coding/tool profile |
| `qwen35-tools:max` | 262,144 | Validated maximum, least margin |

Safe was retained at the requested 128 KiB because it passed repeated loads.
Daily is 192 KiB because it passed every test and preserves substantially more
margin than max. Max records the highest successful Q8 allocation; it is for
bounded experiments rather than the default coding workflow.

The desktop default for unrelated models is a conservative 32,768 tokens. Each
alias's Modelfile overrides it exactly. Q8 KV is server-wide: it substantially
reduces KV memory use for every loaded model, with a small cache-precision
tradeoff; model weights remain Q4_K_M and unchanged.

## Context measurements

| Requested | Load | Reported | Processor | Loaded / VRAM bytes | Free VRAM | Load | Prompt tok/s | Gen tok/s | Warnings | Result |
|---:|---|---:|---|---:|---|---:|---:|---:|---|---|
| 131,072 | Yes | 131,072 | 100% GPU | 9,001,018,326 / 9,001,018,326 | N/A | 6.094 s | 350.170 | 106.248 | None | Pass: exact; 3 generations |
| 163,840 | Yes | 163,840 | 100% GPU | 9,839,879,126 / 9,839,879,126 | N/A | 6.453 s | 337.585 | 106.076 | None | Pass: exact; 3 generations |
| 196,608 | Yes | 196,608 | 100% GPU | 10,678,739,926 / 10,678,739,926 | N/A | 6.516 s | 320.009 | 106.158 | None | Pass: exact; 3 generations |
| 229,376 | Yes | 229,376 | 100% GPU | 11,517,600,726 / 11,517,600,726 | N/A | 6.453 s | 339.145 | 106.191 | None | Pass: exact; 3 generations |
| 262,144 | Yes | 262,144 | 100% GPU | 12,356,461,526 / 12,356,461,526 | N/A | 6.688 s | 340.005 | 104.520 | None | Pass: exact; 3 generations |

All candidates completed three generations with no allocation, fallback or
truncation warning. Daily was chosen for operational margin, not because the
larger allocations failed. Reliable live free-VRAM telemetry is unavailable on
this host, so the report does not fabricate it; full residency comes from
Ollama's equal loaded/VRAM byte counts and ROCm logs.

The final long-context canary used 128,225 prompt tokens (65.22% of daily),
retrieved three seeded needles at the beginning/middle/end exactly, detected no
truncation, remained fully GPU-resident, and completed in 107.047 seconds. Raw
prompt evaluation was 1,233.855 tok/s.

## Tool and coding validation

Native `/api/chat` tool calling passed 5/5 runs in every category: single tool,
typed structured arguments, mandatory multi-step tool use, no-tool response and
recovery from a simulated tool error. All 30 calls had valid JSON arguments.

The Codex end-to-end smoke test used a disposable temp Git repo. The local model
ran a failing two-test suite, diagnosed a deliberate zero-division bug, changed
only `calculator.py`, reran tests, and finished 2/2 passing. `ollama ps` reported
196,608 context and the full 10,678,739,926 bytes in VRAM during the run.

## Harnesses

- Codex CLI 0.146.0 uses its native Ollama provider at localhost. Cloud defaults
  remain unchanged. Use `codex-qwen35`; its installed launcher pins OSS
  transport, Ollama, the daily alias, 196,608 context, 163,840-token compaction
  threshold and 16,384 model output. Created files are
  `~/.codex/qwen35-local.config.toml` and `%APPDATA%\npm\codex-qwen35.ps1`.
- Cline 4.1.6 (`saoudrizwan.claude-dev`) Plan and Act modes use native provider
  `ollama`, model
  `qwen35-tools:daily`, endpoint `http://127.0.0.1:11434`, and context 196,608.
  Tool use and thinking remain native model capabilities; parallel Ollama
  requests are limited server-side to one and output is capped by the alias.
  Modified configuration is the `saoudrizwan.claude-dev` row in
  `%APPDATA%\Code\User\globalStorage\state.vscdb`; its exact backup is listed
  above.
  Reload VS Code once so the running extension host reads its persisted state.
  Cline has no installed CLI, so run `coding-smoke-template/PROMPT.txt` manually
  for its UI-only final smoke.

## Known limitations

- There is no reliable AMD SMI utility installed, so exact post-load free VRAM
  is not reported. Ollama does provide conclusive full-residency byte counts.
- Cline exposes no installed automation CLI. Its settings and native transport
  are verified, but the last UI smoke requires one VS Code reload and prompt.
- Codex logs a harmless fallback-metadata warning for this custom alias because
  Ollama's model catalog is not Codex's cloud catalog. The coding smoke passed,
  but it reported 108,167 tokens for a tiny task, so focused prompts are prudent.
- Ollama desktop 0.32.5 always supplies a default context to its child server.
  It is set conservatively to 32 KiB; explicit aliases still report their exact
  larger contexts.
- A failed Codex probe pulled `gpt-oss:20b`; the setup-created tag was removed
  after timestamp/digest verification. It is recoverable with `ollama pull`.

## Verification and rollback

```powershell
.\scripts\verify.ps1 -ValidatedQwen35  # API, generation, 192 KiB, GPU and native tool call
.\examples\qwen35-validated\rollback.ps1                 # preview
.\examples\qwen35-validated\rollback.ps1 -Apply          # restore, then restart Ollama and VS Code
```

All raw evidence is under `evidence/qwen35-24gb/results/`; exact backups are
listed in `evidence/qwen35-24gb/backups/manifest.json`. Database rollback is field-level to avoid overwriting
unrelated live Cline/Ollama history. The complete procedure and failed-path
discoveries are preserved in `PROCEDURE.md` and `DISCOVERIES.md`.
