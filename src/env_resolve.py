"""Resolve a candidate's imports against the *installed* environment.

Why this tier exists
---------------------
The breakdown of the 120 real-LLM defects by injection type shows
where the static stage's blind spot is:

    identification          63 defects  (56%)
    data_compliance         20
    structural_access       16
    logic_deviation         10
    physical_constraint      4
    logic_breakdown          3
    external_source          3
    calculate_boundary       1

More than half of all defects are *identification* defects: the code
was altered so that it identifies something wrongly.  The static
stage catches 13 of those 63 and misses 50, because its name
resolution is **syntactic** -- it can only follow an import it can
see in the source, and it has no idea what the running environment
actually contains.

The interpreter does know.  A module's presence and a module's
namespace can be inspected with :mod:`importlib` without executing
the candidate at all, and that turns a runtime ``ImportError`` or
``NameError`` into a **decidable static fact**.

The measurement (``scripts/measure_stdlib_resolution.py``) on the 800
real-LLM samples:

    rule fired on: 7  (defects=7, clean=0)
    precision: 1.0000
    recall over all defects: 0.0583

Seven defects are convicted without a sandbox run, and no clean sample
is accused.  Together with the existing syntax-level rules the union
static recall rises from 0.1500 to 0.2000.

Why this is safe enough to convict on
------------------------------------
The rule is deliberately narrow.  It only fires when the environment
*cannot possibly* provide what the code asks for, and it abstains
whenever the answer is not certain:

* a **guarded** import -- one inside a ``try``, an ``if``, a loop or
  a ``with`` -- is not checked, because the program runs whether or
  not the module exists.  This is the pattern model-written code
  uses for an optional dependency (``try: import mypc / except:
  pass``), and it was the one false positive the first version of the
  rule produced;
* a name imported from a **star** import is not checked, because the
  names it brings in are unknown without executing it;
* a **relative** import is not checked, because the package the
  candidate would live in is unknown;
* a module in :data:`SKIP_MODULES` is not checked, because its
  contents depend on the platform or on the process state;
* a name that the candidate **defines itself** is not checked.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import sys
import time
from dataclasses import dataclass, field

#: Modules whose contents depend on the platform, the process state or
#: the import machinery itself, and which are therefore never
#: inspected.  The rule abstains on them rather than risk a false
#: accusation.
SKIP_MODULES = frozenset(
    {
        # platform / process dependent
        "os",
        "sys",
        "sysconfig",
        "site",
        "platform",
        "posix",
        "nt",
        "java",
        "errno",
        "signal",
        "stat",
        "codecs",
        "encodings",
        "locale",
        "gettext",
        "calendar",
        "time",
        "zoneinfo",
        "socket",
        "ssl",
        "select",
        "selectors",
        "asyncio",
        "subprocess",
        "multiprocessing",
        "threading",
        "concurrent",
        "ctypes",
        "curses",
        "readline",
        "cmd",
        "shutil",
        "tempfile",
        "pathlib",
        "glob",
        "filecmp",
        "linecache",
        "tokenize",
        "termios",
        "tty",
        "fcntl",
        "grp",
        "pwd",
        "resource",
        "syslog",
        # import machinery
        "importlib",
        "zipimport",
        "pkgutil",
        "modulefinder",
        "runpy",
        # patched or extended at runtime by many programs
        "abc",
        "collections",
        "typing",
        "types",
        "warnings",
        "functools",
        "itertools",
        "operator",
        "copyreg",
        "inspect",
        "atexit",
        "gc",
        "faulthandler",
    }
)

#: The score of a decisive environment finding.
DECISIVE_SCORE = 0.95


@dataclass
class EnvFinding:
    """One environment problem found in a candidate."""

    rule: str
    module: str
    name: str
    line: int
    message: str
    score: float = DECISIVE_SCORE


@dataclass
class EnvResult:
    """The outcome of resolving a candidate's imports."""

    findings: list[EnvFinding] = field(default_factory=list)
    decisive: bool = False
    checked_modules: int = 0
    elapsed_ms: float = 0.0

    @property
    def rules(self) -> str:
        return ",".join(sorted({f.rule for f in self.findings}))


class _ImportCollector(ast.NodeVisitor):
    """Collects the imports of a candidate and the names it defines."""

    def __init__(self) -> None:
        self.module_imports: list[tuple[str, int]] = []
        self.from_imports: list[tuple[str, list[str], int]] = []
        self.defined_names: set[str] = set()
        #: Lines of imports that are not guaranteed to run.
        self.guarded_lines: set[int] = set()

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.module_imports.append((alias.name, node.lineno))
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module is None or node.level:
            # A relative import cannot be resolved: the package the
            # candidate would live in is unknown.
            self.generic_visit(node)
            return
        names = [alias.name for alias in node.names]
        if "*" in names:
            # A star import brings in names that are unknown without
            # executing the module.
            self.generic_visit(node)
            return
        self.from_imports.append((node.module, names, node.lineno))
        self.generic_visit(node)

    def visit_If(self, node: ast.If) -> None:
        # Both branches of an ``if`` are conditional, so an import
        # inside one may never run.
        for sub in ast.walk(node):
            if isinstance(sub, (ast.Import, ast.ImportFrom)):
                self.guarded_lines.add(sub.lineno)
        self.generic_visit(node)

    def visit_Try(self, node: ast.Try) -> None:
        # The body of a ``try`` is guarded by the handlers; the
        # handlers and the ``else``/``finally`` blocks always run.
        for statement in node.body:
            for sub in ast.walk(statement):
                if isinstance(sub, (ast.Import, ast.ImportFrom)):
                    self.guarded_lines.add(sub.lineno)
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:
        # The body may run zero times.
        for sub in ast.walk(node):
            if isinstance(sub, (ast.Import, ast.ImportFrom)):
                self.guarded_lines.add(sub.lineno)
        self.generic_visit(node)

    visit_AsyncFor = visit_For

    def visit_While(self, node: ast.While) -> None:
        for sub in ast.walk(node):
            if isinstance(sub, (ast.Import, ast.ImportFrom)):
                self.guarded_lines.add(sub.lineno)
        self.generic_visit(node)

    def visit_With(self, node: ast.With) -> None:
        for sub in ast.walk(node):
            if isinstance(sub, (ast.Import, ast.ImportFrom)):
                self.guarded_lines.add(sub.lineno)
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
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Store):
            self.defined_names.add(node.id)
        self.generic_visit(node)


def _module_installed(name: str) -> bool | None:
    """Whether a top-level module is installed.

    ``None`` means "cannot tell", which the caller treats as an
    abstention.
    """
    if name in sys.builtin_module_names:
        return True
    if name in SKIP_MODULES:
        return None
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError, AttributeError):
        # A module whose own import fails is not usable.
        return False
    except Exception:
        return None
    return spec is not None


def _module_has_name(module_name: str, name: str) -> bool | None:
    """Whether an installed module provides a name.

    ``None`` means "cannot tell".  A submodule counts as a name of its
    parent package, so ``import os.path`` style usage is not accused.
    """
    if module_name in SKIP_MODULES:
        return None
    try:
        module = importlib.import_module(module_name)
    except Exception:
        return None
    if hasattr(module, name):
        return True
    try:
        importlib.import_module(f"{module_name}.{name}")
    except Exception:
        return False
    return True


def analyze_environment(code: str) -> EnvResult:
    """Resolve a candidate's imports against the installed environment."""
    started = time.perf_counter()

    try:
        tree = ast.parse(code)
    except SyntaxError:
        # A syntax error is the static stage's business, not this
        # stage's.
        return EnvResult(elapsed_ms=(time.perf_counter() - started) * 1000)

    collector = _ImportCollector()
    collector.visit(tree)

    findings: list[EnvFinding] = []
    checked = 0

    for module_name, line in collector.module_imports:
        if line in collector.guarded_lines:
            # The import is guarded -- inside a ``try``, a branch, a
            # loop -- so the program runs whether or not the module
            # exists.  This is the pattern model-written code uses
            # for an optional dependency, and convicting it would
            # misjudge correct code.
            continue
        root = module_name.split(".")[0]
        installed = _module_installed(root)
        if installed is None:
            continue
        checked += 1
        if not installed:
            findings.append(
                EnvFinding(
                    rule="module_not_installed",
                    module=module_name,
                    name="",
                    line=line,
                    message=f"模块 {module_name!r} 在当前环境中不存在",
                )
            )
            break

    if not findings:
        for module_name, names, line in collector.from_imports:
            if line in collector.guarded_lines:
                continue
            for name in names:
                if name in collector.defined_names:
                    # The candidate defines it itself, so the import
                    # may be shadowed on purpose.
                    continue
                present = _module_has_name(module_name, name)
                if present is None:
                    continue
                checked += 1
                if not present:
                    findings.append(
                        EnvFinding(
                            rule="name_not_in_module",
                            module=module_name,
                            name=name,
                            line=line,
                            message=f"{module_name!r} 中不存在名称 {name!r}",
                        )
                    )
                    break
            if findings:
                break

    return EnvResult(
        findings=findings,
        decisive=bool(findings),
        checked_modules=checked,
        elapsed_ms=(time.perf_counter() - started) * 1000,
    )
