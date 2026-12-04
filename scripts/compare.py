"""Compare benchmark results of several index configurations.

Reads the ``output/bench/<label>.json`` summaries written by ``benchmark.py`` and writes to
``output/compare/``:

- ``summary.md``: one row per configuration (total time, geometric mean speedup, improved and
  regressed queries, index count, size and build time, failed indexes);
- ``per_query.csv``: median time of every query under every configuration, and its speedup
  against the baseline;
- ``totals.png``, ``speedups.png`` and ``scatter_<label>.png``: the corresponding charts.

Speedup = baseline time / configuration time (above 1 means faster). A timed-out query counts as
the timeout value, so its time is a lower bound; summary rows that include one are flagged.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from db import OUTPUT_DIR

BENCH_DIR = OUTPUT_DIR / "bench"
COMPARE_DIR = OUTPUT_DIR / "compare"
# Floor for medians (s): avoids dividing by a zero time rounded by benchmark.py.
MIN_SECONDS = 1e-4


@dataclass
class Result:
    label: str
    medians: dict[str, float]
    timeouts: set[str]
    n_indexes: int
    index_bytes: int
    build_seconds: float | None
    failed: int


@dataclass
class Comparison:
    result: Result
    total: float
    speedup_total: float
    geomean: float
    improved: int
    regressed: int
    unchanged: int
    speedups: dict[str, float]


def load(path: Path) -> Result:
    data: dict[str, Any] = json.loads(path.read_text())
    return Result(
        label=str(data["label"]),
        medians={k: max(float(v), MIN_SECONDS) for k, v in data["median_seconds"].items()},
        timeouts=set(data["timeouts"]),
        n_indexes=len(data["secondary_indexes"]),
        index_bytes=int(data["secondary_index_bytes"]),
        build_seconds=data["index_build_seconds"],
        failed=len(data.get("failed_statements", [])),
    )


def compare(result: Result, baseline: Result, queries: list[str], threshold: float) -> Comparison:
    speedups = {q: baseline.medians[q] / result.medians[q] for q in queries}
    total = sum(result.medians[q] for q in queries)
    base_total = sum(baseline.medians[q] for q in queries)
    return Comparison(
        result=result,
        total=total,
        speedup_total=base_total / total,
        geomean=math.exp(sum(math.log(s) for s in speedups.values()) / len(speedups)),
        improved=sum(1 for s in speedups.values() if s > 1 + threshold),
        regressed=sum(1 for s in speedups.values() if s < 1 / (1 + threshold)),
        unchanged=sum(1 for s in speedups.values() if 1 / (1 + threshold) <= s <= 1 + threshold),
        speedups=speedups,
    )


def human_bytes(n: int) -> str:
    size = float(n)
    for unit in ("B", "kB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def render_summary(
    comparisons: list[Comparison], baseline: Result, n_queries: int, threshold: float
) -> str:
    lines = [
        f"# Comparison against `{baseline.label}` ({n_queries} queries)",
        "",
        f"Speedup = `{baseline.label}` time / configuration time (above 1 = faster). "
        f"Improved/regressed: speedup beyond ±{threshold:.0%}. "
        "`*` = at least one timeout, counted as the timeout value (the time is a lower bound).",
        "",
        "| configuration | total (s) | speedup (total) | speedup (geomean) | improved | "
        "unchanged | regressed | timeouts | indexes | failed | size | build (s) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for c in sorted(comparisons, key=lambda c: c.total):
        r = c.result
        mark = "*" if r.timeouts else ""
        build = "-" if r.build_seconds is None else f"{r.build_seconds:.0f}"
        lines.append(
            f"| {r.label} | {c.total:.1f}{mark} | {c.speedup_total:.2f} | {c.geomean:.2f} | "
            f"{c.improved} | {c.unchanged} | {c.regressed} | {len(r.timeouts)} | "
            f"{r.n_indexes} | {r.failed} | {human_bytes(r.index_bytes)} | {build} |"
        )
    lines += ["", "## Largest changes per configuration", ""]
    for c in comparisons:
        if c.result.label == baseline.label:
            continue
        ranked = sorted(c.speedups.items(), key=lambda item: item[1])
        worst = ", ".join(f"{q} x{s:.2f}" for q, s in ranked[:5])
        best = ", ".join(f"{q} x{s:.2f}" for q, s in reversed(ranked[-5:]))
        lines += [f"- **{c.result.label}**: best {best}; worst {worst}"]
    return "\n".join(lines) + "\n"


def write_per_query(
    path: Path, comparisons: list[Comparison], baseline: Result, queries: list[str]
) -> None:
    others = [c for c in comparisons if c.result.label != baseline.label]
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            ["query", f"{baseline.label}_s"]
            + [f"{c.result.label}_s" for c in others]
            + [f"{c.result.label}_speedup" for c in others]
        )
        for q in queries:
            writer.writerow(
                [q, baseline.medians[q]]
                + [c.result.medians[q] for c in others]
                + [round(c.speedups[q], 4) for c in others]
            )


def plot_totals(path: Path, comparisons: list[Comparison]) -> None:
    ordered = sorted(comparisons, key=lambda c: c.total)
    fig, ax = plt.subplots(figsize=(8, 0.5 * len(ordered) + 1.5))
    ax.barh([c.result.label for c in ordered], [c.total for c in ordered], color="#4C72B0")
    ax.invert_yaxis()
    ax.set_xlabel("total workload time (s, sum of per-query medians)")
    ax.set_title("Total execution time per configuration")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_speedups(path: Path, comparisons: list[Comparison], baseline: Result) -> None:
    fig, ax = plt.subplots(figsize=(9, 5))
    for c in comparisons:
        if c.result.label == baseline.label:
            continue
        values = sorted(c.speedups.values(), reverse=True)
        ax.plot(range(1, len(values) + 1), values, label=c.result.label)
    ax.axhline(1, color="grey", linewidth=0.8, linestyle="--")
    ax.set_yscale("log")
    ax.set_xlabel("queries, sorted by speedup")
    ax.set_ylabel(f"speedup vs {baseline.label} (log)")
    ax.set_title("Per-query speedups")
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_scatter(path: Path, c: Comparison, baseline: Result, queries: list[str]) -> None:
    xs = [baseline.medians[q] for q in queries]
    ys = [c.result.medians[q] for q in queries]
    low, high = min(xs + ys) * 0.8, max(xs + ys) * 1.25
    fig, ax = plt.subplots(figsize=(6, 6))
    ax.plot([low, high], [low, high], color="grey", linewidth=0.8, linestyle="--")
    ax.scatter(xs, ys, s=14, color="#4C72B0")
    for q, x, y in zip(queries, xs, ys, strict=True):
        if max(x / y, y / x) >= 2:  # label only large changes to keep the chart readable
            ax.annotate(q, (x, y), fontsize=7, xytext=(3, 3), textcoords="offset points")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlim(low, high)
    ax.set_ylim(low, high)
    ax.set_xlabel(f"{baseline.label} (s, log)")
    ax.set_ylabel(f"{c.result.label} (s, log)")
    ax.set_title(f"Per-query time: points below the diagonal are faster than {baseline.label}")
    ax.title.set_fontsize(9)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument(
        "labels", nargs="*", help="benchmark labels to compare (default: all in --bench-dir)"
    )
    parser.add_argument("--baseline", help="reference label (default: fkindexes, else pk)")
    parser.add_argument("--bench-dir", type=Path, default=BENCH_DIR)
    parser.add_argument("--out-dir", type=Path, default=COMPARE_DIR)
    parser.add_argument(
        "--threshold", type=float, default=0.10, help="relative change counted as noise"
    )
    args = parser.parse_args()
    bench_dir: Path = args.bench_dir

    paths = (
        [bench_dir / f"{label}.json" for label in args.labels]
        if args.labels
        else sorted(bench_dir.glob("*.json"))
    )
    missing = [p for p in paths if not p.exists()]
    if missing:
        raise SystemExit(f"missing results: {', '.join(str(p) for p in missing)}")
    results = {r.label: r for r in map(load, paths)}
    if len(results) < 2:
        raise SystemExit(f"need at least two results to compare, found {len(results)}")

    baseline_label = args.baseline or next(
        (name for name in ("fkindexes", "pk") if name in results), None
    )
    if baseline_label is None or baseline_label not in results:
        raise SystemExit(f"baseline not found; choose one of: {', '.join(results)}")
    baseline = results[baseline_label]

    # Only queries measured by every configuration are comparable.
    queries = [q for q in baseline.medians if all(q in r.medians for r in results.values())]
    skipped = {q for r in results.values() for q in r.medians} - set(queries)
    if skipped:
        print(f"ignored {len(skipped)} queries not measured everywhere", file=sys.stderr)

    comparisons = [compare(r, baseline, queries, args.threshold) for r in results.values()]
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = render_summary(comparisons, baseline, len(queries), args.threshold)
    (out_dir / "summary.md").write_text(summary)
    write_per_query(out_dir / "per_query.csv", comparisons, baseline, queries)
    plot_totals(out_dir / "totals.png", comparisons)
    plot_speedups(out_dir / "speedups.png", comparisons, baseline)
    for c in comparisons:
        if c.result.label != baseline.label:
            plot_scatter(out_dir / f"scatter_{c.result.label}.png", c, baseline, queries)

    print(summary)
    print(f"wrote {out_dir}/summary.md, per_query.csv and charts", file=sys.stderr)


if __name__ == "__main__":
    main()
