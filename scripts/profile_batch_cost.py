"""Where does the time go in the two execution paths?

The batched runner measured as *slower* than the per-process one, which
contradicts the arithmetic: a process costs ~33ms of interpreter
start-up, and the batch pays it once for three cases instead of three
times.  So either the saving is smaller than it looks, or the batch
pays a cost the per-process path does not.

This measures both paths single-threaded -- no contention -- and breaks
the batch down into its parts.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.batch_runner import (  # noqa: E402
    _build_child_script,
    _needs_rewrite,
    run_cases_batched,
)
from src.data_utils import load_jsonl  # noqa: E402
from src.sandbox import _execute, _run_single  # noqa: E402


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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    usable = [
        (s, list(s.meta["all_cases"]))
        for s in samples
        if (s.meta or {}).get("all_cases")
    ]
    usable = usable[: args.limit]
    n = max(1, len(usable))
    print(f"samples: {len(usable)}")
    print(f"cases per sample: {sorted({len(c) for _, c in usable})}")

    t = time.perf_counter()
    for _ in range(5):
        _execute("pass", args.timeout, None)
    empty_ms = (time.perf_counter() - t) / 5 * 1000
    print(f"\nempty child process:       {empty_ms:7.1f} ms")

    t = time.perf_counter()
    for sample, cases in usable:
        stdin, expected = cases[0]
        _run_single(_probe(sample, stdin, expected), args.timeout)
    one_ms = (time.perf_counter() - t) / n * 1000
    print(f"one case, per process:      {one_ms:7.1f} ms")

    t = time.perf_counter()
    for sample, cases in usable:
        for stdin, expected in cases:
            _run_single(_probe(sample, stdin, expected), args.timeout)
    pp_ms = (time.perf_counter() - t) / n * 1000
    print(f"all cases, per process:     {pp_ms:7.1f} ms/sample")

    t = time.perf_counter()
    for sample, cases in usable:
        run_cases_batched(sample, cases, timeout_s=args.timeout)
    batch_ms = (time.perf_counter() - t) / n * 1000
    print(f"all cases, batched:         {batch_ms:7.1f} ms/sample")
    print(f"ratio per-process/batched:  {pp_ms / max(1e-9, batch_ms):.2f}x")

    sample, cases = usable[0]
    handle, path = tempfile.mkstemp(suffix=".jsonl")
    import os

    os.close(handle)
    os.unlink(path)
    script = _build_child_script(sample, cases, path, _needs_rewrite(sample.code))
    t = time.perf_counter()
    _execute(script, args.timeout, None)
    child_ms = (time.perf_counter() - t) * 1000
    print(f"\nbatch child, whole run:     {child_ms:7.1f} ms")
    print(f"child minus empty start-up: {child_ms - empty_ms:7.1f} ms")

    t = time.perf_counter()
    for _ in range(5):
        _execute(
            f"import sys\nsys.path.insert(0, {str(ROOT)!r})\n"
            "from src.compare import stdout_matches\n",
            args.timeout,
            None,
        )
    import_ms = (time.perf_counter() - t) / 5 * 1000
    print(f"child with the import only: {import_ms:7.1f} ms ({import_ms - empty_ms:+.1f} vs empty)")

    print(f"\ngenerated child script: {len(script)} chars")


if __name__ == "__main__":
    main()
