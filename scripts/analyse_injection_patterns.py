"""Find the injected defect by diffing a defective candidate against a clean sibling.

Why this is the lever
---------------------
The measurements so far are all negative: the routing tier cannot
predict a late failure, and no signal from the first case's output can
either.  So the static stage cannot decide *how much* execution to
spend -- but it might be able to decide *whether* execution is needed
at all, if the defects have a recognisable shape.

The defects in this dataset are not natural LLM mistakes: they are
**injected**.  Every defective sample records the injection type in
``task_halu_type`` (``structural_access``, ``data_compliance``,
``logic_deviation``, ...).  And the same task appears several times
with several candidates -- some defective, some clean.  The clean
candidate of the same task is very likely the *original* code the
defect was injected into.

Diffing the two therefore exposes the injection site directly.  If
the same edit appears across many samples, it can be written as a
static rule -- and a static rule that convicts defects without
executing anything is exactly what lowers the sandbox rate.

This script collects those diffs and reports the recurring shapes.
"""

from __future__ import annotations

import argparse
import collections
import difflib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl  # noqa: E402


def _normalise(code: str) -> list[str]:
    return [line.rstrip() for line in code.splitlines()]


def _diff_lines(bad: str, good: str) -> list[tuple[str, str]]:
    """The changed lines, as (removed_from_good, added_in_bad) pairs."""
    matcher = difflib.SequenceMatcher(
        a=_normalise(good), b=_normalise(bad), autojunk=False
    )
    changes: list[tuple[str, str]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        removed = " | ".join(_normalise(good)[i1:i2])
        added = " | ".join(_normalise(bad)[j1:j2])
        changes.append((removed, added))
    return changes


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument(
        "--report", type=Path, default=ROOT / "results" / "injection_patterns.json"
    )
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    usable = [s for s in samples if (s.meta or {}).get("all_cases")]

    by_task: dict[int, list] = collections.defaultdict(list)
    for sample in usable:
        by_task[sample.meta.get("task_id")].append(sample)

    pairs: list[dict] = []
    for task, group in by_task.items():
        defects = [s for s in group if s.is_hallucination]
        cleans = [s for s in group if not s.is_hallucination]
        if not defects or not cleans:
            continue
        for defect in defects:
            # The clean sibling with the most similar code is the best
            # guess at the original.
            best = max(cleans, key=lambda c: difflib.SequenceMatcher(
                a=_normalise(c.code), b=_normalise(defect.code), autojunk=False
            ).ratio())
            changes = _diff_lines(defect.code, best.code)
            pairs.append(
                {
                    "task": task,
                    "id": defect.id,
                    "type": defect.task_halu_type,
                    "clean_sibling": best.id,
                    "changes": changes,
                }
            )

    print(f"tasks with both a defect and a clean candidate: {len({p['task'] for p in pairs})}")
    print(f"defect/clean pairs compared: {len(pairs)}")

    print("\n=== change counts ===")
    counts = collections.Counter(len(p["changes"]) for p in pairs)
    for size, count in sorted(counts.items()):
        print(f"  {size} changed hunk(s): {count}")

    print("\n=== the recurring shapes, per injection type ===")
    by_type: dict[str, list[dict]] = collections.defaultdict(list)
    for pair in pairs:
        by_type[pair["type"] or "none"].append(pair)

    for kind, group in sorted(by_type.items(), key=lambda kv: -len(kv[1])):
        print(f"\n--- {kind}  ({len(group)} samples) ---")
        shape_counts = collections.Counter()
        for pair in group:
            for removed, added in pair["changes"]:
                shape_counts[(removed.strip(), added.strip())] += 1
        for (removed, added), count in shape_counts.most_common(8):
            removed = removed if len(removed) < 90 else removed[:87] + "..."
            added = added if len(added) < 90 else added[:87] + "..."
            print(f"  {count:4d}x  -{removed!r}")
            print(f"        +{added!r}")

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(pairs[:200], indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"\nreport written to {args.report}")


if __name__ == "__main__":
    main()
