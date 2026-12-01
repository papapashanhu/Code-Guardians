"""Check that the budget frontier is robust to its one arbitrary constant.

The risk score mixes a decisive score (0.90-1.00) with a routing score
(0.30-0.60), scaling the routing part down by a factor that was picked
to look reasonable.  A number picked to look reasonable is not
evidence, so the factor is swept over a wide range and the frontier's
movement is measured.

These tests check that the sweep really did cover the extremes, and
that the frontier did not move -- i.e. that the result does not depend
on the constant.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.run_budget_frontier import UNCERTAIN_WEIGHT  # noqa: E402

SWEEP_FILES = [
    "frontier_sensitivity_injected.json",
    "frontier_sensitivity.json",
]


def _load(name: str):
    path = ROOT / "results" / name
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def test_sweep_covers_the_extremes() -> None:
    """The sweep must include the two limiting cases.

    Weight 0 means the routing signal is ignored entirely; a large
    weight means it competes with a decisive finding.  A sweep that
    misses either end cannot claim robustness.
    """
    checked = 0
    for name in SWEEP_FILES:
        payload = _load(name)
        if payload is None:
            continue
        checked += 1
        weights = [row["uncertain_weight"] for row in payload["sweep"]]
        assert min(weights) == 0.0, f"{name}: the sweep does not include weight 0"
        assert max(weights) >= 2.0, f"{name}: the sweep does not include a large weight"
        assert UNCERTAIN_WEIGHT in weights, f"{name}: the sweep omits the default weight"
    assert checked, "no sensitivity result file found"


def test_frontier_does_not_move_with_the_weight() -> None:
    """The frontier must not depend on the weight's value.

    The routing signal only enters the risk score through this factor,
    so a factor picked by eye has to be shown not to matter.  It does
    not: every non-zero weight gives a bit-identical frontier.

    Turning the signal *off* is a different thing from choosing its
    weight, so weight 0 is allowed to differ -- and on the real-LLM
    set it does, because dropping the routing signal entirely loses a
    little recall in the low-budget region.  What must not happen is
    the frontier moving as the weight changes, and it does not.
    """
    checked = 0
    for name in SWEEP_FILES:
        payload = _load(name)
        if payload is None:
            continue
        checked += 1

        # Compare the frontier point by point across the sweep, skipping
        # the weight that turns the signal off.
        positive = [row for row in payload["sweep"] if row["uncertain_weight"] > 0]
        assert positive, f"{name}: no non-zero weight in the sweep"
        reference = positive[0]["frontier"]
        for row in positive:
            assert len(row["frontier"]) == len(reference), f"{name}: frontier length changed"
            for got, want in zip(row["frontier"], reference):
                assert got["sandbox_rate"] == want["sandbox_rate"], (
                    f"{name}: the sandbox rate moved at budget {want['budget']} "
                    f"(weight {row['uncertain_weight']})"
                )
                assert got["f1"] == want["f1"], (
                    f"{name}: the F1 moved at budget {want['budget']} "
                    f"(weight {row['uncertain_weight']})"
                )

        # And the budget that matches the baseline must not move either.
        budgets = {row["budget_to_match"] for row in positive}
        assert len(budgets) == 1, (
            f"{name}: the budget-to-match varies with the weight: {budgets}"
        )
    assert checked, "no sensitivity result file found"
