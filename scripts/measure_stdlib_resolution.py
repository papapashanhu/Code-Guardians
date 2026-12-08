"""Can the *installed* standard library convict a candidate statically?

The lever the breakdown pointed at
---------------------------------
The 120 defects of the real-LLM set are not evenly distributed over
the injection categories:

    identification          63 defects  (56%)
    data_compliance         20
    structural_access       16
    logic_deviation         10
    ...

More than half of all defects are ``identification`` defects -- the
code was changed so that it *identifies* something wrongly: it
imports a name that does not exist, refers to a name that was
removed, or calls a function with the wrong meaning.

The static stage catches 13 of those 63 (``syntax_error`` 11,
``undefined_name`` 2) and misses 50.  The reason it misses them is
that its name resolution is *syntactic*: it knows which names a
module declares only if the module is imported in a way it can
follow.  It cannot know that ``fractions.gcd`` was removed in Python
3.9, or that ``numpy`` is not installed here, or that a name the code
uses comes from a star import it cannot see.

But the interpreter *does* know.  The installed standard library can
be inspected without running the candidate: ``importlib`` can say
whether a module exists, and a module's namespace says whether a name
exists.  Resolving the candidate's imports against the *real*
environment turns an "identification" defect from an invisible
runtime ``ImportError`` into a decidable static fact.

The rule measured here
----------------------
For every ``import X`` / ``from X import a, b`` in the candidate:

* if ``X`` is not installed -> decisive;
* if ``X`` is installed but ``a`` is not in its namespace -> decisive.

The risk of the rule is false positives, and they are real: a name
may come from a star import, from a conditional import, from a local
definition, or from a module whose namespace is patched at runtime.
So the rule is measured on both sides, and every exception is listed
rather than assumed away.
"""

from __future__ import annotations

import argparse
import ast
import collections
import importlib
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl  # noqa: E402

#: Standard library modules whose contents depend on the platform and
#: are therefore not inspected.
SKIP_MODULES = {
    "os",
    "sys",
    "time",
    "platform",
    "subprocess",
    "threading",
    "multiprocessing",
    "ctypes",
    "importlib",
    "sysconfig",
    "site",
    "zipimport",
    "codecs",
    "encodings",
    "locale",
    "signal",
    "errno",
    "stat",
    "posixpath",
    "ntpath",
    "genericpath",
    "pathlib",
    "abc",
    "collections",
    "typing",
    "warnings",
    "types",
    "functools",
    "itertools",
    "operator",
}


class _ImportCollector(ast.NodeVisitor):
    """The imports of a candidate, and the names it uses."""

    def __init__(self) -> None:
        self.module_imports: list[tuple[str, int]] = []
        self.from_imports: list[tuple[str, list[str], int]] = []
        self.star_modules: list[str] = []
        self.defined_names: set[str] = set()
        self.assigned_attrs: set[str] = set()

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.module_imports.append((alias.name, node.lineno))
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module is None:
            self.generic_visit(node)
            return
        if node.level:
            # A relative import cannot be resolved without knowing the
            # package the candidate would live in.
            self.generic_visit(node)
            return
        names = [a.name for a in node.names]
        if "*" in names:
            self.star_modules.append(node.module)
        else:
            self.from_imports.append((node.module, names, node.lineno))
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.defined_names.add(node.name)
        self.generic_visit(node)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.defined_names.add(node.name)
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            if isinstance(target, ast.Name):
                self.defined_names.add(target.id)
            elif isinstance(target, ast.Attribute):
                self.assigned_attrs.add(target.attr)
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Store):
            self.defined_names.add(node.id)
        self.generic_visit(node)


def _module_exists(name: str) -> bool | None:
    """Whether a module is installed.  ``None`` means "cannot tell"."""
    if name in sys.builtin_module_names:
        return True
    if name in SKIP_MODULES:
        return None
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError, ModuleNotFoundError, AttributeError):
        return False
    except Exception:
        return None
    if spec is None:
        return False
    return True


def _name_exists(module_name: str, name: str) -> bool | None:
    """Whether a module has a name.  ``None`` means "cannot tell"."""
    if module_name in SKIP_MODULES:
        return None
    try:
        module = importlib.import_module(module_name)
    except Exception:
        return None
    if hasattr(module, name):
        return True
    # A submodule counts as a name of its parent package.
    try:
        importlib.import_module(f"{module_name}.{name}")
    except Exception:
        return False
    return True


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument(
        "--report", type=Path, default=ROOT / "results" / "stdlib_resolution.json"
    )
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    usable = [s for s in samples if (s.meta or {}).get("all_cases")]

    fired: list[dict] = []
    undecidable = 0

    for sample in usable:
        try:
            tree = ast.parse(sample.code)
        except SyntaxError:
            continue

        collector = _ImportCollector()
        collector.visit(tree)

        reason = ""
        detail = ""

        for module_name, line in collector.module_imports:
            exists = _module_exists(module_name.split(".")[0])
            if exists is False:
                reason = f"module {module_name!r} is not installed"
                detail = f"{module_name} (line {line})"
                break
        if not reason:
            for module_name, names, line in collector.from_imports:
                for name in names:
                    if name in collector.defined_names:
                        continue
                    present = _name_exists(module_name, name)
                    if present is False:
                        reason = f"{module_name!r} has no name {name!r}"
                        detail = f"from {module_name} import {name} (line {line})"
                        break
                if reason:
                    break

        if reason:
            fired.append(
                {
                    "id": sample.id,
                    "label": sample.is_hallucination,
                    "reason": reason,
                    "detail": detail,
                    "type": sample.task_halu_type,
                }
            )

    defects = [f for f in fired if f["label"]]
    clean = [f for f in fired if not f["label"]]
    total_defects = sum(1 for s in usable if s.is_hallucination)

    print(f"rule fired on: {len(fired)}  (defects={len(defects)}, clean={len(clean)})")
    if fired:
        print(f"precision: {len(defects) / len(fired):.4f}")
        print(f"recall over all defects: {len(defects) / max(1, total_defects):.4f}")
    print(f"undecidable modules skipped: {undecidable}")

    print("\nthe clean samples it would wrongly convict:")
    for row in clean:
        print(f"  {row['id']:14s} {row['reason']}  [{row['detail']}]")

    print("\nthe defects it catches:")
    for row in defects:
        print(f"  {row['id']:14s} {row['reason']}  [{row['type']}]")

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(
            {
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
