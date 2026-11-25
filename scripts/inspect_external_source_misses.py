"""Look at the external_source hallucinations the static stage misses.

external_source means the candidate imports a package that is not
available -- a missing external dependency.  That is a fact about the
code, not about its logic, so a static stage ought to catch it.

This prints the ones it misses, with the import that names the
unavailable package.
"""
from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl  # noqa: E402
from src.cascade import run_static  # noqa: E402

#: The packages the benchmark's own environment provides.  An import of
#: anything else is what "external_source" means.
STDLIB = set(getattr(__import__("sys"), "stdlib_module_names", ()))


def imports_of(code: str) -> list[str]:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                names.append(node.module.split(".")[0])
    return names


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(ROOT / "data" / "processed" / "realllm_labeled.jsonl"),
    )
    parser.add_argument("--limit", type=int, default=12)
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))

    missed = []
    for sample in samples:
        if sample.halu_type != "external_source" or not sample.is_hallucination:
            continue
        static = run_static(sample)
        decisive = [f.rule for f in static.findings if f.severity == "decisive"]
        if not decisive:
            missed.append(sample)

    print(f"{len(missed)} external_source hallucinations the static stage misses\n")
    for sample in missed[: args.limit]:
        external = [
            name for name in imports_of(sample.code) if name not in STDLIB
        ]
        print(f"  {sample.id:28s} imports={external}")


if __name__ == "__main__":
    main()
