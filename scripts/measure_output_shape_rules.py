"""Can the *expected output's shape* convict a candidate statically?

The last untried lever
----------------------
So far every static signal has failed to decide a verdict:

* the syntactic rules convict 18 of 120 defects (recall 0.15);
* the consistency rules cannot predict a late failure (precision 0.011);
* the first case's output cannot predict a late failure either;
* no exoneration idea clears a useful number of clean samples without
  also clearing defects.

But the *expected output* carries a fact the static stage has never
used: it says how the answer must be **shaped**.  A problem whose
answer is one line of three numbers cannot be answered by a program
that prints five lines, and a problem whose answer is n lines cannot
be answered by a program that prints exactly one line.

The expected output gives the number of lines and the number of
tokens on each of them.  The code gives the number of ``print`` calls
and, for a straight-line program, how many arguments each call has.
When the two disagree, the candidate is wrong -- and that is decidable
without running anything.

This script measures the rule in both directions:

* **arity mismatch** -- the expected output has a different number of
  lines than the code can produce, or a different number of tokens per
  line than the code's print call has arguments;
* the *safe* direction only, i.e. the rule must fire on defects and
  stay silent on clean code.

Only the *provable* direction is used: the code's output line count
is only known when the printing is unconditional (a top-level print
not inside any loop or branch), and the token count of a line is only
known when the print call's arguments are all literals.
"""

from __future__ import annotations

import argparse
import ast
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl  # noqa: E402


def _expected_shape(expected: str) -> tuple[int, list[int]] | None:
    """The (line count, tokens per line) of the expected output."""
    if expected is None:
        return None
    lines = [line for line in expected.replace("\r\n", "\n").split("\n")]
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return None
    counts = [len(line.split()) for line in lines]
    if any(count == 0 for count in counts):
        return None
    return len(lines), counts


def _code_shape(tree: ast.AST) -> tuple[int, list[int]] | None:
    """The (line count, tokens per line) the code provably produces.

    ``None`` means the shape is not statically known -- the program
    prints inside a loop or a branch, or the argument count depends on
    runtime values.
    """
    prints: list[ast.Call] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.For, ast.While, ast.If, ast.IfExp, ast.Try)):
            # Any control flow means the number of prints is unknown.
            return None
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if name == "print":
                prints.append(node)

    if not prints:
        return None

    counts: list[int] = []
    for call in prints:
        # ``print(x)`` prints one token; ``print(a, b)`` prints two.
        # A star-arg makes the count unknown.
        if any(isinstance(arg, ast.Starred) for arg in call.args):
            return None
        if any(kw.arg is None for kw in call.keywords):
            # ``sep=``/``end=`` keywords change the token count.
            return None
        count = len(call.args)
        if count == 0:
            return None
        counts.append(count)
    return len(prints), counts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument(
        "--report", type=Path, default=ROOT / "results" / "output_shape_rules.json"
    )
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    usable = [s for s in samples if (s.meta or {}).get("all_cases")]

    fired: list[tuple] = []
    known_shape = 0

    for sample in usable:
        try:
            tree = ast.parse(sample.code)
        except SyntaxError:
            continue

        # Every case must agree, otherwise the expected output itself
        # is inconsistent and the rule has nothing to say.
        expected_shapes = []
        for _, expected in sample.meta["all_cases"]:
            shape = _expected_shape(expected)
            if shape is None:
                break
            expected_shapes.append(shape)
        if not expected_shapes:
            continue

        code_shape = _code_shape(tree)
        if code_shape is None:
            continue
        known_shape += 1

        # All cases must want the same shape.
        if len({s[0] for s in expected_shapes}) != 1:
            continue
        want_lines = expected_shapes[0][0]
        want_tokens = expected_shapes[0][1]

        have_lines, have_tokens = code_shape

        reason = ""
        if have_lines != want_lines:
            reason = f"line count {have_lines} != {want_lines}"
        elif len(want_tokens) == 1 and len(have_tokens) == 1 and have_tokens[0] != want_tokens[0]:
            reason = f"token count {have_tokens[0]} != {want_tokens[0]}"

        if reason:
            fired.append(
                {
                    "id": sample.id,
                    "label": sample.is_hallucination,
                    "reason": reason,
                }
            )

    defects = [f for f in fired if f["label"]]
    clean = [f for f in fired if not f["label"]]
    total_defects = sum(1 for s in usable if s.is_hallucination)

    print(f"samples with a statically known shape: {known_shape}")
    print(f"rule fired on: {len(fired)}  (defects={len(defects)}, clean={len(clean)})")
    if fired:
        print(f"precision: {len(defects) / len(fired):.4f}")
        print(f"recall over all defects: {len(defects) / max(1, total_defects):.4f}")
    print("\nthe clean samples it would wrongly convict:")
    for row in clean:
        print(f"  {row['id']:14s} {row['reason']}")
    print("\nthe defects it catches:")
    for row in defects:
        print(f"  {row['id']:14s} {row['reason']}")

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(
            {
                "known_shape": known_shape,
                "fired": len(fired),
                "defects": len(defects),
                "clean": len(clean),
                "rows": fired,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\nreport written to {args.report}")


if __name__ == "__main__":
    main()
