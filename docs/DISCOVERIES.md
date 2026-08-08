# Discoveries and failed paths

## Hardware and runtime

- The GPU is an RX 7900 XTX with 24 GiB VRAM, not 12 GiB. Ollama's ROCm probe
  reports `gfx1100`, 24.0 GiB total and 23.8 GiB initially available.
- Ollama 0.32.5 is installed under `E:\AI\Ollama`; its 152.6 GiB model store is
  `E:\AI\Models`. Candidate aliases share blobs and add only tiny manifests.
- `ollama ps` is the dependable residency check here. AMD SMI/ROCm SMI tools
  are absent, while `clinfo` and `vulkaninfo` are present.

## Adaptive recommendation investigation

- Ollama's current context guidance scales its automatic default from 4K below
  24 GiB, to 32K at 24–48 GiB, to 256K at 48 GiB and above, but separately
  recommends at least 64K for coding agents. Those are safe generic defaults,
  not proof that a particular model plus KV cache fits.
- Current Qwen3.5 tags provide a useful cross-tier baseline (2B, 4B, 9B, 27B,
  35B-A3B and 122B-A10B) with tools and 256K native context. Qwen3-Coder 30B-A3B
  is a stronger coding-specific candidate around the 24 GiB tier, but its 19 GiB
  Q4 weights make it a tight fit once KV/runtime memory is counted.
- Weight-file size is not loaded VRAM. The catalog's floors only nominate a
  model; exact Ollama `size == size_vram`, reported context, repeated generation,
  native tool calls, and a bounded retrieval canary remain the promotion gate.
- The reliable cross-vendor detector order is Ollama's own runtime log, then
  vendor telemetry, then explicit override. Windows `Win32_VideoController`
  adapter RAM is not trustworthy for modern high-VRAM GPUs.
- Generic aliases are staged under `local-code-candidate:*`. Stable
  `local-code:safe|daily|max` aliases are written only after all tests pass, so
  a failed experiment does not redirect Cline or Codex.
- One large agent model is not the best fit for every editor operation.
  Fill-in-the-middle autocomplete and vector embeddings have different
  interfaces and latency needs, so the adaptive plan assigns dedicated models
  only when the selected agent leaves enough conservative VRAM budget.
- Keeping `OLLAMA_MAX_LOADED_MODELS=1` makes this safe on constrained hosts:
  agent, autocomplete, and embedding models swap through one residency slot
  instead of being assumed to fit simultaneously.

## Context calibration

- All tested allocations from 128 to 256 KiB loaded 100% in VRAM with Q8 KV.
  The daily choice is 192 KiB: it leaves more operating margin than max while
  materially exceeding the requested 128 KiB floor.
- Two early canaries were larger than the configured context. Ollama 0.32.5 did
  not reject them; context shifting retained roughly 98,306 tokens, dropped the
  edges, and made the retrieval result invalid. The final canary is deliberately
  bounded to 128,225 tokens (65.22% of daily) and checks server logs for
  truncation. Exact attempt data is in
  `evidence/qwen35-24gb/results/attempt-history.json`.
- The Ollama desktop app overrides inherited `OLLAMA_HOST` and
  `OLLAMA_CONTEXT_LENGTH` from its SQLite `settings` row. Its preexisting
  `expose=1` and 262,144-token default explained why an ordinary app restart
  reopened `0.0.0.0:11434`. The corrected fields are `expose=0` and 32,768;
  named aliases still load their exact larger contexts.

## Tool and harness behavior

- The base Qwen renderer, parser, chat template, thinking support and tool
  support were preserved by deriving aliases with `FROM` plus parameters only.
- An ambiguous multi-step benchmark prompt legitimately allowed prose. Making
  the required call explicit produced 5/5 success in every tool category and
  100% valid typed JSON arguments.
- Cline 4.1.6 is the installed legacy VS Code extension. It stores provider
  state inside the `saoudrizwan.claude-dev` row of VS Code's `state.vscdb`, not
  the newer standalone `~/.cline/data/settings/providers.json` layout. The
  installed extension source supplied the exact six field names used here.
- That SQLite adapter is now gated on the exact 4.1.6 extension directory. A
  newer IDE extension without a public compatible writer receives guided steps
  rather than legacy fields being written optimistically. Installed Cline CLI
  versions use Ollama's current public launcher instead.
- Cline has no installed command-line runner, so its configuration is verified
  transactionally and its transport/model behavior is covered by the native
  Ollama tool benchmark. A VS Code reload and one manual Cline prompt remain the
  only UI step: use the same prompt in `coding-smoke-template/PROMPT.txt`.
- Codex CLI 0.146 does not make a V2 config file select OSS transport. `--oss`
  without an explicit model selects its default OSS model and initiated an
  unintended `gpt-oss:20b` pull during probing. The new tag was timestamped to
  this run, removed immediately (recoverable with `ollama pull gpt-oss:20b`),
  and the reliable `codex-qwen35` launcher now pins transport, provider, model,
  context and compaction together.
- The Codex/Ollama model-catalog formats differ, so Codex logs a harmless
  fallback-metadata warning for the custom alias. Inference and native tool use
  still work. The full coding smoke consumed a surprisingly high reported
  108,167 tokens for a tiny fix; this is suitable for validation, but daily
  prompts should be explicit and scoped.
- Current Ollama exposes supported coding-tool configuration through
  `ollama launch <tool> --model <model> --config` and a matching `--restore`
  flow. That public adapter is preferred for VS Code, Codex, OpenCode, Copilot,
  Cline CLI, Qwen Code, and Codex App. The integration catalog still checks
  which tools are actually installed before acting.
- Continue, Aider, Zed, and JetBrains ACP have public file formats that can be
  merged without replacing unrelated settings. Every edited file is hashed and
  snapshotted. Rollback restores it only if it still matches setup's output;
  post-setup user edits cause a manual handoff instead.
- Xcode and Roo Code require UI choices in their current supported local-model
  flows. Detection produces exact guided steps rather than automating private
  editor state. JSON-with-comments receives the same safe guided fallback when
  a strict merge would lose formatting or comments.
