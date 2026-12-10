"""Tests for the syntax gate.

The gate convicts exactly one thing -- a candidate that does not parse
-- so these tests pin down both that it convicts and, more importantly,
that it stays silent on everything else.  A gate that widened to
"looks wrong" would be the static analyzer again, with its measured
false positives.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.syntax_gate import RULE_SYNTAX_ERROR, analyze_syntax  # noqa: E402


class TestConviction:
    def test_unparseable_code_is_decisive(self):
        result = analyze_syntax("def broken(:\n    pass\n")
        assert result.decisive
        assert result.rules == [RULE_SYNTAX_ERROR]

    def test_the_line_is_reported(self):
        result = analyze_syntax("x = 1\ny = (2\nz = 3\n")
        assert result.decisive
        assert result.line is not None

    def test_a_null_byte_is_decisive(self):
        result = analyze_syntax("x = 1\x00\n")
        assert result.decisive

    def test_a_bare_return_at_top_level_is_not_convicted_here(self):
        # ``ast.parse`` accepts it; the error only appears at compile
        # time (``'return' outside function``), which the batch runner
        # reports as an exception.  Pinned so the gate's scope is clear.
        result = analyze_syntax("return 1\n")
        assert not result.decisive


class TestAbstention:
    def test_valid_code_abstains(self):
        result = analyze_syntax("print(sum(map(int, input().split())))\n")
        assert not result.decisive
        assert result.rules == []

    def test_a_missing_runtime_import_still_abstains(self):
        # The code parses fine; the module is missing at run time, which
        # is the environment tier's job, not this one's.
        result = analyze_syntax("import definitely_not_a_real_module_xyz\n")
        assert not result.decisive

    def test_a_wrong_formula_still_abstains(self):
        result = analyze_syntax("print(1 / 0)\n")
        assert not result.decisive

    def test_empty_code_abstains(self):
        result = analyze_syntax("")
        assert not result.decisive


class TestResultShape:
    def test_elapsed_is_recorded(self):
        result = analyze_syntax("x = 1\n")
        assert result.elapsed_ms >= 0.0
