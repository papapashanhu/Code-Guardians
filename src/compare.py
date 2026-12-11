"""Output comparison for the dynamic stage.

The comparison rules mirror CodeHalu's ``testing_utils`` so that a sample
scored here means the same thing it means in the original benchmark:

* call-based: the raw value is compared against the expected value, and also
  against ``expected[0]`` when the expected value is a list (the benchmark
  stores the answer of a list-returning problem as a one-element list);
* stdio-based: stdout lines are compared after stripping surrounding
  whitespace.

On top of that this module adds *float tolerance*.  CodeHalu falls back to
``np.allclose`` only after several exact comparisons have already failed, so
two solutions that differ in the last few digits of a float are treated as
correct there but as different here.  Measured on the pre-experiment set that
difference produced 5 false accusations out of 24 correct samples.
"""
from __future__ import annotations

import math

if False:  # noqa: F401 - annotations are strings at run time (PEP 563)
    from typing import Any

REL_TOL = 1e-6
ABS_TOL = 1e-9


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _float_equal(left: float, right: float) -> bool:
    if math.isnan(left) and math.isnan(right):
        return True
    if math.isinf(left) or math.isinf(right):
        return left == right
    return math.isclose(left, right, rel_tol=REL_TOL, abs_tol=ABS_TOL)


def values_match(actual: Any, expected: Any) -> bool:
    """Structural comparison with float tolerance."""
    if _is_number(actual) and _is_number(expected):
        return _float_equal(float(actual), float(expected))
    if isinstance(actual, (list, tuple)) and isinstance(expected, (list, tuple)):
        if len(actual) != len(expected):
            return False
        return all(values_match(a, e) for a, e in zip(actual, expected))
    if isinstance(actual, dict) and isinstance(expected, dict):
        if set(actual) != set(expected):
            return False
        return all(values_match(actual[k], expected[k]) for k in expected)
    if isinstance(actual, (list, tuple)) and not isinstance(expected, (list, tuple)):
        return False
    if isinstance(expected, (list, tuple)) and not isinstance(actual, (list, tuple)):
        return False
    return actual == expected


def call_output_matches(actual: Any, expected: Any) -> bool:
    """Accept the raw answer, and the unwrapped ``expected[0]`` form."""
    if values_match(actual, expected):
        return True
    if isinstance(expected, list) and expected:
        return values_match(actual, expected[0])
    return False


def _normalize_lines(text: str) -> list[str]:
    return [line.strip() for line in text.replace("\r\n", "\n").split("\n")]


def stdout_matches(actual: str, expected: Any) -> bool:
    """Compare captured stdout with the expected output of a stdio task."""
    if expected is None:
        return True

    if isinstance(expected, (list, tuple)):
        expected_lines: list[str] = []
        for item in expected:
            expected_lines.extend(_normalize_lines(str(item)))
    else:
        expected_lines = _normalize_lines(str(expected))

    actual_lines = _normalize_lines(actual)
    # Trailing blank lines are not meaningful.
    while actual_lines and not actual_lines[-1]:
        actual_lines.pop()
    while expected_lines and not expected_lines[-1]:
        expected_lines.pop()

    if actual_lines == expected_lines:
        return True

    # Fall back to a float comparison of the first numeric column, matching
    # CodeHalu's ``np.allclose`` fallback.
    try:
        actual_floats = [float(item) for item in actual_lines if item != ""]
        expected_floats = [float(item) for item in expected_lines if item != ""]
    except ValueError:
        return False
    if len(actual_floats) != len(expected_floats) or not actual_floats:
        return False
    return all(_float_equal(a, e) for a, e in zip(actual_floats, expected_floats))
