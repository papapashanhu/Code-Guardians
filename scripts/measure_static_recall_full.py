"""The static layer's recall on the whole labelled dataset, not a subset.

The 800-sample subset gave static recall 0.15 (analyzer) and 0.20 (with
the environment tier).  Those numbers decide how much of the benchmark
the static stage can ever hand back without executing, so they should
not rest on one subset.

This streams the full labelled file (390 MB, thousands of samples), so
memory stays flat, and counts for every sample:

* whether the syntax gate convicts it;
* whether the analyzer convicts it (and with which rules);
* whether the environment tier convicts it;
* the union of the three.

The output is recall per layer over all defects, precision over the
samples any layer convicts, and the recall broken down by task type --
the same breakdown the HANDOVER quotes for the subset, so the two can
be compared directly.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.cascade_v3 import DECISIVE_THRESHOLD  # noqa: E402
from src.env_resolve import analyze_environment  # noqa: E402
from src.static_analyzer import analyze_code  # noqa: E402
from src.syntax_gate import analyze_syntax  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--input",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_labeled.jsonl",
    )
    parser.add_argument("--limit", type=int, default=0, help="0 = every sample")
    args = parser.parse_args()

    defects = 0
    correct = 0
    convicts = collections.Counter()
    by_layer = collections.Counter()
    rules = collections.Counter()
    per_type: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])

    with args.input.open(encoding="utf-8") as handle:
        for index, line in enumerate(handle):
            if args.limit and index >= args.limit:
                break
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            code = record["code"]
            is_defect = bool(record["is_hallucination"])
            task_type = record.get("task_halu_type") or "unknown"
            if is_defect:
                defects += 1
                per_type[task_type][0] += 1
            else:
                correct += 1

            gate = analyze_syntax(code).decisive
            static = analyze_code(code)
            analyzer = static.decisive_score >= DECISIVE_THRESHOLD
            env = analyze_environment(code).decisive
            union = gate or analyzer or env

            if gate:
                by_layer["syntax_gate"] += 1
            if analyzer:
                by_layer["analyzer"] += 1
                rules.update(
                    f.rule for f in static.findings if f.severity == "decisive"
                )
            if env:
                by_layer["environment"] += 1
            if union:
                convicts["defect" if is_defect else "clean"] += 1
            if is_defect and union:
                per_type[task_type][1] += 1

            if (index + 1) % 5000 == 0:
                print(f"  {index + 1} samples ...", flush=True)

    total = defects + correct
    print(f"\nsamples: {total}  defects: {defects}  correct: {correct}")
    print(f"convicted: defects {convicts['defect']}  clean {convicts['clean']}")
    if convicts["defect"] + convicts["clean"]:
        print(
            "precision: "
            f"{convicts['defect'] / (convicts['defect'] + convicts['clean']):.4f}"
        )
    print(f"recall (union): {convicts['defect'] / max(1, defects):.4f}")
    print(f"per layer: {dict(by_layer)}")
    print("\ntop rules:")
    for rule, count in rules.most_common(10):
        print(f"  {rule:24s} {count}")
    print("\nrecall by task type (caught / defects):")
    for task_type, (n, caught) in sorted(per_type.items(), key=lambda kv: -kv[1][0]):
        print(f"  {task_type:34s} {caught:4d}/{n:<4d} {caught / max(1, n):.4f}")


if __name__ == "__main__":
    main()
