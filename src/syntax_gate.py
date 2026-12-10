"""The syntax gate: a candidate that does not parse cannot be correct.

Why this tier exists
--------------------
The syntax tier (:mod:`src.static_analyzer`) is a large analyzer, and
its first act is to parse the candidate.  When the parse fails it
returns a decisive ``syntax_error`` finding -- but the whole analyzer
is a single unit, so the evaluation cannot attribute the conviction to
the parse: the sample is reported as convicted by "the static stage",
undifferentiated from a name-resolution or control-flow finding.

This tier isolates the one check that needs no analysis at all.  A
candidate that the interpreter cannot parse is wrong, always, whatever
the test cases say: there is no input for which unparseable code
produces the expected output.  It is a complete and sound proof of
incorrectness, and it costs one ``ast.parse``.

It convicts nothing else.  A successful parse is an abstention, even
for code that is certain to fail at run time -- an import of a module
that does not exist is the environment tier's job
(:mod:`src.env_resolve`), and a wrong formula is the sandbox's.
Keeping the rule this narrow is what makes the tier's precision 1.0
by construction rather than by measurement.
"""

from __future__ import annotations

import ast
import time
from dataclasses import dataclass, field
from typing import Optional

#: The rule name, shared with the analyzer's own syntax finding.
RULE_SYNTAX_ERROR = "syntax_error"


@dataclass
class SyntaxResult:
    """The outcome of the syntax gate."""

    decisive: bool = False
    line: Optional[int] = None
    message: str = ""
    elapsed_ms: float = 0.0
    rules: list[str] = field(default_factory=list)


def analyze_syntax(code: str) -> SyntaxResult:
    """Convince the candidate if it does not parse, abstain otherwise."""
    started = time.perf_counter()
    try:
        ast.parse(code)
    except SyntaxError as exc:
        line = exc.lineno
        where = f"第 {line} 行" if line else "未知行"
        return SyntaxResult(
            decisive=True,
            line=line,
            message=f"语法错误：{exc.msg}（{where}）",
            elapsed_ms=(time.perf_counter() - started) * 1000,
            rules=[RULE_SYNTAX_ERROR],
        )
    except (ValueError, MemoryError, RecursionError) as exc:
        # A null byte or an absurdly nested expression: the interpreter
        # cannot parse it either, so it is equally convictable.
        return SyntaxResult(
            decisive=True,
            line=None,
            message=f"无法解析：{exc}",
            elapsed_ms=(time.perf_counter() - started) * 1000,
            rules=[RULE_SYNTAX_ERROR],
        )
    return SyntaxResult(elapsed_ms=(time.perf_counter() - started) * 1000)
