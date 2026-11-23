"""Sweep the cascade over *rule subsets*, not score thresholds.

The decisive threshold turned out to be a weak knob: the decisive score
only takes three non-zero values (1.00, 0.95, 0.92), so every
threshold between 0.3 and 0.92 produces exactly the same behaviour.
A threshold can only be tuned if the scores spread out.

The knob that does work is *which rules are allowed to convict*.  This
script sweeps over subsets of the decisive rules and reports the
trade-off each one buys, together with the pure-dynamic baseline.

The rules are read from the static analyser's own output, so the sweep
cannot drift away from what the analyser actually does.
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.cascade import has_oracle, run_static  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402
from src.sandbox import run_sandbox  # noqa: E402
from src.schema import Sample  # noqa: E402

#: The rules that are allowed to convict on their own.
CANDIDATE_RULES = (
    "syntax_error",
    "undefined_name",
    "module_not_found",
    "div_by_zero",
    "empty_list_index",
    "overflow_risk",
)


def collect(samples: list[Sample], timeout_s: float, workers: int) -> list[dict]:
    """Record, per sample, the decisive rules it trips and the sandbox verdict."""

    def work(sample: Sample) -> dict:
        static = run_static(sample)
        dynamic = run_sandbox(sample, timeout_s=timeout_s)
        decisive_rules = {
            finding.rule
            for finding in static.findings
            if finding.severity == "decisive" and finding.rule in CANDIDATE_RULES
        }
        return {
            "id": sample.id,
            "y_true": sample.is_hallucination,
            "decisive_rules": decisive_rules,
            "routing_score": static.routing_score,
            "static_ms": static.elapsed_ms,
            "sandbox_predicted": dynamic.predicted,
            "sandbox_ms": dynamic.elapsed_ms,
            "has_oracle": has_oracle(sample),
        }

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(work, samples))


def replay(records: list[dict], allowed: frozenset[str]) -> dict:
    """Replay the cascade with only ``allowed`` rules allowed to convict."""
    tp = fp = fn = tn = 0
    sandbox_used = 0
    total_ms = 0.0

    for record in records:
        truth = record["y_true"]
        convicted_by_static = bool(record["decisive_rules"] & allowed)

        if convicted_by_static:
            convicted = True
            cost = record["static_ms"]
        elif not record["has_oracle"] and record["routing_score"] < 0.20:
            convicted = False
            cost = record["static_ms"]
        else:
            convicted = record["sandbox_predicted"]
            sandbox_used += 1
            cost = record["static_ms"] + record["sandbox_ms"]

        total_ms += cost

        if truth:
            if convicted:
                tp += 1
            else:
                fn += 1
        else:
            if convicted:
                fp += 1
            else:
                tn += 1

    n = len(records)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "rules": sorted(allowed),
        "n": n,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "sandbox_rate": round(sandbox_used / n, 4) if n else 0.0,
        "mean_ms": round(total_ms / n, 3) if n else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(ROOT / "data" / "processed" / "realllm_labeled.jsonl"),
    )
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))
    if args.limit:
        samples = samples[: args.limit]
    print(f"{len(samples)} samples")

    print("collecting rules and sandbox verdicts ...")
    records = collect(samples, timeout_s=args.timeout, workers=args.workers)

    # Which rules actually appear?
    seen: dict[str, int] = defaultdict(int)
    for record in records:
        for rule in record["decisive_rules"]:
            seen[rule] += 1
    print("decisive rules present:", dict(sorted(seen.items(), key=lambda kv: -kv[1])))

    # Sweep every subset of the rules that actually occur.
    present = [rule for rule in CANDIDATE_RULES if seen.get(rule)]
    results = []
    for size in range(len(present) + 1):
        for combo in itertools.combinations(present, size):
            results.append(replay(records, frozenset(combo)))

    # The baseline: the sandbox on everything.
    tp = fp = fn = tn = 0
    sandbox_used = 0
    total_ms = 0.0
    for record in records:
        convicted = record["sandbox_predicted"]
        sandbox_used += 1
        total_ms += record["static_ms"] + record["sandbox_ms"]
        if record["y_true"]:
            if convicted:
                tp += 1
            else:
                fn += 1
        else:
            if convicted:
                fp += 1
            else:
                tn += 1
    n = len(records)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    baseline = {
        "rules": ["<all sandbox>"],
        "n": n,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "sandbox_rate": 1.0,
        "mean_ms": round(total_ms / n, 3) if n else 0.0,
    }

    print("\n=== rule-subset sweep (sorted by f1) ===")
    header = (
        f"{'rules':46s} {'sandbox':>8} {'prec':>7} {'recall':>7} {'f1':>7} "
        f"{'tp':>5} {'fp':>5}"
    )
    print(header)
    print("-" * len(header))
    for row in sorted(results, key=lambda r: (-r["f1"], r["sandbox_rate"])):
        label = ",".join(row["rules"]) or "(none)"
        print(
            f"{label:46s} {row['sandbox_rate']:>8.4f} {row['precision']:>7.4f} "
            f"{row['recall']:>7.4f} {row['f1']:>7.4f} {row['tp']:>5} {row['fp']:>5}"
        )

    print("\n=== pure-dynamic baseline ===")
    print(
        f"{'<all sandbox>':46s} {baseline['sandbox_rate']:>8.4f} "
        f"{baseline['precision']:>7.4f} {baseline['recall']:>7.4f} "
        f"{baseline['f1']:>7.4f} {baseline['tp']:>5} {baseline['fp']:>5}"
    )

    # Subsets that match the baseline's f1 with fewer sandbox runs.
    better = [
        row
        for row in results
        if row["f1"] >= baseline["f1"] - 1e-9
        and row["sandbox_rate"] < baseline["sandbox_rate"]
    ]
    print("\n=== subsets matching the baseline's f1 with fewer sandbox runs ===")
    if better:
        for row in sorted(better, key=lambda r: r["sandbox_rate"]):
            label = ",".join(row["rules"]) or "(none)"
            print(
                f"  {label}: sandbox_rate={row['sandbox_rate']} f1={row['f1']} "
                f"precision={row['precision']} recall={row['recall']}"
            )
    else:
        print("  none -- every subset loses f1 against the pure-dynamic baseline")

    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    payload = {"baseline": baseline, "sweep": results}
    json_path = out_dir / "rule_subset_sweep.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nwrote {json_path}")


if __name__ == "__main__":
    main()
