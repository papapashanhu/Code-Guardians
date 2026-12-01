"""Guard the labelled datasets against missing execution hints.

The labeller and the experiment runner have to judge a candidate the
same way.  That is what the ``wrap_stdio`` hint in a sample's ``meta``
is for: the labeller applies the benchmark's stdio rewrite, so the runner
has to apply it too, or the two stages disagree about the same code.

A dataset that lacks the hint does not fail loudly -- it silently
produces false positives for every candidate whose code has a top-level
``return``.  That is how ``realllm_labeled_test.jsonl`` managed to
report 14 false positives on 120 samples while the full dataset was
clean.

So the hint is checked here, on every labelled dataset that is present.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.data_utils import PROCESSED_DIR, load_jsonl  # noqa: E402

#: The datasets that carry execution-labelled samples.  The injected set
#: is excluded: it was built with the harness in mind and does not use
#: the benchmark's stdio rewrite.
LABELLED_DATASETS = [
    "realllm_labeled.jsonl",
    "realllm_labeled_test.jsonl",
]


def test_labelled_datasets_ask_for_the_stdio_rewrite() -> None:
    """Every labelled sample must carry the ``wrap_stdio`` hint.

    Without it the sandbox runs the candidate as a plain script, which
    rejects the ``return`` inside a loop that models write all the time,
    and every such sample turns into a false positive.
    """
    for name in LABELLED_DATASETS:
        path = PROCESSED_DIR / name
        if not path.exists():
            continue
        samples = load_jsonl(path)
        assert samples, f"{name} is empty"
        missing = [
            sample.id
            for sample in samples
            if (sample.meta or {}).get("wrap_stdio") != "auto"
        ]
        assert not missing, (
            f"{name}: {len(missing)} samples have no 'wrap_stdio: auto' hint "
            f"(first: {missing[:5]}). Re-run scripts/patch_realllm_meta.py."
        )


def test_labelled_datasets_carry_the_test_cases() -> None:
    """The runner needs the task's test cases to judge a sample.

    ``all_cases`` lets the sandbox check every case of the task instead
    of only the first one, which is what the labeller did.
    """
    for name in LABELLED_DATASETS:
        path = PROCESSED_DIR / name
        if not path.exists():
            continue
        samples = load_jsonl(path)
        missing = [
            sample.id
            for sample in samples
            if not (sample.meta or {}).get("all_cases")
        ]
        assert not missing, (
            f"{name}: {len(missing)} samples carry no test cases "
            f"(first: {missing[:5]})."
        )
