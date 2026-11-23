"""Authoritative CodeHalu hallucination taxonomy and label derivation.

Why this module exists
----------------------
The CodeHalu benchmark JSON files carry a ``halu_type`` field, but it is a
**task-level** label: it says *"this task was designed to elicit a Logic
Deviation hallucination"*.  It is **not** a per-sample label saying whether a
particular solution is hallucinated.  The ``solutions`` array of every task
holds the **reference** (correct) solutions.

The benchmark's own evaluator (``third_party/CodeHalu/eval.py``) therefore
derives the sample-level label *at evaluation time* by executing the code and
mapping the raised exception to a hallucination category:

    programming_halus = {
        "Data_Compliance_Hallucination": {"TypeError": ..., "ValueError": ...},
        "Structural_Access_Hallucination": {"IndexError": ..., "KeyError": ...},
        ...
    }

This module ports that mapping verbatim (same exception names, same
categories) so the project labels samples the same way the benchmark does,
instead of relying on hand-written defect injection to define the taxonomy.

The mapping is intentionally kept in one place: ``scripts/prepare_data.py``
uses it to pick a defect that *actually raises the exception the benchmark
expects for that task category*, and ``scripts/label_dataset.py`` uses it to
label real code by execution.
"""
from __future__ import annotations

from typing import Optional

# ---------------------------------------------------------------------------
# Taxonomy
# ---------------------------------------------------------------------------

#: Canonical, snake_case hallucination categories used throughout this project.
CANONICAL_TYPES = (
    "identification",
    "external_source",
    "structural_access",
    "physical_constraint",
    "calculate_boundary",
    "data_compliance",
    "logic_deviation",
    "logic_breakdown",
)

#: The values CodeHalu stores in the ``halu_type`` field of every benchmark
#: row, mapped onto the canonical snake_case names.
BENCHMARK_TYPE_TO_CANONICAL: dict[str, str] = {
    "Identification Hallucination": "identification",
    "External Source Hallucination": "external_source",
    "Structural Access Hallucination": "structural_access",
    "Physical Constraint Hallucination": "physical_constraint",
    "Calculate Boundary Hallucination": "calculate_boundary",
    "Data Compliance Hallucination": "data_compliance",
    "Logic Deviation": "logic_deviation",
    "Logic Breakdown": "logic_breakdown",
}

#: The benchmark's official error-signature table, transcribed from
#: ``third_party/CodeHalu/eval.py`` (``programming_halus``).
#:
#: Key   = canonical hallucination category
#: Value = the exception names that the benchmark treats as evidence of that
#:         category.
ERROR_SIGNATURES: dict[str, tuple[str, ...]] = {
    "data_compliance": ("TypeError", "ValueError", "ZeroDivisionError"),
    "structural_access": ("IndexError", "KeyError"),
    "identification": ("NameError", "AttributeError", "UnboundLocalError"),
    "external_source": ("ImportError", "ModuleNotFoundError"),
    "physical_constraint": ("RecursionError", "MemoryError"),
    "calculate_boundary": ("OverflowError", "StopIteration"),
    "logic_deviation": ("Logic_Deviation",),
    "logic_breakdown": ("Logic_Breakdown",),
}

#: Reverse index: exception name -> canonical category.
EXCEPTION_TO_TYPE: dict[str, str] = {
    exc: category
    for category, exceptions in ERROR_SIGNATURES.items()
    for exc in exceptions
}

#: The exception raised by the benchmark's evaluator when a program runs to
#: completion but produces the wrong answer.
WRONG_LOGIC = "Logic_Deviation"


def canonical_type(raw: object) -> Optional[str]:
    """Normalise a benchmark ``halu_type`` value to a canonical name.

    Accepts the benchmark spelling (``"Logic Deviation"``), the canonical
    snake_case spelling (``"logic_deviation"``) and the benchmark's internal
    key spelling (``"Logic_Deviation"``).  Returns ``None`` when the value
    is unknown, so callers can report an unmapped type instead of silently
    guessing one.
    """
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if text in CANONICAL_TYPES:
        return text
    if text in BENCHMARK_TYPE_TO_CANONICAL:
        return BENCHMARK_TYPE_TO_CANONICAL[text]
    # "Logic_Deviation" / "Logic_Breakdown" style keys.
    underscored = text.replace(" ", "_").lower()
    if underscored in CANONICAL_TYPES:
        return underscored
    if text.replace("_", " ").title() in BENCHMARK_TYPE_TO_CANONICAL:
        return BENCHMARK_TYPE_TO_CANONICAL[text.replace("_", " ").title()]
    return None


def type_from_exception(exc_name: str | None) -> Optional[str]:
    """Map a raised exception name to a canonical hallucination category.

    This is the single place where the benchmark's ``programming_halus``
    table is interpreted.  Returns ``None`` for exceptions that carry no
    category meaning (e.g. ``AssertionError`` from our own harness, or a
    syntax error that is not one of the benchmark's signatures).
    """
    if not exc_name:
        return None
    return EXCEPTION_TO_TYPE.get(str(exc_name).strip())


def is_expected_exception(category: str | None, exc_name: str | None) -> bool:
    """Whether ``exc_name`` is the signature the benchmark expects for
    ``category``.

    Used when injecting a defect: an injected defect is only a faithful
    sample of ``category`` if it raises exactly the exception the benchmark
    associates with that category.  For the two logic categories the
    benchmark uses a synthetic ``Logic_Deviation`` / ``Logic_Breakdown``
    marker (the code simply produced a wrong answer), which is handled by
    the caller.
    """
    if not category or not exc_name:
        return False
    return str(exc_name).strip() in ERROR_SIGNATURES.get(category, ())
