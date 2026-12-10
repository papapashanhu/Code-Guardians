"""Tests for the v3 cascade's tier order.

The one thing these tests pin down is precedence: the syntax gate runs
*before* the analyzer, because the analyzer parses too and returns on
failure.  With the opposite order the gate can never fire, which is
exactly what the first version did -- the 800-sample run reported zero
``syntax_decisive`` decisions and the tier was dead code.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.cascade_v3 import run_cascade_v3  # noqa: E402
from src.schema import Sample  # noqa: E402


def _sample(code: str, cases: list[tuple[str, str]] | None = None) -> Sample:
    cases = cases or [("1\n", "1\n")]
    return Sample(
        id="s1",
        code=code,
        is_hallucination=False,
        halu_type=None,
        mode="stdio",
        stdin=cases[0][0],
        expected_stdout=cases[0][1],
        meta={"all_cases": cases},
    )


def test_unparseable_code_is_convicted_by_the_syntax_gate():
    result = run_cascade_v3(_sample("def broken(:\n    pass\n"), timeout_s=1.0)
    assert result.predicted is True
    assert result.used_sandbox is False
    assert result.decision == "syntax_decisive"
    assert result.rules == "syntax_error"


def test_a_semantic_defect_is_still_the_analyzers():
    # Undefined name: parses fine, so the gate abstains and the
    # analyzer convicts.
    result = run_cascade_v3(_sample("print(undefined_name_xyz)\n"), timeout_s=1.0)
    assert result.predicted is True
    assert result.used_sandbox is False
    assert result.decision == "static_decisive"
    assert "undefined_name" in result.rules


def test_the_analyzer_still_convicts_semantic_defects():
    # ``[] [0]`` parses, so the gate abstains; the analyzer's structural
    # rule is the one that convicts.
    result = run_cascade_v3(
        _sample("def first(xs):\n    return [][0]\n"), timeout_s=1.0
    )
    assert result.used_sandbox is False
    assert result.decision == "static_decisive"
    assert "empty_list_index" in result.rules


def test_a_missing_module_is_convicted_statically():
    # The analyzer's module-availability rule also catches this, so the
    # tier that reports it is the analyzer, not the environment tier.
    # Either way it never reaches the sandbox.
    result = run_cascade_v3(
        _sample("import definitely_not_a_real_module_xyz\n"), timeout_s=1.0
    )
    assert result.used_sandbox is False
    assert result.decision in ("static_decisive", "env_decisive")


def test_correct_code_reaches_the_sandbox():
    result = run_cascade_v3(_sample("print(input())\n", [("1\n", "1\n")]), timeout_s=5.0)
    assert result.used_sandbox is True
    assert result.decision == "graded_sandbox"
    assert result.predicted is False
