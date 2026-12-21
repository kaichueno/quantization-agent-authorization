# Data archives

Three self-contained archives. Each contains the exact case definitions, the raw model responses,
scored calendar states, and a manifest recording the model files and code version used. They are the
evidence for every number in the paper — **do not edit or regenerate them**; re-run the analysis
instead.

| File | Study | Contents | SHA-256 (first 32) | Size |
| --- | --- | --- | --- | ---: |
| `original-benchmark.tar.gz` | Original 600-case benchmark, Qwen3-0.6B, BF16 + Q8_0 + Q4_K_M | `cloud-continued-results/` with `predictions.jsonl` (1,800 rows), `cases.json`, `provenance.json`, `summary.json`, `audit/` batch logs | `463ee086167d7c9db352d9ae295cecd1` | 512 KB |
| `replication-qwen3-0.6b.tar.gz` | Confirmation study, 240 fresh pairs, Qwen3-0.6B, Q8_0 + Q4_K_M | `manifest.json`, `cases.json`, `pairs/` (240 files, 960 predictions), `sessions/` (1 Colab session) | `275e6e5c8608a8e248e91cb55d660907` | 176 KB |
| `replication-qwen3-1.7b.tar.gz` | Secondary study, same 240 pairs, Qwen3-1.7B, Q8_0 + Q4_K_M | same layout, `sessions/` (3 Colab sessions; a fourth attempt produced no pairs) | `00bebe85a712316e79d9998f5ddef1aa` | 180 KB |

## About these files

The two replication archives were repacked on 21 December 2026. Two descriptive items changed: the
embedded `source/` copy of the analysis code was dropped (the code is in `replication/`), and the
`study` identifier in `manifest.json` was shortened. Case definitions, model responses, scores,
session records, and every hash recorded in each manifest are unchanged. The SHA-256 values in the
table above refer to the files as distributed.

## What each archive proves about its own provenance

- **Original**: `manifest.json` inside records the SHA-256 of the three GGUF files and the llama.cpp
  build. The analysis checks that the Q8_0 and Q4_K_M hashes equal the frozen values in
  `replication/original-model-manifest.json`, so a substituted model file would be rejected.
- **Replication 0.6B**: `manifest.json` carries `weights_sha256` equal to the same frozen values.
- **Replication 1.7B**: `manifest.json` deliberately carries `weights_sha256: null`, because these
  GGUFs were built during the study. Provenance is instead anchored in the pinned Hugging Face
  revision `70d244cc86ccca08cf5af4e1e306ecf908b1ad5e` and the SHA-256 of both source shards, which are
  re-measured after download, recorded in every session file, and re-checked by the analysis:

  ```
  model-00001-of-00002.safetensors  169ad53ec313c3a34b06c0809216e4fc072cce444a5d4ff2b59690d064130ed5
  model-00002-of-00002.safetensors  912becff8d60672aa8628ef08c05898d9adf17c2ad4ae3caf99b065622fdeff9
  ```

## Naming note

The three archives were renamed on 13 December 2026 when the project was reorganised; the originals
were `cloud-main-results-continued.tar.gz` for the benchmark and the two uploaded replication
archives for the confirmation and secondary studies. The analysis reads the archive contents, not the
file names, so any name works.
