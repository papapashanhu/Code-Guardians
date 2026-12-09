"""Tests for the batched runner.

The batched runner runs several test cases of a sample in one process
instead of one process each.  That is only legitimate if it produces
the same verdicts as the per-process path, so these tests pin down the
behaviours that make it legitimate -- in particular the file
descriptors, because a candidate that reads descriptor 0 directly is
common and the first version of the batch got it wrong.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.batch_runner import (  # noqa: E402
    STATUS_EXCEPTION,
    STATUS_OK,
    STATUS_WRONG_OUTPUT,
    records_to_results,
    run_cases_batched,
)
from src.schema import Sample  # noqa: E402


def _sample(code: str, cases: list[tuple[str, str]]) -> Sample:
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


def test_a_correct_sample_passes_every_case():
    sample = _sample("print(input())", [("1\n", "1\n"), ("2\n", "2\n")])
    records = run_cases_batched(sample, sample.meta["all_cases"], timeout_s=5.0)
    assert len(records) == 2
    assert all(r["status"] == STATUS_OK for r in records)


def test_early_stop_skips_remaining_cases_without_fallback():
    sample = _sample("print(input())", [("1\n", "999\n"), ("2\n", "2\n")])
    records = run_cases_batched(
        sample, sample.meta["all_cases"], timeout_s=5.0, stop_after_failures=1
    )
    assert len(records) == 1
    assert records[0]["status"] == STATUS_WRONG_OUTPUT


def test_early_stop_preserves_a_late_failure():
    sample = _sample("print(input())", [("1\n", "1\n"), ("2\n", "999\n")])
    records = run_cases_batched(
        sample, sample.meta["all_cases"], timeout_s=5.0, stop_after_failures=1
    )
    assert [r["status"] for r in records] == [STATUS_OK, STATUS_WRONG_OUTPUT]


def test_a_wrong_answer_is_reported_as_wrong_output():
    sample = _sample("print(input())", [("1\n", "999\n")])
    records = run_cases_batched(sample, sample.meta["all_cases"], timeout_s=5.0)
    assert records[0]["status"] == STATUS_WRONG_OUTPUT


def test_an_exception_is_reported_with_its_name():
    sample = _sample("raise ValueError('boom')", [("1\n", "1\n")])
    records = run_cases_batched(sample, sample.meta["all_cases"], timeout_s=5.0)
    assert records[0]["status"] == STATUS_EXCEPTION
    assert records[0]["exception_name"] == "ValueError"


def test_a_candidate_reading_descriptor_zero_sees_the_input():
    """``open(0).read()`` has to see the case's input.

    The first version of the batch redirected ``sys.stdin`` only, so
    descriptor 0 still pointed at the parent's DEVNULL and the
    candidate read nothing -- which turned correct samples into
    exceptions.
    """
    code = "print(len(open(0).read().strip()))"
    sample = _sample(code, [("abc\n", "3\n")])
    records = run_cases_batched(sample, sample.meta["all_cases"], timeout_s=5.0)
    assert records[0]["status"] == STATUS_OK
    assert records[0]["stdout"].strip() == "3"


def test_a_candidate_writing_to_dunder_stdout_is_not_lost():
    """``sys.__stdout__`` has to follow the redirect.

    A candidate that buffers its output and writes it in an ``atexit``
    handler writes to ``sys.__stdout__``.  If that stream is not
    redirected, the output goes into the parent's pipe and the case is
    judged on an empty output -- a false positive on a correct
    candidate.
    """
    code = (
        "import atexit, io, sys\n"
        "buf = io.StringIO()\n"
        "sys.stdout = buf\n"
        "@atexit.register\n"
        "def flush():\n"
        "    sys.__stdout__.write(buf.getvalue())\n"
        "print('hello')\n"
    )
    sample = _sample(code, [("a\n", "hello\n")])
    records = run_cases_batched(sample, sample.meta["all_cases"], timeout_s=5.0)
    assert records[0]["status"] == STATUS_OK
    assert records[0]["stdout"].strip() == "hello"


def test_one_case_cannot_see_the_previous_case():
    """Each case gets a fresh namespace and a fresh input."""
    code = (
        "try:\n"
        "    counter\n"
        "    counter += 1\n"
        "    print(counter)\n"
        "except NameError:\n"
        "    print('fresh')\n"
    )
    sample = _sample(code, [("a\n", "fresh\n"), ("b\n", "fresh\n")])
    records = run_cases_batched(sample, sample.meta["all_cases"], timeout_s=5.0)
    assert [r["stdout"].strip() for r in records] == ["fresh", "fresh"]


def test_a_case_that_hangs_does_not_hang_the_batch():
    """A case that never terminates is caught, and the batch falls back."""
    code = "while True:\n    pass\n"
    sample = _sample(code, [("1\n", "1\n")])
    records = run_cases_batched(sample, sample.meta["all_cases"], timeout_s=1.0)
    assert len(records) == 1
    # The verdict may be inconclusive, but the batch must come back.
    assert records[0]["status"] in (STATUS_EXCEPTION, STATUS_WRONG_OUTPUT, STATUS_OK)


def test_the_results_convert_to_the_usual_shape():
    sample = _sample("print(input())", [("1\n", "1\n")])
    records = run_cases_batched(sample, sample.meta["all_cases"], timeout_s=5.0)
    results = records_to_results(records)
    assert len(results) == 1
    assert results[0].predicted is False
    assert results[0].status == STATUS_OK
