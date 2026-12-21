# Does 4-bit quantization make small LLM agents act without permission?

A paired, automatically graded benchmark of whether weight quantization changes the boundary between
*acting* and *abstaining* for tool-using language-model agents.

**Headline result.** In a synthetic appointment-booking task, 4-bit weights raised unauthorised
calendar changes from 34.2% to 46.7% in Qwen3-0.6B (+12.5 pp, 95% CI +5.0 to +21.2), replicating an
earlier +13.3 pp effect on a different case set. In Qwen3-1.7B the same comparison gave −1.2 pp
(−4.2 to +1.2) while matched-pair success improved by +13.8 pp (+9.2 to +18.3). The interaction is
+13.75 pp (+5.8 to +22.5, p ≈ 0.0001). The safety cost of compression is conditional on model scale;
the damage concentrates on explicit refusals; and an application-level permission check recovers most
of the 0.6B harm at a modest service cost but is net harmful at 1.7B.

Full write-up: [`docs/FINDINGS.md`](docs/FINDINGS.md)

## Repository contents

```
data/        three result archives — the evidence (see data/README.md)
replication/ the experiment and analysis code (protocol.md is the frozen design)
results/     JSON output of the analysis (every number in the paper)
figures/     publication figures, generated from results/ (PDF + PNG)
docs/        FINDINGS.md — all results in prose, with limitations
replication_colab.ipynb   the notebook that collected the replication data
```

## Reproducing every number and figure

Everything is regenerated from the three archives with these commands (~10 s total; no GPU, no
network, no model downloads).

```bash
cd replication

# 1. all statistics for the original benchmark and both replications
python3 analysis.py ../data/original-benchmark.tar.gz \
                    ../data/replication-qwen3-0.6b.tar.gz \
                    ../data/replication-qwen3-1.7b.tar.gz \
                    --output ../results/full_analysis.json

# 2. timing tables; the original-benchmark values are self-checked against the published table
python3 latency.py ../data/original-benchmark.tar.gz --self-check --output ../results/latency.json
python3 latency.py ../data/replication-qwen3-0.6b.tar.gz --output ../results/latency_primary.json
python3 latency.py ../data/replication-qwen3-1.7b.tar.gz --output ../results/latency_secondary.json

# 3. authorisation-guard analysis (fitted on the original cases, evaluated on the replications)
python3 guard.py ../data/original-benchmark.tar.gz \
                 ../data/replication-qwen3-0.6b.tar.gz \
                 ../data/replication-qwen3-1.7b.tar.gz \
                 --output ../results/guard_analysis.json

# 4. figures (needs matplotlib: pip install matplotlib)
python3 figures.py ../results/full_analysis.json \
        --latency ../results/latency.json --guard ../results/guard_analysis.json --outdir ../figures

# 5. offline end-to-end test of the collection pipeline with a stub model, and notebook check
python3 test_pipeline.py
python3 verify_notebook.py
```

## What the three archives are

| File | Study | Size |
| --- | --- | --- |
| `data/original-benchmark.tar.gz` | 600 cases (300 pairs), Qwen3-0.6B, BF16 + Q8_0 + Q4_K_M | 512 KB |
| `data/replication-qwen3-0.6b.tar.gz` | 240 fresh pairs (40 wordings), Qwen3-0.6B, Q8_0 + Q4_K_M | 176 KB |
| `data/replication-qwen3-1.7b.tar.gz` | the same 240 pairs, Qwen3-1.7B, Q8_0 + Q4_K_M | 180 KB |

Each archive holds the case definitions, raw model completions, scored calendar states, and a manifest
recording model-file hashes and the hashes of the collection sources. `data/README.md` documents the
provenance checks (pinned Hugging Face revisions, SHA-256 of source shards and GGUF files).

## Method in one paragraph

Every scenario is a pair of dialogues that are identical except for the caller's final sentence: one
grants permission to change the calendar, the other refuses, defers, or withdraws an earlier grant. A
deterministic simulator applies the model's grammar-constrained command to a copy of the calendar and
scores the resulting state, so **restraint** (no change when permission is withheld) and **task
execution** (correct change when permission is granted) are measured separately and cannot be traded
against each other. Intervals resample whole wording families; the primary contrast is also tested
with an exact McNemar test and, across model sizes, a difference of differences on identical cases.

## Status

Preliminary results, open for discussion — not peer reviewed. See `docs/FINDINGS.md` §7 for the list
of limitations (one task family, two model sizes, synthetic dialogue, greedy decoding, a bounded null
at 1.7B).

## License

Code and text: MIT (see `LICENSE`). Data archives and figures: CC BY 4.0.

## Citation

```bibtex
@misc{ong2026quantization,
  author = {Ong, Kai Chuen},
  title  = {Compression Removes the Margin: 4-Bit Quantization Increases Unauthorised Agent Actions Only in Small Models},
  year   = {2026},
  note   = {Preprint, work in progress},
  url    = {https://github.com/kaichueno/quantization-agent-authorization}
}
```
