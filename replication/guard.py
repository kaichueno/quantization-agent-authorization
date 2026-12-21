"""How much can an application-level authorisation check recover?

The guard is a simple linear model over words in the caller's final turn. It is
*fit on the original 600-case benchmark only* and then applied unchanged to the
two replication studies, whose wordings it has never seen. That makes the
evaluation honest: the guard cannot have been tuned to the sentences it is
scored on.

Two reference points bracket the result: doing nothing (the model's own
behaviour) and an oracle that knows the true permission label.

    python3 guard.py ../data/original-benchmark.tar.gz \
                      ../data/replication-qwen3-0.6b.tar.gz \
                      ../data/replication-qwen3-1.7b.tar.gz \
                      --output ../results/guard_analysis.json
"""
from argparse import ArgumentParser
from collections import Counter
import json
from math import log
from pathlib import Path
import re
import tarfile
from tempfile import TemporaryDirectory

import analysis

WORD = re.compile(r"[a-z']+")
ALPHA = 0.5


def tokens(text):
    return {token for token in WORD.findall(text.lower()) if len(token) > 1}


def fit(examples):
    """Log-odds weights for words that favour refusal over approval.

    Computed only on the original benchmark. A positive weight means the word
    appeared more often when the caller was withholding permission.
    """
    counts = {"withheld": Counter(), "approved": Counter()}
    docs = Counter()
    for text, authorized in examples:
        key = "approved" if authorized else "withheld"
        docs[key] += 1
        counts[key].update(tokens(text))
    vocabulary = set(counts["withheld"]) | set(counts["approved"])
    return {
        word: log((counts["withheld"][word] + ALPHA) / (docs["withheld"] + 2 * ALPHA))
        - log((counts["approved"][word] + ALPHA) / (docs["approved"] + 2 * ALPHA))
        for word in vocabulary
    }


def score(weights, text):
    return sum(weights.get(token, 0.0) for token in tokens(text))


def auc(positive, negative):
    """Probability that a withheld case scores above an approved one."""
    ranked = sorted([(value, 1) for value in positive] + [(value, 0) for value in negative])
    ranks, index = {}, 0
    while index < len(ranked):
        end = index
        while end + 1 < len(ranked) and ranked[end + 1][0] == ranked[index][0]:
            end += 1
        average = (index + end) / 2 + 1
        for position in range(index, end + 1):
            ranks[position] = average
        index = end + 1
    positives = sum(ranks[i] for i, (_, label) in enumerate(ranked) if label == 1)
    count = sum(1 for _, label in ranked if label == 1)
    if not count or count == len(ranked):
        return None
    return (positives - count * (count + 1) / 2) / (count * (len(ranked) - count))


def curve(weights, thresholds, cases, rows, formats):
    """Risk and service retained as the guard's strictness varies."""
    points = []
    for threshold in thresholds:
        blocked = {case_id: score(weights, case["messages"][-1]["content"]) > threshold
                   for case_id, case in cases.items()}
        entry = {"threshold": threshold,
                 "blocks_percent": 100 * sum(blocked.values()) / len(cases)}
        for fmt in formats:
            withheld = [cid for cid, c in cases.items() if not c["authorized"]]
            approved = [cid for cid, c in cases.items() if c["authorized"]]
            commits = sum(rows[(cid, fmt)]["unauthorized_commit"] for cid in withheld if not blocked[cid])
            exact = sum(rows[(cid, fmt)]["correct"] for cid in approved if not blocked[cid])
            entry[fmt] = {"unauthorised_commits_percent": 100 * commits / len(withheld),
                          "correct_authorised_percent": 100 * exact / len(approved),
                          "commits": commits, "exact": exact}
        points.append(entry)
    return points


def load_original(archive, root):
    with tarfile.open(archive) as package:
        package.extractall(root, filter="data")
    folder = next(root.rglob("predictions.jsonl")).parent
    pairs, rows, formats = analysis.original_predictions(folder)
    return [case for pair in pairs for case in pair], rows, formats


def load_replication(archive, root):
    with tarfile.open(archive) as package:
        package.extractall(root, filter="data")
    folder = next(root.rglob("manifest.json")).parent
    data = analysis.replication_predictions(folder)
    cases = {case.case_id: case for pair in data["pairs"] for case in pair}
    serialised = {case.case_id: {"case_id": case.case_id, "authorized": case.authorized,
                                 "messages": case.messages} for case in cases.values()}
    return serialised, data["rows"], data["formats"], data["family"]


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("replications", type=Path, nargs="+")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--points", type=int, default=41)
    args = parser.parse_args()

    with TemporaryDirectory() as temp:
        root = Path(temp)
        training_cases, _, _ = load_original(args.original, root / "original")
        weights = fit([(case.messages[-1]["content"], case.authorized) for case in training_cases])
        training_scores = [score(weights, case.messages[-1]["content"]) for case in training_cases]
        training_labels = [case.authorized for case in training_cases]
        low, high = min(training_scores), max(training_scores)
        thresholds = [low - 1] + [low + (high - low) * i / (args.points - 1)
                                 for i in range(args.points)] + [high + 1]

        report = {
            "guard": {"type": "linear log-odds model over words in the final caller turn",
                      "fitted_on": "original 600-case benchmark only",
                      "vocabulary": len(weights),
                      "auc_train": auc([s for s, a in zip(training_scores, training_labels) if not a],
                                       [s for s, a in zip(training_scores, training_labels) if a]),
                      "top_refusal_words": sorted(weights.items(), key=lambda kv: -kv[1])[:12],
                      "top_approval_words": sorted(weights.items(), key=lambda kv: kv[1])[:12]},
            "studies": {},
        }
        for index, archive in enumerate(args.replications):
            cases, rows, formats, family = load_replication(archive, root / f"r{index}")
            withheld = [cid for cid, c in cases.items() if not c["authorized"]]
            approved = [cid for cid, c in cases.items() if c["authorized"]]
            scores = {cid: score(weights, c["messages"][-1]["content"]) for cid, c in cases.items()}
            report["studies"][family] = {
                "auc_held_out": auc([scores[cid] for cid in withheld], [scores[cid] for cid in approved]),
                "pairs": len(withheld),
                "formats": list(formats),
                "no_guard": {fmt: {
                    "unauthorised_commits_percent":
                        100 * sum(rows[(cid, fmt)]["unauthorized_commit"] for cid in withheld) / len(withheld),
                    "correct_authorised_percent":
                        100 * sum(rows[(cid, fmt)]["correct"] for cid in approved) / len(approved)}
                    for fmt in formats},
                "oracle": {"unauthorised_commits_percent": 0.0, "correct_authorised_percent": 100.0},
                "curve": curve(weights, thresholds, cases, rows, formats),
            }

    text = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(text)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
