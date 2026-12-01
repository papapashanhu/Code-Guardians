"""Tests for the sandbox budget frontier.

The frontier is the study's budget axis: given that only a fraction of
the samples may be executed, which ones should be picked?

Two properties matter and are checked here:

* the replay must agree with the real cascade -- a budget of 100% has to
  reproduce the cascade's own verdicts, otherwise the curve is fiction;
* a sample the static stage proved wrong must be convicted without
  consuming any budget, because that is what the real cascade does.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.run_budget_frontier import (  # noqa: E402
    _scores,
    replay,
)
from src.cascade import run_cascade  # noqa: E402
from src.data_utils import load_golden  # noqa: E402
from src.static_analyzer import DECISIVE_FLOOR  # noqa: E402


def _record(sample, sandbox_predicted: bool) -> dict:
    return {
        "id": sample.id,
        "y_true": sample.is_hallucination,
        "halu_type": sample.halu_type or "correct",
        "risk": 0.0,
        "rules": [],
        "decisive_score": 0.0,
        "sandbox_predicted": sandbox_predicted,
        "sandbox_inconclusive": False,
        "sandbox_ms": 1.0,
        "has_oracle": True,
    }


def test_zero_budget_still_convicts_decisive_samples() -> None:
    """A decisive finding is free: it costs no sandbox time.

    If a zero budget reported "nothing found", the frontier would make
    the cascade look far worse than it is, because the real cascade
    convicts these samples without ever running them.
    """
    samples = load_golden()
    records = []
    for sample in samples:
        decisive = 0.0
        if sample.id == "naming_undefined":
            decisive = 0.95
        records.append(
            {
                **_record(sample, False),
                "decisive_score": decisive,
            }
        )

    row = replay(records, 0.0)
    assert row["sandbox_rate"] == 0.0
    # The naming sample is a hallucination and is convicted for free.
    assert row["tp"] >= 1
    assert row["convicted_for_free"] >= 1


def test_full_budget_reproduces_the_cascade() -> None:
    """At a full budget the frontier must agree with the real cascade.

    This is the check that keeps the replay honest: the curve is computed
    offline, so nothing stops it from drifting away from the policy it
    claims to describe.
    """
    samples = load_golden()
    records = []
    for sample in samples:
        cascade = run_cascade(sample, timeout_s=2.0)
        records.append(
            {
                **_record(sample, cascade.predicted),
                "decisive_score": 1.0 if cascade.decision == "static_decisive" else 0.0,
            }
        )

    row = replay(records, 1.0)
    baseline = _scores(records, {record["id"] for record in records})

    assert row["tp"] == baseline["tp"]
    assert row["fp"] == baseline["fp"]
    assert row["fn"] == baseline["fn"]
    assert row["tn"] == baseline["tn"]


def test_budget_orders_samples_by_risk() -> None:
    """A larger budget may only add executions, never remove them.

    The frontier has to be monotone in the budget: giving the cascade
    more room can only help it find more errors.
    """
    records = [
        {**_record(_fake(True), True), "id": "a", "risk": 0.9},
        {**_record(_fake(False), False), "id": "b", "risk": 0.1},
        {**_record(_fake(True), True), "id": "c", "risk": 0.5},
        {**_record(_fake(False), False), "id": "d", "risk": 0.2},
    ]

    small = replay(records, 0.25)
    large = replay(records, 1.0)

    assert small["sandbox_rate"] <= large["sandbox_rate"]
    assert small["tp"] <= large["tp"]
    # The most suspicious sample is executed first.
    assert small["tp"] == 1


def _fake(is_hallucination: bool):
    from src.schema import Sample

    return Sample(
        id="x",
        code="pass",
        is_hallucination=is_hallucination,
        halu_type=None,
        mode="stdio",
    )
