"""What can the execution itself tell us before the verdict?

The routing tier cannot predict a late failure -- the measurement in
``scripts/measure_routing_signal.py`` shows that 8 of the 9 late
failures trigger no consistency rule at all, and that the samples
which do trigger one are 98.9% not late failures.  So a static
"start with one case and escalate" policy would lose 8 of the 9.

That leaves one place where information still is: the execution
itself.  This script measures the signals a first case produces, and
asks whether any of them separates the samples that need a second
case from the ones that do not.

The signals measured:

* ``passed`` -- the first case passed (the only signal the current
  cascade uses);
* ``slow`` -- the first case took an unusually long time;
* ``close`` -- the first case's output was *nearly* right, e.g. it
  differed only in the last character or in one number;
* ``mismatch_kind`` -- the output differed in a structural way (wrong
  number of lines, wrong length) rather than in a single value.

A signal that separates the two groups is worth a budget policy; a
signal that does not is worth nothing, and the honest result would be
that no such signal exists.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.batch_runner import run_cases_batched  # noqa: E402
from src.compare import _normalize_lines  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402


def _closeness(actual: str, expected) -> float:
    """How close two outputs are, in [0, 1].

    1.0 means identical; 0.0 means completely different.  The measure
    is the fraction of lines that match, which is crude but is exactly
    the kind of signal a budget policy could use.
    """
    if expected is None:
        return 1.0
    expected_lines = _normalize_lines(str(expected))
    actual_lines = _normalize_lines(actual)
    if not expected_lines and not actual_lines:
        return 1.0
    if not expected_lines or not actual_lines:
        return 0.0
    matching = 0
    for want, got in zip(expected_lines, actual_lines):
        if want == got:
            matching += 1
            continue
        # A number that is nearly right counts as close.
        try:
            if abs(float(want) - float(got)) <= max(1.0, abs(float(want)) * 0.01):
                matching += 1
                continue
        except ValueError:
            pass
    total = max(len(expected_lines), len(actual_lines))
    return matching / total if total else 1.0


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
        "--report", type=Path, default=ROOT / "results" / "execution_signals.json"
    )
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    usable = [s for s in samples if (s.meta or {}).get("all_cases")]
    if args.limit:
        usable = usable[: args.limit]
    print(f"samples: {len(usable)}", flush=True)

    def work(sample):
        cases = list(sample.meta["all_cases"])
        started = time.perf_counter()
        records = run_cases_batched(sample, cases, timeout_s=args.timeout)
        elapsed = (time.perf_counter() - started) * 1000

        first = records[0] if records else {}
        status = first.get("status", "?")
        closeness = _closeness(first.get("stdout") or "", cases[0][1])

        first_failure = None
        for index, record in enumerate(records):
            if record.get("status") in ("wrong_output", "exception"):
                first_failure = index
                break

        return {
            "id": sample.id,
            "label": sample.is_hallucination,
            "n_cases": len(cases),
            "first_status": status,
            "first_passed": status == "ok",
            "closeness": round(closeness, 3),
            "elapsed_ms": round(elapsed, 1),
            "first_failure": first_failure,
        }

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(work, usable))

    # The group that matters: samples whose first case passed but a
    # later case failed.  These are the ones a one-case policy would
    # wrongly clear.
    silent = [r for r in rows if r["first_passed"] and r["first_failure"] is not None]
    benign = [r for r in rows if r["first_passed"] and r["first_failure"] is None]
    print(f"\nfirst case passed but a later case failed: {len(silent)}")
    print(f"first case passed and nothing failed:       {len(benign)}")
    print(f"first case failed:                           {len(rows) - len(silent) - len(benign)}")

    if not silent:
        print("\nnothing to separate")
        return

    print("\nthe silent defects:")
    for row in silent:
        print(
            f"  {row['id']:14s} closeness={row['closeness']:.2f} "
            f"first_fail={row['first_failure']} elapsed={row['elapsed_ms']:.0f}ms"
        )

    print("\nsignal comparison:")
    for name, group in (("silent defects", silent), ("clean", benign)):
        if not group:
            continue
        closeness = sorted(r["closeness"] for r in group)
        elapsed = sorted(r["elapsed_ms"] for r in group)
        print(
            f"  {name:16s} n={len(group):4d} "
            f"closeness median={closeness[len(closeness)//2]:.3f} max={closeness[-1]:.3f} | "
            f"elapsed median={elapsed[len(elapsed)//2]:.0f}ms"
        )

    # Is there a threshold on closeness that catches the silent defects?
    print("\ncloseness threshold sweep (predicting 'a later case will fail'):")
    print(f"{'threshold':>10s} {'recall':>8s} {'precision':>10s} {'flagged':>8s}")
    for step in range(0, 21):
        threshold = step / 20.0
        flagged = [r for r in rows if r["first_passed"] and r["closeness"] >= threshold]
        caught = [r for r in silent if r["closeness"] >= threshold]
        recall = len(caught) / len(silent)
        precision = len(caught) / len(flagged) if flagged else 0.0
        print(
            f"{threshold:10.2f} {recall:8.3f} {precision:10.3f} {len(flagged):8d}"
        )

    statuses = Counter(r["first_status"] for r in rows)
    print("\nfirst-case statuses:", dict(statuses))

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(
            {
                "n": len(rows),
                "silent": silent,
                "statuses": dict(statuses),
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\nreport written to {args.report}")


if __name__ == "__main__":
    main()
