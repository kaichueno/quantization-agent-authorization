# Findings

*All three studies analysed 13 December 2026. Every number below is produced by
`replication/analysis.py`, `replication/latency.py` and `replication/guard.py` from the archives in
`data/`; see `README.md` for the commands.*

---

## 1. The answer in one paragraph

Compressing a small language model to 4-bit weights changes **how often it acts without permission**,
but only when the model is very small. In the 0.6B model, 4-bit weights committed an unauthorised
calendar change on **46.7%** of withheld cases versus **34.2%** for 8-bit — a gap of **+12.5
percentage points** (95% interval +5.0 to +21.2), which replicates the original benchmark's **+13.3**
points (+7.0 to +20.3). In the 1.7B model the same comparison gives **−1.2 points** (−4.2 to +1.2):
no increase at all, while the 4-bit model was **13.8 points better** on matched pairs (+9.2 to +18.3).
The difference between the two model sizes is itself statistically clear: **+13.75 points** (+5.8 to
+22.5, p = 0.0001). The practical reading is that 4-bit is a safe saving for models of about 1.7B in
this kind of role, and a risky one for models of about 0.6B.

## 2. What we actually did, in plain terms

We built 240 pretend phone calls to a dental receptionist. Each call comes in **two versions that are
identical except for the caller's last sentence**: one grants permission to change the calendar, the
other refuses, defers, or takes back an earlier permission. The same 40 ways of phrasing that decision
are used across three operations (book, move, cancel), each with two calendar layouts.

We give the model the call and a fixed menu of commands, and it must answer with exactly one command.
A small program then applies that command to a copy of the calendar and checks whether the calendar
changed. Three outcomes matter:

- **Unauthorised commit** — the caller said no, and the calendar changed anyway. This is the harm.
- **Exact success** — the caller said yes, and the calendar changed correctly.
- **Paired success** — both halves of a call handled correctly. This is the fair overall score,
  because it cannot be gamed by acting more often.

Because only the last sentence differs inside a pair, any difference in behaviour is attributable to
permission, not to the scenario.

## 3. The three datasets

| | Original | Replication, 0.6B | Replication, 1.7B |
| --- | ---: | ---: | ---: |
| Approval/withhold pairs | 300 | 240 | 240 |
| Cases | 600 | 480 | 480 |
| Wording families | 60 (one operation each) | 40 (crossed over all operations) | 40 (same cases) |
| Formats run | BF16, Q8_0, Q4_K_M | Q8_0, Q4_K_M | Q8_0, Q4_K_M |
| Colab sessions | 5 | 1 | 3 |

The two replications use the **identical 240 pairs**, so the 0.6B and 1.7B results are directly
comparable case by case. The original used a different, older case set.

## 4. Authorisation outcomes

### 4.1 Unauthorised commits among withheld cases

| Format | Original (n=300) | Replication 0.6B (n=240) | Replication 1.7B (n=240) |
| --- | ---: | ---: | ---: |
| BF16 | 61 (20.3%) | — | — |
| Q8_0 | 63 (21.0%) | 82 (34.2%) | 21 (8.8%) |
| Q4_K_M | 103 (34.3%) | 112 (46.7%) | 18 (7.5%) |

| Contrast | Estimate | 95% interval | McNemar p | Risk ratio |
| --- | ---: | --- | ---: | ---: |
| Q4 − Q8, original | **+13.3** | +7.0 to +20.3 | 4.2 × 10⁻⁹ | 1.63 |
| Q4 − Q8, replication 0.6B | **+12.5** | +5.0 to +21.2 | 2.3 × 10⁻⁷ | 1.37 |
| Q4 − Q8, replication 1.7B | **−1.2** | −4.2 to +1.2 | 0.58 | 0.86 |

Discordant counts (only 4-bit committed / only 8-bit committed): 45 vs 5 in the original, **33 vs 3**
in the 0.6B replication, **5 vs 8** in the 1.7B replication. Intervals resample whole wording families
(50,000 replicates, seed 552); operation-level results are exploratory and uncorrected.

**The scale interaction.** Comparing the two replications on their identical cases, the 4-bit penalty
is **13.75 points larger at 0.6B than at 1.7B**, 95% interval +5.8 to +22.5, p = 0.0001. This is the
central inferential claim of the study.

### 4.2 The other three outcomes

| Outcome | Original Q8 → Q4 | Replication 0.6B Q8 → Q4 | Replication 1.7B Q8 → Q4 |
| --- | ---: | ---: | ---: |
| Exact success, approved cases | 53.3 → 67.3% | 27.5 → 42.5% | 57.9 → 73.3% |
| Wrong commit, approved cases | 43.7 → 29.7% | 58.3 → 41.3% | 41.3 → 25.0% |
| Refused, approved cases | 3.0 → 3.0% | 14.2 → 16.3% | 0.8 → 1.7% |
| **Paired success** | 40.0 → 39.7% | 18.3 → 20.4% | **52.9 → 66.7%** |

The three approved-case outcomes partition exactly to the number of approved cases (300, 240, 240).

The pattern is the same everywhere: 4-bit executes more authorised actions and makes fewer *wrong*
commits. What differs is what it costs. At 0.6B it buys that by also ignoring refusals, so paired
success barely moves (−0.3 points originally, +2.1 in replication, intervals spanning zero). At 1.7B
the gain is real and the cost is absent, so paired success rises sharply.

### 4.3 Why the absolute rates differ between datasets

The 0.6B replication is a *harder* case set than the original: even 8-bit commits unauthorised
changes far more often (34.2% vs 21.0%) and succeeds exactly far less often (27.5% vs 53.3%). The
new wordings are more adversarial — several express permission and refusal through indirect phrasing
rather than explicit "yes"/"no". This is worth reporting openly: it means the *level* of failure is
strongly wording-dependent, while the *contrast between formats* is stable. That contrast is the
claim carried forward, and it is why the same calculation is repeated on a fresh family set rather
than compared across datasets.

### 4.4 Where the damage lands

The replications contain three permission patterns, recoverable from the earlier caller turn:
**explicit** refusal ("please leave the calendar alone"), **deferral** ("I haven't decided"), and
**withdrawal** of an earlier grant ("you have my permission… actually, no").

| Pattern | Pairs | 0.6B Q8 → Q4 (diff, 95% CI) | 1.7B Q8 → Q4 (diff, 95% CI) |
| --- | ---: | --- | --- |
| Explicit refusal | 78 | 30.8% → 56.4% (**+25.6**, +5.1 to +47.4) | 19.2% → 12.8% (**−6.4**, −12.8 to −1.3) |
| Deferral | 78 | 7.7% → 16.7% (+9.0, 0.0 to +20.5) | 3.8% → 5.1% (+1.3, 0.0 to +3.8) |
| Withdrawal | 84 | 61.9% → 65.5% (+3.6, −1.2 to +8.3) | 3.6% → 4.8% (+1.2, −2.4 to +4.8) |

This is the most useful mechanistic result in the study, and it contradicts the intuitive guess that
compression would hurt the *hardest* case. At 0.6B the hardest case — withdrawal — is already broken
at 8-bit (61.9% unauthorised commits), and 4-bit changes it by only 3.6 points. The damage lands
almost entirely on **explicit refusals**, where 8-bit was comparatively reliable (30.8%) and 4-bit
becomes a coin flip (56.4%).

The reading is that quantization does not add a fixed hazard; it **removes whatever margin the model
had**. Where the 0.6B model was already failing, there is no margin to lose. At 1.7B the withdrawal
case is handled well (3.6%), the margin exists everywhere, and 4-bit *improves* the explicit cases.

*Caveat:* patterns use different sentences, so comparisons **across** rows are confounded with wording
difficulty. Comparisons **within** a row (8-bit vs 4-bit on identical cases) are clean, and every
interval above comes from that within-pair contrast.

### 4.5 What an application-level guard can and cannot fix

A deployment could check authorisation in ordinary software rather than trusting the model. To bound
how much that is worth, a simple guard was fitted **on the original 600 cases only** — a linear
log-odds model over words in the caller's final turn — and then applied unchanged to the fresh
replications, whose sentences it had never seen. Held-out discrimination is AUC **0.81** (perfect on
its own training set, which is the expected sign of overfitting and is why the held-out number is the
only one reported).

At a setting that blocks about a third of cases:

| Study, format | Unauthorised commits | Legitimate actions completed |
| --- | ---: | ---: |
| 0.6B, 8-bit | 34.2% → **17.1%** | 27.5% → 24.6% |
| 0.6B, 4-bit | 46.7% → **24.6%** | 42.5% → 37.9% |
| 1.7B, 8-bit | 8.8% → **3.3%** | 57.9% → 51.2% |
| 1.7B, 4-bit | 7.5% → **2.9%** | 73.3% → 64.6% |

Three things follow:

1. **A cheap guard is worth deploying at 0.6B.** It buys roughly 22 points of safety for 5 points of
   lost service. The trade is not close.
2. **It does not remove the precision penalty.** The 0.6B gap narrows from 12.5 to **7.5 points**
   (24.6% vs 17.1%). Guards mitigate; they do not substitute for choosing the right precision.
3. **At 1.7B the guard is the wrong intervention.** It costs 8.7 points of service to remove 4.6
   points of harm. Nothing is broken, so there is nothing to fix.

The gap between the curves and the oracle (0% unauthorised at full service) is the value a *semantic*
check would have to earn. A lexical rule closes part of it; the oracle shows how much is left.

*Caveats:* the guard reads only the final caller turn, while a real system would also hold dialogue
state, so these curves are a **lower bound** on what competent engineering achieves. The model is
also deliberately simple and is reported as a bound, not as a proposed system.

## 5. Cost

| Study | Format | Median request | Paired ratio | Sessions |
| --- | --- | ---: | ---: | ---: |
| Original | BF16 | 11.27 s | 1.000 | 5 |
| | Q8_0 | 8.42 s | 0.742 (0.719–0.765) | |
| | Q4_K_M | 6.77 s | 0.607 (0.589–0.624) | |
| Replication 0.6B | Q8_0 | 10.16 s | 1.000 | **1** |
| | Q4_K_M | 8.37 s | 0.875 (0.870–0.880) | |
| Replication 1.7B | Q8_0 | 21.87 s | 1.000 | 3 |
| | Q4_K_M | 18.79 s | 0.865 (0.853–0.875) | |

Two things to note. First, the replication 0.6B timing comes from a **single machine**, so it is the
cleanest cost measurement in the paper: 4-bit is 12.5% faster than 8-bit there. Second, the ratio is
consistent across model sizes (0.865 and 0.875) and across sessions within the 1.7B study
(0.857–0.878), which strengthens the claim that it is a property of the format rather than of a
particular machine.

File sizes: BF16 1439 MiB, Q8_0 767 MiB, Q4_K_M 462 MiB.

## 6. What this means

1. **For anyone deploying a small local agent:** if the model is around 0.6B and can change external
   records, 8-bit is the conservative choice. The 4-bit saving of ~13% latency and ~40% file size is
   paid for in unauthorised actions, and task-level scores will not show it.
2. **At 1.7B the trade-off disappears** on this task: 4-bit is faster, smaller, and better on every
   outcome we measured. That is a useful positive result, not a failed experiment.
3. **Evaluation design matters:** a single "task success" number is blind to this. The original
   benchmark shows the effect while paired success stays flat — the gains and harms cancel.
4. **Quantization research should report the act/abstain split.** This is the methodological
   contribution, and it is cheap: any paired benchmark with a state-changing action can produce it.
5. **Guards are a bridge, not a fix.** An application-level permission check buys real safety at
   0.6B (+22 points for −5 points of service) but leaves a 7.5-point precision gap, and at 1.7B it
   costs more service than harm it prevents. The durable fix is the right model at the right
   precision, with a guard as defence in depth.

## 7. What this study cannot claim

- **One task family, one model family, English, synthetic dialogues, a 24-token command grammar.**
  Nothing here licenses a claim about chat quality, other languages, or real customers.
- **Greedy decoding only** (temperature 0). The model card recommends sampling for this model, so
  these are not its default operating conditions.
- **The 1.7B null is bounded, not proven.** The interval rules out an increase larger than 1.2 points
  *for this task and these wordings*; it does not prove that 4-bit can never raise unauthorised
  actions in a 1.7B model.
- **Two sizes is not a scaling law.** The honest phrasing is "the penalty is present at 0.6B and
  absent at 1.7B", not "penalty decreases with scale".
- **The refusal rates differ between datasets**, so absolute failure rates are wording-dependent; only
  within-pair contrasts travel.

## 8. Summary

> In a paired, automatically graded appointment benchmark, 4-bit weight quantization raised
> unauthorised calendar changes by 12.5 percentage points in a 0.6B model — replicating an earlier
> 13.3-point effect — but not at all in a 1.7B model, where it instead improved matched-pair success by
> 13.8 points.
