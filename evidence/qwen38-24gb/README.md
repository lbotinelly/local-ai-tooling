# Qwen3.8 27B validation on 24 GiB

This evidence compares the exact Ollama tags `qwen3.8:27b-q4_K_M` and
`qwen3.8:27b-mtp-q4_K_M` on the reference AMD Radeon RX 7900 XTX host.
Ollama 0.32.14 ran with flash attention, Q8 KV cache, one parallel request,
and one loaded model. Stable `local-code:*` aliases were not changed.

## Resolved artifacts

| Variant | Ollama digest | Reported size |
|---|---|---:|
| Standard Q4_K_M | `25b843619e944cd0ae6069f94ff4e5e26a16e109ccbc0a66a0f05979ed70098e` | 17,741,872,132 bytes |
| MTP Q4_K_M | `22130167c4c20e20c7b71454612966ca8e8171e9b3cc8ab6ce8aa6cbfec79643` | 17,741,872,154 bytes; enables `draft_num_predict 4` |

## Results

Both variants passed exact allocation and 100% GPU residency at 32,768,
65,536, and 98,304 tokens with three successful generations per profile and
no server warnings.

| Measurement | Standard | MTP |
|---|---:|---:|
| Mean short generation rate | 42.62 tok/s | 54.52 tok/s |
| Native tool-call categories passing | 5/5 | 5/5 |
| Valid structured tool calls | 30/30 | 30/30 |
| 64K canary exact retrieval | Pass | Pass |
| Canary prompt evaluation | 692.16 tok/s | 570.17 tok/s |
| Coding-suite adherence | 88.89% | 100% |
| Coding-suite mean generation | 34.35 tok/s | 52.52 tok/s |
| Coding-suite total wall time | 279.16 s | 189.41 s |

The standard variant's only required-check failure was one response truncated
at the suite's 1,400-token limit before its closing code fence. The MTP variant
passed all 27 deterministic coding attempts. The existing Qwen3.5 9B daily
alias produced empty final responses after consuming the output allowance in
thinking, so its apparent 0% result is not a valid quality comparison.

MTP is therefore the cataloged exact tag. Lane scores remain empty: these
checks establish deployability and constraint adherence, not subjective code
quality. A blind arena comparison is still required before the candidate may
win a recommendation lane.

## Evidence files

- `results/standard-context-benchmarks.json`
- `results/standard-tool-call-benchmarks.json`
- `results/standard-long-context-canary.json`
- `results/mtp-context-benchmarks.json`
- `results/mtp-tool-call-benchmarks.json`
- `results/mtp-long-context-canary.json`
- `results/evals/coding_quality-20260817T222720Z-summary.json`
- `results/evals/coding_quality-20260817T222720Z-generations.json`

The Modelfiles in `profiles/` reproduce the isolated candidate aliases without
promoting them to `local-code:*`.
