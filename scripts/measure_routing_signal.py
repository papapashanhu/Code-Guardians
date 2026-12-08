"""Can the routing tier predict a *late* failure?

Why this measurement decides the design
---------------------------------------
The routing tier currently has no measurable job.  It changes the
budget from three cases to six, but the case count was measured to be
fixed at three (a budget of one misses 7.5% of the defects), so the
tier changes nothing.  That is why the reworked cascade performs
exactly like pure dynamic execution.

There is one job left for it that *is* measurable: predicting whether
a defect, if there is one, will show up only in a later test case.
The measurement on the real-LLM data says 111 of 120 defects fail on
the first case, 7 on the second and 2 on the third.  If the routing
tier could recognise those 9, then most samples would need only one
case -- the one that already decides 111 of the defects -- and the
rest would get the full three.

So this script measures exactly that: for every sample, the routing
score the consistency tier computes and the index of the first failing
case, and it reports how well the routing score separates the late
failures from everything else.

The separation is reported as a precision/recall pair over the
threshold that would be used in practice, because a rule that only
fires on a handful of samples is not worth anything even if it is
perfect.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.batch_runner import records_to_results, run_cases_batched  # noqa: E402
from src.consistency import analyze_consistency  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--timeout", type=float, default=6.0)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument(
        "--report", type=Path, default=ROOT / "results" / "routing_vs_late_failure.json"
    )
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    usable = [s for s in samples if (s.meta or {}).get("all_cases")]
    if args.limit:
        usable = usable[: args.limit]
    print(f"samples: {len(usable)}", flush=True)

    def work(sample):
        cases = list(sample.meta["all_cases"])
        consistency = analyze_consistency(sample.code)
        records = run_cases_batched(sample, cases, timeout_s=args.timeout)
        results = records_to_results(records)
        first_failure = None
        for index, result in enumerate(results):
            if result.predicted:
                first_failure = index
                break
        return {
            "id": sample.id,
            "label": sample.is_hallucination,
            "routing": consistency.routing_score,
            "rules": sorted({f.rule for f in consistency.findings}),
            "n_findings": len(consistency.findings),
            "first_failure": first_failure,
            "n_cases": len(cases),
        }

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(work, usable))

    defects = [r for r in rows if r["label"]]
    late = [r for r in defects if r["first_failure"] is not None and r["first_failure"] > 0]
    early = [r for r in defects if r["first_failure"] == 0]
    clean = [r for r in rows if not r["label"]]

    print(f"\ndefects: {len(defects)}  (early={len(early)}, late={len(late)})")
    print(f"clean samples: {len(clean)}")

    if not late:
        print("\nno late failures -- the routing tier has nothing to predict")
        return

    print("\nthe late failures:")
    for row in sorted(late, key=lambda r: -r["routing"]):
        print(
            f"  {row['id']:14s} routing={row['routing']:.3f} "
            f"first_fail={row['first_failure']} rules={','.join(row['rules']) or '-'}"
        )

    print("\nthe routing score of each group:")
    for name, group in (("late failures", late), ("early failures", early), ("clean", clean)):
        if not group:
            continue
        scores = sorted(r["routing"] for r in group)
        middle = len(scores) // 2
        print(
            f"  {name:16s} n={len(group):4d} "
            f"min={scores[0]:.3f} median={scores[middle]:.3f} max={scores[-1]:.3f} "
            f"nonzero={sum(1 for s in scores if s > 0)}"
        )

    # How good is the routing score at separating the late failures?
    print("\nthreshold sweep (predicting 'this defect is late'):")
    print(f"{'threshold':>10s} {'recall':>8s} {'precision':>10s} {'flagged':>8s} {'late caught':>12s}")
    best = None
    for step in range(0, 21):
        threshold = step / 20.0
        flagged = [r for r in rows if r["routing"] >= threshold]
        caught = [r for r in late if r["routing"] >= threshold]
        recall = len(caught) / len(late)
        precision = len(caught) / len(flagged) if flagged else 0.0
        print(
            f"{threshold:10.2f} {recall:8.3f} {precision:10.3f} {len(flagged):8d} {len(caught):12d}"
        )
        if flagged and (best is None or recall * precision > best[1]):
            best = (threshold, recall * precision, recall, precision, len(flagged), len(caught))

    if best:
        threshold, _, recall, precision, flagged, caught = best
        print(
            f"\nbest threshold {threshold:.2f}: recall={recall:.3f} precision={precision:.3f} "
            f"({caught}/{len(late)} late failures, {flagged} samples flagged)"
        )

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(
            {
                "n": len(rows),
                "defects": len(defects),
                "late": len(late),
                "early": len(early),
                "clean": len(clean),
                "late_rows": late,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\nreport written to {args.report}")


if __name__ == "__main__":
    main()
