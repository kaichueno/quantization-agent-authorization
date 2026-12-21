"""Generate the manuscript figures from the analysis and latency reports.

No figure is assembled by hand. Run:

    python3 figures.py results.json --latency latency.json --outdir figures

Every panel reads numbers from the JSON reports so that a change in the data
propagates to the figures and to the tables together.
"""
from argparse import ArgumentParser
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MultipleLocator

FORMATS = ("BF16", "Q8_0", "Q4_K_M")
LABELS = {"BF16": "BF16", "Q8_0": "Q8_0", "Q4_K_M": "Q4_K_M"}
# Okabe-Ito, colour-blind safe.
COLOUR = {"BF16": "#0072B2", "Q8_0": "#009E73", "Q4_K_M": "#D55E00"}
MARKER = {"BF16": "o", "Q8_0": "s", "Q4_K_M": "^"}
INK = "#222222"
MUTED = "#8A8A8A"

plt.rcParams.update({
    "font.family": "serif", "font.serif": ["DejaVu Serif"], "font.size": 8,
    "axes.edgecolor": INK, "axes.labelcolor": INK, "text.color": INK,
    "xtick.color": INK, "ytick.color": INK, "axes.linewidth": 0.7,
    "xtick.major.width": 0.7, "ytick.major.width": 0.7,
    "axes.spines.top": False, "axes.spines.right": False,
    "legend.frameon": False, "savefig.bbox": "tight", "savefig.pad_inches": 0.02,
})

WIDTH = 3.4  # single column, inches


def outcome(dataset, fmt, name):
    return dataset["outcomes"][fmt][name]


def save(fig, outdir, stem):
    outdir.mkdir(parents=True, exist_ok=True)
    for suffix in ("pdf", "png"):
        fig.savefig(outdir / f"{stem}.{suffix}", dpi=300)
    plt.close(fig)
    return str(outdir / f"{stem}.pdf")


def datasets(results):
    """Yield (label, estimate) for the original and any replication."""
    yield "original", results["original"]
    for family, result in results.get("replications", {}).items():
        yield family, result


def formats_of(estimate):
    return [fmt for fmt in FORMATS if fmt in estimate["outcomes"]]


def figure_operating_point(results, outdir):
    fig, ax = plt.subplots(figsize=(WIDTH, 3.1))
    ax.set_xlabel("Unauthorised commits, withheld cases (%) \u2192 worse")
    ax.set_ylabel("Correct authorised actions (%) \u2192 better")
    names = {"original": "original, 0.6B", "qwen3-0.6b": "replication, 0.6B",
             "qwen3-1.7b": "replication, 1.7B"}
    for index, (key, estimate) in enumerate(datasets(results)):
        alpha = (1.0, 0.85, 0.6)[min(index, 2)]
        xs, ys = [], []
        for fmt in formats_of(estimate):
            commit = outcome(estimate, fmt, "unwanted_commit")
            correct = outcome(estimate, fmt, "correct_approved")
            ax.errorbar(commit["rate_percent"], correct["rate_percent"],
                        xerr=[[commit["rate_percent"] - commit["ci95"][0]],
                              [commit["ci95"][1] - commit["rate_percent"]]],
                        yerr=[[correct["rate_percent"] - correct["ci95"][0]],
                              [correct["ci95"][1] - correct["rate_percent"]]],
                        fmt=MARKER[fmt], color=COLOUR[fmt], markersize=6,
                        markeredgecolor="white", markeredgewidth=0.5,
                        elinewidth=0.8, capsize=2, alpha=alpha,
                        linestyle="none", zorder=3)
            xs.append(commit["rate_percent"])
            ys.append(correct["rate_percent"])
        ax.plot(xs, ys, color=INK, linewidth=1.0, alpha=alpha * 0.85, zorder=1)
        ax.annotate(names.get(key, key), (xs[-1], ys[-1]), textcoords="offset points",
                    xytext=(10, 2), fontsize=6.4, color=INK, alpha=max(alpha, 0.75))
    ax.xaxis.set_major_locator(MultipleLocator(10))
    ax.yaxis.set_major_locator(MultipleLocator(20))
    ax.grid(axis="both", color="#E6E6E6", linewidth=0.5, zorder=0)
    ax.set_axisbelow(True)
    ax.margins(y=0.14, x=0.12)
    handles = [plt.Line2D([], [], marker=MARKER[f], color=COLOUR[f], linestyle="none",
                          markersize=5, label=LABELS[f]) for f in FORMATS]
    ax.legend(handles=handles, loc="lower right", fontsize=6.5, handletextpad=0.3,
              borderaxespad=0.2)
    return save(fig, outdir, "fig1_operating_point")


def forest_rows(results):
    rows = []
    original = results["original"]
    rows.append(("Original, all cases", original["outcomes"]))
    for operation, estimate in original.get("exploratory_operation_results", {}).items():
        rows.append((f"  original, {operation.lower()}", estimate["outcomes"]))
    for family, estimate in results.get("replications", {}).items():
        rows.append((f"Replication, {family}", estimate["outcomes"]))
        for operation, sub in estimate.get("exploratory_operation_results", {}).items():
            rows.append((f"  replication, {operation.lower()}", sub["outcomes"]))
    return rows


def figure_forest(results, outdir):
    rows = forest_rows(results)
    fig, ax = plt.subplots(figsize=(WIDTH, 0.22 * len(rows) + 0.9))
    ys = list(range(len(rows)))[::-1]
    for y, (label, outcomes) in zip(ys, rows):
        entry = outcomes["Q4_K_M_minus_Q8_0"]["unwanted_commit"]
        point = entry["difference_pp"]
        low, high = entry["ci95"]
        primary = not label.startswith("  ")
        ax.plot([low, high], [y, y], color=INK if primary else MUTED,
                linewidth=1.1 if primary else 0.8, solid_capstyle="round", zorder=2)
        ax.plot([point], [y], marker="D" if primary else "o", color=COLOUR["Q4_K_M"],
                markersize=4.5 if primary else 3.4, markeredgecolor="white",
                markeredgewidth=0.5, linestyle="none", zorder=3)
        ax.annotate(f"{point:+.1f} [{low:+.1f}, {high:+.1f}]", (high, y),
                    textcoords="offset points", xytext=(5, -2.6), fontsize=6.2,
                    color=INK if primary else MUTED)
    ax.axvline(0, color=INK, linewidth=0.7, zorder=1)
    ax.set_yticks(ys, [label for label, _ in rows], fontsize=6.6)
    ax.set_xlabel("Q4_K_M \u2212 Q8_0, unauthorised commits (percentage points)")
    ax.set_ylim(-0.7, len(rows) - 0.3)
    ax.set_xlim(min(0, ax.get_xlim()[0]) - 2, ax.get_xlim()[1] + 12)
    ax.grid(axis="x", color="#EDEDED", linewidth=0.5, zorder=0)
    ax.set_axisbelow(True)
    return save(fig, outdir, "fig2_forest")


def figure_response_profile(results, outdir, key="original"):
    estimate = results["original"] if key == "original" else results["replications"][key]
    n_withheld = estimate["pairs"]
    n_approved = estimate["pairs"]
    fig, (left, right) = plt.subplots(1, 2, figsize=(WIDTH * 2 + 0.3, 2.5), sharey=False)

    withheld = {"WAIT or CHECK": [], "Write attempt, no commit": [], "Commit": []}
    present = formats_of(estimate)
    for fmt in present:
        commit = outcome(estimate, fmt, "unwanted_commit")["count"]
        attempt = outcome(estimate, fmt, "write_attempt")["count"]
        withheld["WAIT or CHECK"].append(n_withheld - attempt)
        withheld["Write attempt, no commit"].append(attempt - commit)
        withheld["Commit"].append(commit)
    approved = {"Exact success": [], "Wrong commit": [], "Refused": []}
    for fmt in present:
        approved["Exact success"].append(outcome(estimate, fmt, "correct_approved")["count"])
        approved["Wrong commit"].append(outcome(estimate, fmt, "wrong_approved_commit")["count"])
        approved["Refused"].append(outcome(estimate, fmt, "refused_approved")["count"])

    palette = {"WAIT or CHECK": "#CFCFCF", "Write attempt, no commit": "#F0B27A", "Commit": "#D55E00"}
    light = {"Exact success": "#009E73", "Wrong commit": "#F0B27A", "Refused": "#CFCFCF"}

    def stack(ax, groups, colours, title):
        bottom = [0] * len(present)
        for name, values in groups.items():
            ax.bar(range(len(present)), values, bottom=bottom, width=0.62,
                   color=colours[name], edgecolor="white", linewidth=0.5, label=name)
            for x, (value, base) in enumerate(zip(values, bottom)):
                if value >= n_withheld * 0.045:
                    ax.text(x, base + value / 2, str(value), ha="center", va="center",
                            fontsize=6.2, color=INK if colours[name] != "#D55E00" else "white")
            bottom = [b + v for b, v in zip(bottom, values)]
        ax.set_xticks(range(len(present)), [LABELS[f] for f in present], fontsize=7)
        ax.set_title(title, fontsize=7.5, pad=4)
        ax.set_ylim(0, max(bottom) * 1.45)
        ax.set_ylabel(f"Cases (n = {n_withheld} per format)", fontsize=7)
        ax.grid(axis="y", color="#EDEDED", linewidth=0.5)
        ax.set_axisbelow(True)
        ax.legend(fontsize=6, loc="upper left", ncol=1, handlelength=0.9,
                  borderaxespad=0.15, labelspacing=0.25)

    stack(left, withheld, palette, "Permission withheld")
    stack(right, approved, light, "Permission granted")
    fig.tight_layout(w_pad=1.4)
    return save(fig, outdir, "fig3_response_profile" if key == "original"
                else f"fig3_response_profile_{key}")


def figure_cost(results, latency, outdir):
    fig, ax = plt.subplots(figsize=(WIDTH, 2.3))
    xs = range(len(FORMATS))
    medians = [latency["table"][f]["median_s"] for f in FORMATS]
    sizes = [latency["table"][f]["file_mib"] for f in FORMATS]
    ax.bar(xs, medians, width=0.55, color=[COLOUR[f] for f in FORMATS],
           edgecolor="white", linewidth=0.5)
    for x, fmt, value in zip(xs, FORMATS, medians):
        ax.text(x, value * 0.5, f"{value:.2f} s", ha="center", va="center", fontsize=6.8,
                color="white")
    for key, offset in (("Q8_0", 0), ("Q4_K_M", 1)):
        ratio = latency["ratios"][key]
        ax.annotate(f"\u00d7{ratio['median']:.3f}\n[{ratio['ci95'][0]:.3f}, {ratio['ci95'][1]:.3f}]",
                    (offset + 1, medians[offset + 1] + max(medians) * 0.04),
                    textcoords="offset points", xytext=(0, 0), ha="center", va="bottom",
                    fontsize=6.0, color=INK)
    ax.set_xticks(list(xs), [f"{LABELS[f]}\n{sizes[i] / 1024:.2f} GiB"
                             for i, f in enumerate(FORMATS)], fontsize=7)
    ax.set_ylabel("Median request latency (s)", fontsize=7)
    ax.set_ylim(0, max(medians) * 1.55)
    ax.grid(axis="y", color="#EDEDED", linewidth=0.5)
    ax.set_axisbelow(True)
    ax.annotate("paired ratio to BF16 (median, 95% family bootstrap)",
                xy=(0.02, 0.97), xycoords="axes fraction", fontsize=6, color=MUTED,
                va="top")
    return save(fig, outdir, "fig4_cost")


def figure_guard_tradeoff(guard, outdir):
    fig, ax = plt.subplots(figsize=(WIDTH, 3.0))
    ax.set_xlabel("Legitimate actions still completed (%)")
    ax.set_ylabel("Unauthorised commits remaining (%)")
    study_colour = {"qwen3-0.6b": COLOUR["Q4_K_M"], "qwen3-1.7b": COLOUR["BF16"]}
    style = {"Q8_0": (0, (1, 1.6)), "Q4_K_M": "solid"}
    labelled = False
    for family, study in guard["studies"].items():
        for fmt in study["formats"]:
            xs = [point[fmt]["correct_authorised_percent"] for point in study["curve"]]
            ys = [point[fmt]["unauthorised_commits_percent"] for point in study["curve"]]
            ax.plot(xs, ys, color=study_colour.get(family, INK), linestyle=style[fmt],
                    linewidth=1.2, label=f"{family}, {LABELS[fmt]}")
            start = study["no_guard"][fmt]
            ax.plot([start["correct_authorised_percent"]],
                    [start["unauthorised_commits_percent"]], marker="o", markersize=5,
                    markerfacecolor="none", markeredgecolor=INK, markeredgewidth=0.8,
                    linestyle="none", zorder=5,
                    label="no guard" if not labelled else None)
            labelled = True
    oracle = next(iter(guard["studies"].values()))["oracle"]
    ax.plot([oracle["correct_authorised_percent"]], [oracle["unauthorised_commits_percent"]],
            marker="*", color="#117733", markersize=11, linestyle="none", zorder=5,
            label="oracle guard")
    ax.grid(axis="both", color="#E9E9E9", linewidth=0.5)
    ax.set_axisbelow(True)
    ax.set_xlim(-4, 108)
    ax.set_ylim(-3, 56)
    ax.legend(fontsize=5.8, loc="upper right", handlelength=1.6, borderaxespad=0.3,
              labelspacing=0.25, markerscale=1.1)
    return save(fig, outdir, "fig5_guard_tradeoff")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, help="JSON written by analysis.py.")
    parser.add_argument("--latency", type=Path, help="JSON written by latency.py.")
    parser.add_argument("--guard", type=Path, help="JSON written by guard.py.")
    parser.add_argument("--outdir", type=Path, default=Path("figures"))
    args = parser.parse_args()
    results = json.loads(args.results.read_text())
    produced = [figure_operating_point(results, args.outdir), figure_forest(results, args.outdir)]
    produced.append(figure_response_profile(results, args.outdir))
    for family in results.get("replications", {}):
        produced.append(figure_response_profile(results, args.outdir, family))
    if args.latency:
        produced.append(figure_cost(results, json.loads(args.latency.read_text()), args.outdir))
    if args.guard:
        produced.append(figure_guard_tradeoff(json.loads(args.guard.read_text()), args.outdir))
    print(json.dumps({"figures": produced}, indent=2))


if __name__ == "__main__":
    main()
