from src.data_utils import load_golden
from src.sandbox import run_sandbox


def test_correct_code_passes() -> None:
    sample = next(item for item in load_golden() if item.id == "correct_add")
    result = run_sandbox(sample, timeout_s=1.0)
    assert result.predicted is False
    assert result.status == "ok"


def test_logic_error_fails_tests() -> None:
    sample = next(item for item in load_golden() if item.id == "logic_wrong_op")
    result = run_sandbox(sample, timeout_s=1.0)
    assert result.predicted is True
    assert result.status == "wrong_output"


def test_infinite_loop_is_a_hang() -> None:
    """An unbounded loop is a defect, not an undecidable sample.

    The sandbox tells the two apart by re-running with a generous budget:
    a program that still does not finish is stuck, whereas a program that
    merely ran out of time has a way out.
    """
    sample = next(item for item in load_golden() if item.id == "infinite_loop")
    result = run_sandbox(sample, timeout_s=0.4)
    assert result.status == "hang"
    assert result.predicted is True
    assert result.inconclusive is False


def test_slow_but_correct_stays_inconclusive() -> None:
    """A program that is merely slow must not be convicted.

    Without this the timeout diagnosis would flag every slow-but-correct
    program as a defect.
    """
    from src.schema import Sample

    sample = Sample(
        id="slow_but_correct",
        code=(
            "def spin(seconds):\n"
            "    import time\n"
            "    end = time.time() + seconds\n"
            "    while time.time() < end:\n"
            "        pass\n"
            "    return 42\n"
        ),
        is_hallucination=False,
        halu_type=None,
        mode="call",
        fn_name="spin",
        call_args=[3.0],
        expected_value=42,
    )
    result = run_sandbox(sample, timeout_s=0.5)
    assert result.status == "timeout"
    assert result.predicted is False
    assert result.inconclusive is True
