"""Check that the budget frontier replay agrees with the real cascade.

The frontier in ``experiments/run_budget_frontier.py`` is a *replay*:
it records the sandbox verdict once and then re-derives the cascade's
behaviour for every budget from that record.  A replay is only worth
anything if it agrees with the code that actually runs, so this check
runs the real cascade on a sample of the data and compares the two.

Two things are compared:

* at a full budget the replay must produce the same F1 as the real
  cascade -- the replay is not allowed to be more optimistic than the
  implementation it stands for;
* at a zero budget the replay must convict exactly the samples the
  static stage proves wrong, and nothing else.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments.run_budget_frontier import collect, replay  # noqa: E402
from src.cascade import run_cascade  # noqa: E402
from src.data_utils import PROCESSED_DIR, load_jsonl  # noqa: E402
from src.metrics import binary_scores  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(PROCESSED_DIR / "realllm_labeled_test.jsonl"),
        help="用于对照的数据集",
    )
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--limit", type=int, default=300)
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))
    if args.limit:
        samples = samples[: args.limit]
    print(f"{len(samples)} samples from {args.dataset}")

    records = collect(samples, timeout_s=args.timeout, workers=args.workers)

    # The real cascade, run for real.
    y_true = []
    y_pred = []
    for sample in samples:
        result = run_cascade(sample, timeout_s=args.timeout)
        y_true.append(sample.is_hallucination)
        y_pred.append(result.predicted)
    real = binary_scores(y_true, y_pred)

    full = replay(records, 1.0)
    zero = replay(records, 0.0)

    print("\n=== full budget: replay vs the real cascade ===")
    print(
        f"  replay   precision={full['precision']:.4f} recall={full['recall']:.4f} "
        f"f1={full['f1']:.4f} tp={full['tp']} fp={full['fp']} fn={full['fn']}"
    )
    print(
        f"  real     precision={real['precision']:.4f} recall={real['recall']:.4f} "
        f"f1={real['f1']:.4f} tp={real['tp']:.0f} fp={real['fp']:.0f} fn={real['fn']:.0f}"
    )

    # The replay convicts the decisive samples for free and executes
    # everything else, so it can differ from the real cascade in the
    # sandbox rate but not in the verdict on any sample that both
    # actually executed.
    replayed = {row["id"]: row for row in records}
    mismatch = 0
    for sample, pred in zip(samples, y_pred):
        record = replayed[sample.id]
        if record["decisive_score"] >= 0.80:
            continue
        if record["sandbox_predicted"] != pred:
            mismatch += 1

    print("\n=== zero budget: only the statically proven samples are convicted ===")
    print(f"  convicted for free : {zero['convicted_for_free']}")
    print(f"  tp={zero['tp']} fp={zero['fp']} fn={zero['fn']}")
    print(f"  sandbox_rate={zero['sandbox_rate']:.4f}")

    ok = True
    if abs(full["f1"] - round(real["f1"], 4)) > 1e-6:
        print(f"FAIL: replay F1 {full['f1']:.4f} != real F1 {real['f1']:.4f}")
        ok = False
    if mismatch:
        print(f"FAIL: {mismatch} samples got a different verdict in the replay")
        ok = False
    if zero["fp"] != 0:
        print(f"FAIL: the zero budget convicted {zero['fp']} correct samples")
        ok = False
    if zero["sandbox_rate"] != 0.0:
        print(f"FAIL: the zero budget still ran the sandbox")
        ok = False

    if ok:
        print("\nOK: the frontier replay agrees with the real cascade")
    else:
        sys.exit(1)


if __name__ == "__main__":
    main()
