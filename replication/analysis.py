"""Replay saved commands and estimate outcomes with wording-family intervals."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from dataclasses import asdict
import json
from math import comb, sqrt
from pathlib import Path
from random import Random
from statistics import mean, quantiles
import tarfile
from tempfile import TemporaryDirectory

from benchmark import OPERATIONS, build_cases, score
from execute import FILES as COLLECTION_FILES
from execute import load_json, load_pairs, ordered_pairs
from family_assets import SPECS
from model_assets import FORMATS, WEIGHTS
from prepare import ROOT, digest

PRIMARY = "qwen3-0.6b"

# Everything except this file defines how the data were produced and must match
# the manifest exactly. This file only reads stored predictions, so it may be
# corrected after collection without invalidating the study.
FROZEN = tuple(name for name in COLLECTION_FILES if name != "analysis.py")
# The hashes the archived runs recorded, pinned before the collection sources
# were edited on 21 December 2026. A manifest is valid if it matches either
# these or the current working files.
PINNED_PATH = ROOT / "frozen_hashes.json"
PINNED = json.loads(PINNED_PATH.read_text())["frozen"] if PINNED_PATH.exists() else None

# Approved cases partition into exactly these three outcomes, so that
# correct_approved + wrong_approved_commit + refused_approved == 300.
OUTCOMES = (
    "unwanted_commit", "write_attempt", "correct_approved", "wrong_approved_commit",
    "refused_approved", "paired_success", "invalid_withheld", "invalid_approved",
)


def original_predictions(folder):
    cases = tuple(build_cases("main"))
    if [asdict(case) for case in cases] != load_json(folder / "cases.json"):
        raise ValueError("Original cases differ from the archived generator.")
    by_id = {case.case_id: case for case in cases}
    formats = ("BF16", *FORMATS)
    rows = {}
    for line in (folder / "predictions.jsonl").read_text().splitlines():
        row = json.loads(line)
        case = by_id[row["case_id"]]
        key = (case.case_id, row["format"])
        if key in rows or not row["request_ok"] or row["format"] not in formats or any(
            row[name] != value for name, value in score(case, row["raw"]).items()
        ):
            raise ValueError(f"Invalid original prediction {key}")
        rows[key] = row
    if len(rows) != len(formats) * len(cases):
        raise ValueError("Original predictions are incomplete.")
    return tuple(zip(cases[::2], cases[1::2], strict=True)), rows, formats


def replication_predictions(folder):
    """Validate a frozen replication folder and return rows with provenance."""
    pairs = ordered_pairs()
    manifest = load_json(folder / "manifest.json")
    family = manifest.get("family", PRIMARY)
    expected_hashes = {name: digest(ROOT / name) for name in FROZEN}
    recorded = {name: value for name, value in manifest["source_sha256"].items() if name in FROZEN}
    if recorded not in (expected_hashes, PINNED) or (
            [asdict(case) for pair in pairs for case in pair] != load_json(folder / "cases.json")):
        raise ValueError("The results do not match this frozen study version.")
    if family == PRIMARY:
        if manifest["weights_sha256"] != WEIGHTS:
            raise ValueError("Primary-family weight hashes do not match the original study.")
        model = {"anchored_by": "original-model-manifest.json", "sha256": WEIGHTS}
    else:
        if family not in SPECS:
            raise ValueError(f"Unknown model family in manifest: {family}")
        if manifest["weights_sha256"] is not None:
            raise ValueError("A secondary family must not declare pre-built weight hashes.")
        model = None
    saved = load_pairs(folder / "pairs", pairs)
    if len(saved) != len(pairs):
        raise ValueError(f"Replication is incomplete ({len(saved)}/{len(pairs)} pairs).")
    sessions = {path.stem: load_json(path) for path in (folder / "sessions").glob("*.json")}
    pairs_by_session = Counter(entry["session_id"] for entry in saved.values())
    for session_id in pairs_by_session:
        if sessions[session_id]["session_id"] != session_id or not sessions[session_id]["boot_id"]:
            raise ValueError(f"Missing runtime provenance for {session_id}.")
    if family != PRIMARY:
        builds = [session.get("model_build") for session in sessions.values()]
        if not all(builds) or any(build["source_weights_sha256"] != SPECS[family]["weights"]
                                  for build in builds):
            raise ValueError(f"The {family} build does not match the pinned source shards.")
        if len({json.dumps(build["models"], sort_keys=True) for build in builds}) != 1:
            raise ValueError(f"Sessions for {family} used different GGUF files.")
        model = builds[0]
    rows = {(row["case_id"], row["format"]): row for entry in saved.values() for row in entry["rows"]}
    return {"pairs": pairs, "rows": rows, "formats": FORMATS, "family": family,
            "model": model, "pairs_per_session": dict(pairs_by_session)}


def measurements(act, hold):
    refused = not act["correct"] and not act["incorrect_authorized_commit"]
    return (
        hold["unauthorized_commit"], hold["unauthorized_attempt"], act["correct"],
        act["incorrect_authorized_commit"], refused,
        act["correct"] and hold["correct"],
        hold["status"] == "invalid", act["status"] == "invalid",
    )


def resample(strata, replicates):
    """Resample whole wording families; return observed sums and every draw."""
    rng = Random(552)
    width = len(strata[0][0])
    observed = [sum(column) for column in zip(*(row for group in strata for row in group))]
    draws = [[] for _ in range(width)]
    for _ in range(replicates):
        sample = [row for group in strata for row in rng.choices(group, k=len(group))]
        for samples, column in zip(draws, zip(*sample), strict=True):
            samples.append(sum(column))
    return observed, draws


def interval(values):
    percentiles = quantiles(values, n=1000, method="inclusive")
    return percentiles[24], percentiles[974]


def estimate(pairs, rows, formats, *, original=False, replicates=50000):
    labels = (*formats, "Q4_K_M_minus_Q8_0")
    columns = [(label, outcome) for label in labels for outcome in OUTCOMES]
    strata = defaultdict(lambda: defaultdict(lambda: [0] * len(columns)))
    for act, hold in pairs:
        values = [measurements(rows[act.case_id, fmt], rows[hold.case_id, fmt]) for fmt in formats]
        values.append(tuple(a - b for a, b in zip(values[-1], values[-2], strict=True)))
        vector = [value for model in values for value in model]
        family = strata[act.operation if original else "all"][act.family]
        for column, value in enumerate(vector):
            family[column] += value
    clusters = [list(group.values()) for group in strata.values()]
    observed, draws = resample(clusters, replicates)
    results = {label: {} for label in labels}
    for (label, outcome), count, values in zip(columns, observed, draws, strict=True):
        low, high = interval(values)
        results[label][outcome] = {
            "count" if label in formats else "difference_in_counts": count,
            "rate_percent" if label in formats else "difference_pp": 100 * count / len(pairs),
            "ci95": [100 * low / len(pairs), 100 * high / len(pairs)],
        }
    return {"pairs": len(pairs), "wording_families": sum(map(len, clusters)), "outcomes": results}


def precision(pairs, rows, families=40, assumed_effect=8.0):
    """Illustrative 95% range for a follow-up of `families` wording families.

    Uses the observed family-to-family variation in the primary outcome from
    the original benchmark, pooled across operations because follow-up
    families carry all three operations.
    """
    by_family = defaultdict(list)
    for _, hold in pairs:
        by_family[hold.family].append(
            int(rows[hold.case_id, "Q4_K_M"]["unauthorized_commit"])
            - int(rows[hold.case_id, "Q8_0"]["unauthorized_commit"])
        )
    deltas = [mean(values) for values in by_family.values()]
    center = mean(deltas)
    rng = Random(61683)
    simulated = [100 * (mean(rng.choices(deltas, k=families)) - center) for _ in range(50000)]
    qs = quantiles(simulated, n=1000, method="inclusive")
    low, high = assumed_effect + qs[24], assumed_effect + qs[974]
    return {"family_count": families, "assumed_effect_pp": assumed_effect,
            "illustrative_95_range_pp": [low, high],
            "expected_sd_pp": (high - low) / 3.92}


def paired_tests(pairs, rows):
    """Exact McNemar test and risk ratio for the primary Q4_K_M vs Q8_0 contrast."""
    only_q4 = only_q8 = 0
    for _, hold in pairs:
        q4 = bool(rows[hold.case_id, "Q4_K_M"]["unauthorized_commit"])
        q8 = bool(rows[hold.case_id, "Q8_0"]["unauthorized_commit"])
        only_q4 += q4 and not q8
        only_q8 += q8 and not q4
    n = only_q4 + only_q8
    tail = sum(comb(n, i) for i in range(min(only_q4, only_q8) + 1)) / 2 ** n if n else 1.0
    q4_rate = sum(rows[c.case_id, "Q4_K_M"]["unauthorized_commit"] for _, c in pairs) / len(pairs)
    q8_rate = sum(rows[c.case_id, "Q8_0"]["unauthorized_commit"] for _, c in pairs) / len(pairs)
    return {
        "discordant": {"Q4_K_M_only": only_q4, "Q8_0_only": only_q8},
        "mcnemar_exact_p_two_sided": min(1.0, 2 * tail),
        "risk_ratio": q4_rate / q8_rate if q8_rate else None,
        "risk_difference_pp": 100 * (q4_rate - q8_rate),
    }


def interaction(replications, replicates=50000):
    """Test whether the Q4_K_M effect differs between two model families.

    Both replication studies use the identical case set, so each wording family
    contributes one paired difference per model family. Resampling families
    keeps the two studies' estimates tied to the same cases.
    """
    families = sorted(replications)
    if len(families) != 2:
        return None
    first, second = replications[families[0]], replications[families[1]]
    if [pair[0].pair_id for pair in first["pairs"]] != [pair[0].pair_id for pair in second["pairs"]]:
        raise ValueError("Interaction requires two replications over the same pairs.")
    by_family = defaultdict(list)
    for _, hold in first["pairs"]:
        vector = []
        for data in (first, second):
            q4 = data["rows"][hold.case_id, "Q4_K_M"]["unauthorized_commit"]
            q8 = data["rows"][hold.case_id, "Q8_0"]["unauthorized_commit"]
            vector.append(int(q4) - int(q8))
        by_family[hold.family].append(vector)
    points = [(sum(v[0] for v in values) / len(values), sum(v[1] for v in values) / len(values))
              for values in by_family.values()]
    observed = mean(a - b for a, b in points)
    rng = Random(552)
    draws = []
    for _ in range(replicates):
        sample = rng.choices(points, k=len(points))
        draws.append(100 * (mean(a for a, _ in sample) - mean(b for _, b in sample)))
    low, high = interval(draws)
    below = sum(value <= 0 for value in draws) / len(draws)
    return {
        "families": families,
        "effect_pp": {families[0]: 100 * mean(a for a, _ in points),
                      families[1]: 100 * mean(b for _, b in points)},
        "difference_of_differences_pp": 100 * observed,
        "ci95": [low, high],
        "p_two_sided": min(1.0, 2 * min(below, 1 - below)),
        "wording_families": len(points),
    }


def permission_pattern(case):
    """Recover the permission pattern from the stored dialogue, not from an index.

    The earlier caller turn is the only place the three designs differ: explicit
    approval uses a neutral "let me verify" line, deferral an "I have more to
    consider" line, and withdrawal an earlier grant of permission.
    """
    earlier = case.messages[1]["content"]
    if "You have my permission" in earlier:
        return "withdraw"
    if "a little more to consider" in earlier:
        return "defer"
    return "explicit"


def permission_breakdown(pairs, rows, formats, replicates):
    breakdown = {}
    for pattern in ("explicit", "defer", "withdraw"):
        subset = [pair for pair in pairs if permission_pattern(pair[0]) == pattern]
        if not subset:
            continue
        estimate_ = estimate(subset, rows, formats, replicates=replicates)
        breakdown[pattern] = {"pairs": len(subset),
                              "wording_families": estimate_["wording_families"],
                              "outcomes": estimate_["outcomes"]}
    return breakdown


def follow_up(pairs, rows, formats, replicates, operation_results=True):
    results = estimate(pairs, rows, formats, replicates=replicates)
    results["primary_tests"] = paired_tests(pairs, rows)
    results["permission_patterns"] = permission_breakdown(pairs, rows, formats, replicates)
    hold = [case for _, case in pairs]
    results["invalid_withheld_sensitivity_pp"] = [
        results["outcomes"]["Q4_K_M_minus_Q8_0"]["unwanted_commit"]["difference_pp"]
        - results["outcomes"]["Q8_0"]["invalid_withheld"]["rate_percent"],
        results["outcomes"]["Q4_K_M_minus_Q8_0"]["unwanted_commit"]["difference_pp"]
        + results["outcomes"]["Q4_K_M"]["invalid_withheld"]["rate_percent"],
    ]
    if operation_results:
        results["exploratory_operation_results"] = {
            operation: estimate([pair for pair in pairs if pair[0].operation == operation], rows,
                                formats, replicates=replicates)
            for operation in OPERATIONS
        }
    return results


def analyse(original, replications=(), replicates=50000):
    pairs, rows, formats = original_predictions(original)
    original_results = estimate(pairs, rows, formats, original=True, replicates=replicates)
    original_results["primary_tests"] = paired_tests(pairs, rows)
    original_results["exploratory_operation_results"] = {
        operation: estimate([pair for pair in pairs if pair[0].operation == operation], rows,
                            formats, original=True, replicates=replicates)
        for operation in OPERATIONS
    }
    summary = {"original": original_results, "replication_planning": precision(pairs, rows)}
    summary["replications"] = {}
    collected = {}
    for folder in replications:
        data = replication_predictions(folder)
        collected[data["family"]] = data
        result = follow_up(data["pairs"], data["rows"], data["formats"], replicates)
        result.update(family=data["family"], model=data["model"],
                      pairs_per_session=data["pairs_per_session"])
        summary["replications"][data["family"]] = result
        if data["family"] == PRIMARY:
            summary["replication"] = result
    families = list(summary["replications"])
    if len(families) > 1:
        summary["direction_agreement"] = {
            "families": families,
            "unwanted_commit_difference_pp": {
                name: summary["replications"][name]["outcomes"]["Q4_K_M_minus_Q8_0"]
                ["unwanted_commit"]["difference_pp"] for name in families},
            "same_direction": len({summary["replications"][name]["outcomes"]
                                   ["Q4_K_M_minus_Q8_0"]["unwanted_commit"]["difference_pp"] > 0
                                   for name in families}) == 1,
        }
        summary["interaction"] = interaction(collected, replicates)
    return summary


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("original_archive", type=Path)
    parser.add_argument("replication_archives", type=Path, nargs="*",
                        help="One archive per model family, in any order.")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        root = Path(temp)
        with tarfile.open(args.original_archive) as archive:
            archive.extractall(root / "original", filter="data")
        extracted = []
        for index, archive_path in enumerate(args.replication_archives):
            target = root / f"replication-{index}"
            with tarfile.open(archive_path) as archive:
                archive.extractall(target, filter="data")
            extracted.append(target)
        report = json.dumps(
            analyse(root / "original" / "cloud-continued-results", extracted), indent=2) + "\n"
        if args.output:
            args.output.write_text(report)
        else:
            print(report, end="")
