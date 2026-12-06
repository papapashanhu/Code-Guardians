"""Build a dataset of **real** LLM-generated solutions from CodeHalu.

Why this script exists
----------------------
Everything measured so far used *injected* defects.  That is a weak
foundation for a claim about LLM hallucinations: an injected defect is
artificial, and -- worse -- the defects we chose are exactly the ones a
static analyser can spot.  The static stage therefore looked far better
than it would on real model output.

The CodeHalu benchmark already ships what we need.  Every task carries a
``solutions`` array holding the **reference** solution followed by **real
LLM-generated candidates** for that task, and every row carries the test
cases.  So the real-LLM dataset can be built without injecting anything:

1. take a task and one of its candidate solutions;
2. run it against the task's test cases;
3. derive the sample-level label from the outcome, using the benchmark's
   own exception-to-category table (``src/codehalu_labels.py``).

The result is a dataset whose labels come from the benchmark's own
evaluation semantics and whose defects are genuinely the ones a model
produced.

A candidate is judged against *every* test case of its task -- the same
rule the benchmark applies to reference solutions -- so a candidate that
only gets one case right does not count as correct.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.codehalu_labels import canonical_type  # noqa: E402
from src.data_utils import PROCESSED_DIR  # noqa: E402
from src.schema import Sample  # noqa: E402
from src.text_safety import clean_value, strip_invisible  # noqa: E402

BENCHMARKS = ROOT / "third_party" / "CodeHalu" / "benchmarks"


def parse_solutions(raw: object) -> list[str]:
    """Return the candidate solutions of a row as a list of code strings.

    Rows store ``solutions`` either as a JSON-encoded list of strings or
    (rarely) as one bare code string.

    The benchmark's model-written solutions occasionally contain invisible
    Unicode characters -- right-to-left marks inside date comments, for
    instance.  They are stripped here: they mean nothing to Python, but a
    single one of them makes every subsequent model request in the session
    fail with "Malformed bidi request payload" once the code is read into
    an agent conversation.
    """
    if isinstance(raw, list):
        return [strip_invisible(str(item)) for item in raw]
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("["):
            try:
                return [strip_invisible(str(item)) for item in json.loads(text)]
            except json.JSONDecodeError:
                pass
        return [strip_invisible(raw)]
    return []


def parse_input(raw: object) -> str:
    """Normalise the ``input`` field into the program text for stdin mode."""
    if raw is None:
        return ""
    if isinstance(raw, list):
        if not raw:
            return ""
        raw = raw[0]
    text = strip_invisible(str(raw))
    if not text.endswith("\n"):
        text += "\n"
    return text


def parse_expected(raw: object) -> str | None:
    """Normalise the ``output`` field into the expected stdout."""
    if raw is None:
        return None
    text = strip_invisible(str(raw))
    if not text:
        return None
    if not text.endswith("\n"):
        text += "\n"
    return text


def collect_rows() -> list[dict]:
    """Read every benchmark file into one flat list of rows.

    The benchmark's problem statements contain zero-width spaces, so the
    rows are cleaned on the way in; see ``src/text_safety.py``.
    """
    rows: list[dict] = []
    for path in sorted(BENCHMARKS.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            continue
        for row in data:
            row = clean_value(row)
            row["_source_file"] = path.name
            rows.append(row)
    return rows


def group_by_task(rows: list[dict]) -> dict[int, list[dict]]:
    """Group rows by task id, keeping one row per test case."""
    by_task: dict[int, list[dict]] = {}
    for row in rows:
        by_task.setdefault(row["task_id"], []).append(row)
    return by_task


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract real LLM-generated solutions from CodeHalu"
    )
    parser.add_argument(
        "--max-candidates",
        type=int,
        default=12,
        help="每个 task 最多取多少个候选解（按 solutions 顺序）",
    )
    parser.add_argument(
        "--max-tasks",
        type=int,
        default=0,
        help="最多处理多少个 task（0 = 不限）",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=PROCESSED_DIR / "realllm_candidates.jsonl",
        help="输出文件：候选解（未打标）",
    )
    args = parser.parse_args()

    rows = collect_rows()
    by_task = group_by_task(rows)
    print(f"rows: {len(rows)}, tasks: {len(by_task)}")

    samples: list[Sample] = []
    skipped = Counter()
    # Test cases, stored once per task and keyed by task id.
    task_cases: dict[int, list] = {}

    task_ids = sorted(by_task)
    if args.max_tasks:
        task_ids = task_ids[: args.max_tasks]

    for task_id in task_ids:
        task_rows = by_task[task_id]
        first = task_rows[0]

        solutions = parse_solutions(first.get("solutions"))
        if len(solutions) <= 1:
            # Only a reference solution and no model output.
            skipped["no_candidates"] += 1
            continue

        halu_type = canonical_type(first.get("halu_type"))
        fn_name = first.get("fn_name")
        mode = "call" if fn_name else "stdio"

        cases = []
        for row in task_rows:
            cases.append(
                [parse_input(row.get("input")), parse_expected(row.get("output"))]
            )
        task_cases[task_id] = cases

        # Index 0 is the reference solution; the rest are model output.
        for index, code in enumerate(solutions[1 : args.max_candidates + 1], start=1):
            if not code or not code.strip():
                continue
            samples.append(
                Sample(
                    id=f"t{task_id}_s{index}",
                    code=code,
                    is_hallucination=False,  # filled in by label_dataset.py
                    halu_type=None,  # filled in by label_dataset.py
                    mode=mode,
                    stdin=cases[0][0] if mode == "stdio" else None,
                    expected_stdout=cases[0][1] if mode == "stdio" else None,
                    fn_name=fn_name,
                    source="codehalu_realllm",
                    task_halu_type=halu_type,
                    label_source="pending",
                    meta={
                        "task_id": task_id,
                        "solution_index": index,
                        "source_file": first.get("_source_file"),
                    },
                )
            )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        for sample in samples:
            handle.write(json.dumps(sample.to_dict(), ensure_ascii=False) + "\n")

    # The test cases are stored once per task rather than once per
    # candidate: a task can have dozens of candidates and hundreds of test
    # cases, and repeating them would multiply the file size by the number
    # of candidates.
    cases_path = args.output.with_name(args.output.stem + "_cases.json")
    with cases_path.open("w", encoding="utf-8") as handle:
        json.dump({str(k): v for k, v in task_cases.items()}, handle, ensure_ascii=False)

    print(f"tasks: {len(task_ids)}, candidates written: {len(samples)}")
    print(f"skipped tasks: {dict(skipped)}")
    print(f"-> {args.output}")
    print(f"-> {cases_path}")


if __name__ == "__main__":
    main()
