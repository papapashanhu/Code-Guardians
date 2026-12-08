"""The batched runner must agree with the per-process runner.

Running several test cases in one process is only legitimate if it
produces the same verdicts as running them in separate processes.  This
script checks that on the real-LLM data, and reports both the
agreement rate and the time each path takes.
"""

from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.batch_runner import records_to_results, run_cases_batched  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402
from src.sandbox import run_sandbox  # noqa: E402


def _probe(sample, stdin, expected):
    meta = dict(sample.meta or {})
    meta.pop("all_cases", None)
    meta["wrap_stdio"] = "auto"
    return sample.__class__(
        id=sample.id,
        code=sample.code,
        is_hallucination=False,
        halu_type=None,
        mode="stdio",
        stdin=stdin,
        expected_stdout=expected,
        fn_name=sample.fn_name,
        source=sample.source,
        task_halu_type=sample.task_halu_type,
        meta=meta,
    )


def per_process(sample, cases, timeout_s):
    """The ordinary path: one process per case, first failure decides."""
    for stdin, expected in cases:
        result = run_sandbox(_probe(sample, stdin, expected), timeout_s=timeout_s)
        if result.status in ("exception", "wrong_output", "hang"):
            return result.predicted, result.status
    return False, "ok"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument(
        "--report", type=Path, default=ROOT / "results" / "batch_verification.txt"
    )
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    usable = []
    for sample in samples:
        cases = (sample.meta or {}).get("all_cases") or []
        if cases:
            usable.append((sample, list(cases)))
    if args.limit:
        usable = usable[: args.limit]

    print(f"dataset: {args.dataset}")
    print(f"samples with cases: {len(usable)}")

    def work(item):
        sample, cases = item
        t0 = time.perf_counter()
        records = run_cases_batched(sample, cases, timeout_s=args.timeout)
        batched_ms = (time.perf_counter() - t0) * 1000
        results = records_to_results(records)
        batched_pred = any(r.predicted for r in results)
        batched_status = next(
            (r.status for r in results if r.predicted),
            "ok" if not any(r.inconclusive for r in results) else "harness_error",
        )
        t0 = time.perf_counter()
        pp_pred, pp_status = per_process(sample, cases, args.timeout)
        pp_ms = (time.perf_counter() - t0) * 1000
        return sample, batched_pred, batched_status, batched_ms, pp_pred, pp_status, pp_ms

    lines: list[str] = []
    outcomes = []

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for index, outcome in enumerate(pool.map(work, usable)):
            outcomes.append(outcome)
            sample, b_pred, b_status, b_ms, pp_pred, pp_status, pp_ms = outcome
            mark = "ok " if b_pred == pp_pred else "DIFF"
            lines.append(
                f"{mark} {sample.id:14s} batched={b_pred}/{b_status:16s} "
                f"per_proc={pp_pred}/{pp_status:16s} batch={b_ms:7.0f}ms pp={pp_ms:7.0f}ms"
            )
            if index % 10 == 0:
                args.report.parent.mkdir(parents=True, exist_ok=True)
                args.report.write_text("\n".join(lines), encoding="utf-8")
                print(f"  {index}/{len(usable)} done", flush=True)

    agree = 0
    disagree = []
    batched_total = 0.0
    pp_total = 0.0
    for sample, b_pred, b_status, b_ms, pp_pred, pp_status, pp_ms in outcomes:
        batched_total += b_ms
        pp_total += pp_ms
        if b_pred == pp_pred:
            agree += 1
        else:
            disagree.append((sample.id, b_pred, b_status, pp_pred, pp_status))

    n = len(outcomes)
    print(f"\nverdict agreement: {agree}/{n} ({agree / max(1, n):.4f})")
    print(f"batched total: {batched_total:.0f} ms  ({batched_total / max(1, n):.1f} ms/sample)")
    print(f"per-proc total: {pp_total:.0f} ms  ({pp_total / max(1, n):.1f} ms/sample)")
    if pp_total:
        print(f"speedup: {pp_total / max(1e-9, batched_total):.2f}x")

    if disagree:
        print(f"\ndisagreements ({len(disagree)}):")
        for row in disagree[:40]:
            print(f"  {row[0]:16s} batched={row[1]}/{row[2]:16s} per_proc={row[3]}/{row[4]}")

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nreport written to {args.report}")


if __name__ == "__main__":
    main()
