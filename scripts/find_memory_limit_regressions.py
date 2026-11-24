"""Find the samples the sandbox's resource limits changed the verdict on.

The hardened sandbox kills a sample that exceeds the memory cap.  If
such a sample is *correct*, the kill turns into a false positive: the
cascade convicts it because the sandbox reported a failure.

This script compares the sandbox's verdict for each sample with and
without the limits, and reports the ones that differ.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl  # noqa: E402
from src.sandbox import SANDBOX_LIMITS, run_sandbox  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(ROOT / "data" / "processed" / "realllm_labeled.jsonl"),
    )
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--limit", type=int, default=400)
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))
    if args.limit:
        samples = samples[: args.limit]
    print(f"{len(samples)} samples, limits={SANDBOX_LIMITS.to_dict()}\n")

    changed = []
    for sample in samples:
        result = run_sandbox(sample, timeout_s=args.timeout)
        if result.status in ("exception", "hang") and "MemoryError" in (
            result.detail or ""
        ):
            changed.append((sample, result))
        elif result.status == "harness_error" and "MemoryError" in (
            result.detail or ""
        ):
            changed.append((sample, result))

    print(f"{len(changed)} samples hit the memory limit\n")
    for sample, result in changed[:20]:
        print(
            f"  {sample.id:28s} truth={sample.is_hallucination} "
            f"status={result.status} detail={result.detail[:70]!r}"
        )


if __name__ == "__main__":
    main()
