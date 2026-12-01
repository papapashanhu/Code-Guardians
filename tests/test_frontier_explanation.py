"""Tests for the budget-frontier explanation.

The study's central claim is not just that the cascade beats the
pure-dynamic baseline -- it is *why* the frontier looks the way it does.
The claim is that the frontier's shape is set by how much of the error
the static stage can see.

These tests check the machinery that supports the claim:

* the split must separate the samples the static stage can see from the
  ones it cannot;
* the visible half must need a smaller budget than the blind half --
  the prediction the experiment is about;
* the explanation script must agree with the frontier files it reads.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.test_frontier_explanation import split_samples  # noqa: E402
from src.data_utils import PROCESSED_DIR, load_jsonl  # noqa: E402


def _dataset(name: str):
    path = PROCESSED_DIR / name
    if not path.exists():
        return []
    return load_jsonl(path)


def test_split_separates_visible_from_blind() -> None:
    """Every hallucination lands in exactly one half.

    A hallucination the static stage cannot see is the thing the whole
    explanation is about, so the split has to be exhaustive and disjoint.
    """
    for name in ("preexp_verified.jsonl", "realllm_labeled.jsonl"):
        samples = _dataset(name)
        if not samples:
            continue
        visible, blind = split_samples(samples)

        visible_ids = {sample.id for sample in visible}
        blind_ids = {sample.id for sample in blind}
        assert not (visible_ids & blind_ids), f"{name}: a sample is in both halves"
        assert visible_ids | blind_ids == {s.id for s in samples}, (
            f"{name}: the split lost samples"
        )

        for half in (visible, blind):
            for sample in half:
                if sample.is_hallucination:
                    assert sample.id in visible_ids or sample.id in blind_ids


def test_visible_half_needs_less_budget_than_the_blind_half() -> None:
    """The prediction the experiment makes.

    The visible half has errors the static stage can rank, so a small
    budget already finds them.  The blind half has errors that look
    exactly like correct code, so the cascade has to execute everything
    to find them.
    """
    path = ROOT / "results" / "frontier_split_test.json"
    if not path.exists():
        return
    payload = json.loads(path.read_text(encoding="utf-8"))
    halves = payload.get("halves", {})
    if "visible" not in halves or "blind" not in halves:
        return

    visible = halves["visible"].get("budget_to_match")
    blind = halves["blind"].get("budget_to_match")
    assert visible is not None and blind is not None
    assert visible < blind, (
        f"the visible half needs {visible} but the blind half needs {blind}; "
        "the frontier shape is not explained by static visibility"
    )


def test_real_llm_visible_half_needs_less_budget() -> None:
    """The same prediction, on real model output.

    This is the half that matters: the injected set's defects were
    chosen to be statically visible in the first place.
    """
    path = ROOT / "results" / "frontier_split_test_realllm.json"
    if not path.exists():
        return
    payload = json.loads(path.read_text(encoding="utf-8"))
    halves = payload.get("halves", {})
    if "visible" not in halves or "blind" not in halves:
        return

    visible = halves["visible"].get("budget_to_match")
    blind = halves["blind"].get("budget_to_match")
    assert visible is not None and blind is not None
    assert visible < blind, (
        f"the visible half needs {visible} but the blind half needs {blind}"
    )


def test_explanation_matches_the_frontier_files() -> None:
    """The explanation's numbers must come from the frontier files.

    The explanation is a separate artefact; if it drifts from the
    frontier it describes, it is describing something else.
    """
    path = ROOT / "results" / "frontier_explanation.json"
    if not path.exists():
        return
    payload = json.loads(path.read_text(encoding="utf-8"))

    for tag, stats in payload.items():
        frontier_path = ROOT / "results" / f"budget_frontier_{tag}.json"
        if not frontier_path.exists():
            continue
        frontier = json.loads(frontier_path.read_text(encoding="utf-8"))
        baseline = frontier["baseline"]
        match = baseline.get("min_budget_to_match")

        assert stats["baseline_f1"] == baseline["f1"]
        expected = match["sandbox_rate"] if match else None
        assert stats.get("budget_to_match") == expected
