"""Tests for the invisible/bidi control character hygiene.

Why these tests exist
---------------------
The model backend rejects any request whose payload contains bidirectional
control characters ("Malformed bidi request payload"), and once such a
character enters a conversation, every later turn of that chat fails.

The upstream CodeHalu benchmark really does carry these characters: zero-width
spaces in problem statements and right-to-left marks inside the date comments
of some model-written solutions.  These tests pin down that they are removed
on the way into a dataset, and that ordinary non-ASCII text is preserved.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.text_safety import (
    BIDI_CONTROLS,
    clean_value,
    find_invisible,
    has_invisible,
    strip_invisible,
)

ROOT = Path(__file__).resolve().parents[1]

# The exact shape found in the benchmark: an Arabic-digit date in a docstring
# with a right-to-left mark between the components.
RLM_DATE = "Created on ٢٧\u200f/١١\u200f/٢٠١٤"

# Zero-width space inside a problem statement.
ZWSP_QUESTION = "some values of a_i \u200b\u200bmay be unknown"


def test_strips_right_to_left_mark():
    cleaned = strip_invisible(RLM_DATE)
    assert "\u200f" not in cleaned
    # The visible text is untouched.
    assert "Created on ٢٧/١١/٢٠١٤" in cleaned


def test_strips_zero_width_space():
    cleaned = strip_invisible(ZWSP_QUESTION)
    assert "\u200b" not in cleaned
    assert "some values of a_i may be unknown" in cleaned


@pytest.mark.parametrize("cp", sorted(BIDI_CONTROLS))
def test_strips_every_bidi_control(cp):
    text = f"before{chr(cp)}after"
    assert chr(cp) not in strip_invisible(text)


def test_strips_invisible_format_characters():
    for cp in (0x200B, 0x200C, 0x200D, 0xFEFF):
        text = f"x{chr(cp)}y"
        assert chr(cp) not in strip_invisible(text)


def test_keeps_ordinary_non_ascii():
    # Arabic digits, Greek letters and CJK are legitimate content.
    text = "٢٧Created αβ 中文"
    assert strip_invisible(text) == text


def test_keeps_newlines_and_tabs():
    text = "def f():\n\treturn 1\r\n"
    assert strip_invisible(text) == text


def test_find_invisible_reports_names():
    hits = find_invisible(RLM_DATE)
    assert hits
    assert all(cp == 0x200F for cp, _ in hits)
    assert all("RIGHT-TO-LEFT" in name for _, name in hits)


def test_has_invisible():
    assert has_invisible(RLM_DATE)
    assert not has_invisible("plain ascii")
    assert not has_invisible("plain ünïcode text")


def test_clean_value_walks_nested_structures():
    payload = {
        "code": RLM_DATE,
        "meta": {"stdin": ZWSP_QUESTION, "cases": [[RLM_DATE, "ok"]]},
        "n": 3,
        "flag": True,
    }
    cleaned = clean_value(payload)
    assert "\u200f" not in json.dumps(cleaned, ensure_ascii=False)
    assert "\u200b" not in json.dumps(cleaned, ensure_ascii=False)
    # Non-string values are passed through untouched.
    assert cleaned["n"] == 3
    assert cleaned["flag"] is True


def test_benchmark_file_contains_the_offending_characters():
    """Guard the premise: the upstream benchmark really does contain them.

    If a future benchmark version drops these characters, this test starts
    failing and the scrubbing can be revisited -- but until then the
    scrubbing is what keeps the pipeline loadable.

    Only a count is reported, never the content: printing the offending
    text would copy the control characters into the conversation.
    """
    bench = ROOT / "third_party" / "CodeHalu" / "benchmarks"
    if not bench.is_dir():
        pytest.skip("benchmark data not present")

    found = 0
    for path in sorted(bench.glob("*.json")):
        raw = path.read_text(encoding="utf-8")
        found += raw.count("\u200b") + raw.count("\u200f")
    assert found > 0, "benchmark no longer contains control characters"


def test_real_dataset_is_clean():
    """The built dataset must not carry any control characters.

    The check reads the raw line rather than a re-serialised copy: a
    failed assertion would otherwise print the offending code -- including
    the control characters -- straight into the conversation, which is
    exactly what poisons the request payload in the first place.
    """
    targets = set(BIDI_CONTROLS) | {0x200B, 0x200C, 0x200D, 0xFEFF}

    for name in ("realllm_labeled.jsonl", "realllm_candidates.jsonl"):
        path = ROOT / "data" / "processed" / name
        if not path.is_file():
            continue
        with path.open("r", encoding="utf-8") as handle:
            for lineno, line in enumerate(handle, 1):
                offenders = sorted({ord(ch) for ch in line if ord(ch) in targets})
                assert not offenders, (
                    f"{name} line {lineno} still contains control "
                    f"characters U+{offenders[0]:04X}"
                )
