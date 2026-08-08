# Discoveries and failed paths

This is the engineering notebook from the original 24 GiB AMD/Qwen3.5
validation. It preserves the evidence behind the current safeguards and records
approaches that looked reasonable but failed in practice. It is not an
installation guide; start with [`setup.ps1`](../README.md#quick-start) for a new
machine.

## Reference host and runtime

- The reference GPU is an RX 7900 XTX with 24 GiB VRAM, not 12 GiB. Ollama's
  ROCm probe reported `gfx1100`, 24.0 GiB total, and 23.8 GiB initially
  available.
- Ollama 0.32.5 was installed under `E:\AI\Ollama`; its 152.6 GiB model store
  was `E:\AI\Models`. Candidate aliases shared blobs and added only tiny
  manifests.
- `ollama ps` was the dependable residency check on this host. AMD SMI and ROCm
  SMI were absent, while `clinfo` and `vulkaninfo` were present.

These paths and versions describe the measured run; the adaptive installer does
not require another machine to match them.

## Adaptive recommendation investigation

- Ollama's context guidance at the time scaled its automatic default from 4K
  below 24 GiB, to 32K at 24–48 GiB, to 256K at 48 GiB and above. It separately
  recommended at least 64K for coding agents. Those are generic defaults, not
  proof that a particular model and KV cache fit.
- The cataloged Qwen3.5 tags provided a useful cross-tier baseline: 2B, 4B, 9B,
  27B, 35B-A3B, and 122B-A10B with tools and 256K native context. Qwen3-Coder
  30B-A3B was a stronger coding-specific candidate around 24 GiB, but its 19 GiB
  Q4 weights made it a tight fit after KV-cache and runtime memory.
- Weight-file size is not loaded VRAM. Catalog floors only nominate a model;
  exact Ollama `size == size_vram`, reported context, repeated generation,
  native tool calls, and a bounded retrieval canary remain the promotion gate.
- The reliable cross-vendor detector order was Ollama's runtime log, vendor
  telemetry, then an explicit override. Windows `Win32_VideoController` adapter
  RAM was not trustworthy for modern high-VRAM GPUs.
- Candidate aliases are staged under `local-code-candidate:*`. Stable
  `local-code:safe|daily|max` aliases are written only after every test passes,
  so a failed experiment does not redirect coding tools.
- One large agent model is not the best fit for every editor operation.
  Fill-in-the-middle autocomplete and vector embeddings have different
  interfaces and latency needs, so the adaptive plan assigns dedicated models
  only when the agent leaves enough conservative VRAM headroom.
- `OLLAMA_MAX_LOADED_MODELS=1` keeps the role split safe on constrained hosts:
  agent, autocomplete, and embedding models swap through one residency slot
  rather than being assumed to fit simultaneously.

## Context calibration

- Every tested allocation from 128 to 256 KiB loaded 100% in VRAM with Q8 KV.
  The retained daily choice was 192 KiB: it left more operating margin than max
  while materially exceeding the requested 128 KiB floor.
- Two early canaries were larger than the configured context. Ollama 0.32.5 did
  not reject them; context shifting retained roughly 98,306 tokens, dropped the
  edges, and invalidated retrieval. The final canary was bounded to 128,225
  tokens (65.22% of daily) and checked server logs for truncation. Exact attempts
  are retained in `evidence/qwen35-24gb/results/attempt-history.json`.
- The Ollama desktop app overrode inherited `OLLAMA_HOST` and
  `OLLAMA_CONTEXT_LENGTH` values with its SQLite `settings` row. Its preexisting
  `expose=1` and 262,144-token default explained why an ordinary restart reopened
  `0.0.0.0:11434`. Setting `expose=0` with a conservative 32,768-token desktop
  default fixed that; named aliases still loaded their exact larger contexts.

## Tool and harness behavior

- Deriving aliases with `FROM` plus parameters preserved the Qwen renderer,
  parser, chat template, thinking support, and tool support.
- An ambiguous multi-step benchmark prompt legitimately allowed prose. Making
  the required call explicit produced 5/5 success in every tool category and
  100% valid typed JSON arguments.
- Cline 4.1.6 stored provider state in the `saoudrizwan.claude-dev` row of VS
  Code's `state.vscdb`, not the newer standalone
  `~/.cline/data/settings/providers.json` layout. The installed extension source
  supplied the exact six fields used by the adapter.
- That SQLite adapter is gated on the exact 4.1.6 extension directory. A newer
  extension without a compatible public writer receives guided steps instead of
  optimistic private-state changes. An installed Cline CLI uses Ollama's public
  launcher.
- The tested host had no Cline command-line runner, so configuration was checked
  transactionally and transport/model behavior was covered by the native Ollama
  tool benchmark. Reloading VS Code and running one manual Cline prompt remained
  the only UI validation. The prompt is retained at
  `examples/qwen35-validated/coding-smoke-template/PROMPT.txt`.
- Codex CLI 0.146 did not let a V2 config file alone select OSS transport.
  `--oss` without an explicit model chose its default and began an unintended
  `gpt-oss:20b` pull. The new tag was identified by timestamp and removed
  immediately; it remains recoverable with `ollama pull gpt-oss:20b`.
  `codex-local-code` now pins transport, provider, model, context, and compaction
  together.
- Codex and Ollama use different model-catalog formats, so Codex logged a
  harmless fallback-metadata warning for the custom alias. Inference and native
  tool use still worked. The full coding smoke reported 108,167 tokens for a
  small fix, reinforcing that daily prompts should be explicit and scoped.
- Ollama exposed supported coding-tool configuration through
  `ollama launch <tool> --model <model> --config` and a matching `--restore`
  flow. The integration manager prefers that public adapter for VS Code, Codex,
  OpenCode, Copilot, Cline CLI, Qwen Code, and Codex App, after confirming the
  tool is installed.
- Continue, Aider, Zed, and JetBrains ACP expose public file formats that can be
  merged without replacing unrelated settings. Every edited file is hashed and
  snapshotted. Rollback restores it only while it still matches setup's output;
  later user edits produce a manual handoff.
- Xcode and Roo Code required UI choices in their supported local-model flows.
  Detection therefore generated exact guided steps instead of automating private
  editor state. JSON-with-comments receives the same safe fallback when a strict
  merge would discard comments or formatting.

## Portability boundary

- The one-command bootstrap is currently Windows-only and uses WinGet.
- The detector reads Ollama runtime logs across platforms, uses `nvidia-smi`
  when available, reads the 64-bit Windows registry for AMD/Intel fallback, and
  uses a conservative unified-memory budget on Apple Silicon.
- Recommendation and benchmark scripts are dependency-free Python and are
  portable wherever their required Ollama runtime evidence is available.
- Linux and macOS package-install and desktop-integration wrappers are not yet
  implemented. Use the maintainer workflow only when those prerequisites have
  already been provided.
