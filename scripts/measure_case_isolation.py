"""Do a sample's cases need separate processes to be judged correctly?

The batch runner already runs all the cases of one sample in a single
process, and that is the design: each case gets a *fresh namespace*, so
a candidate's globals do not leak from one case to the next.

The question this measures is whether that isolation is load-bearing for
the verdict, or merely cautious.  It runs the same samples twice:

* **isolated** -- today's behaviour, a fresh namespace per case;
* **shared** -- one namespace for all cases, the cheapest possible
  execution (no per-case setup at all).

The second is the *lower bound*: if the verdicts agree even with one
shared namespace, per-case isolation buys nothing on this dataset; if
they disagree, the disagreement is what isolation protects against, and
the samples that flip are listed so the cost can be judged.

This is a measurement script, not production code: it builds its own
child script instead of changing :mod:`src.batch_runner`.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.batch_runner import (  # noqa: E402
    _needs_rewrite,
    run_cases_batched,
)
from src.codehalu_stdio import rewrite_as_function  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402
from src.graded import _verdict_from  # noqa: E402
from src.batch_runner import records_to_results  # noqa: E402
from src.sandbox import _execute  # noqa: E402
from src.schema import Sample  # noqa: E402

CHILD = '''
import atexit, json, os, sys
sys.path.insert(0, {root!r})
from src.compare import stdout_matches

_SAMPLE = {sample!r}
_TMP = {tmp!r}
_RESULT = {result!r}
_CASE_TIMEOUT = {case_timeout!r}

_CODE = _SAMPLE["code"]
_CASES = _SAMPLE["cases"]
_COMPILED = compile(_CODE, "<sample>", "exec")
_NS = {{"__name__": "__main__", "__builtins__": __builtins__}}

for _index, _case in enumerate(_CASES):
    _in = os.path.join(_TMP, "in{{}}.txt".format(_index))
    _out = os.path.join(_TMP, "out{{}}.txt".format(_index))
    open(_in, "w", encoding="utf-8").write(_case["stdin"])
    _status = "ok"
    with open(_in, encoding="utf-8") as _ih, open(_out, "w", encoding="utf-8") as _oh:
        _si, _so = os.dup(0), os.dup(1)
        os.dup2(_ih.fileno(), 0)
        os.dup2(_oh.fileno(), 1)
        sys.stdin, sys.stdout, sys.__stdout__ = _ih, _oh, _oh
        try:
            exec(_COMPILED, _NS, _NS)
        except BaseException as _exc:
            _status = "exception"
        finally:
            try:
                atexit._run_exitfuncs()
            except BaseException:
                pass
            sys.stdout.flush()
            _oh.flush()
            os.dup2(_si, 0)
            os.dup2(_so, 1)
            os.close(_si)
            os.close(_so)
    _produced = open(_out, encoding="utf-8").read()
    if _status == "ok":
        try:
            if not stdout_matches(_produced, _case["expected"]):
                _status = "wrong_output"
        except BaseException:
            _status = "wrong_output"
    with open(_RESULT, "a", encoding="utf-8") as _h:
        _h.write(json.dumps({{"index": _index, "status": _status}}) + "\\n")
        _h.flush()
'''


def _isolated(sample: Sample):
    records = run_cases_batched(sample, sample.meta["all_cases"][:3], timeout_s=6.0)
    return _verdict_from(records_to_results(records))


def _shared(sample: Sample, tmp: str):
    code = sample.code
    if _needs_rewrite(code):
        code = rewrite_as_function(code) + "\ncode()\n"
    result_path = str(Path(tmp) / "records.jsonl")
    Path(result_path).write_text("", encoding="utf-8")
    script = CHILD.format(
        root=str(ROOT),
        sample={
            "code": code,
            "cases": [
                {"stdin": s, "expected": e}
                for s, e in sample.meta["all_cases"][:3]
            ],
        },
        tmp=tmp,
        result=result_path,
        case_timeout=24.0,
    )
    _execute(script, 24.0 * 3 + 10.0, None)
    records = [
        json.loads(line)
        for line in Path(result_path).read_text(encoding="utf-8").splitlines()
    ]
    return _verdict_from(records_to_results(records))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--limit", type=int, default=200)
    args = parser.parse_args()

    samples = [s for s in load_jsonl(args.dataset) if (s.meta or {}).get("all_cases")]
    samples = samples[: args.limit]
    print(f"samples: {len(samples)}")

    flips = []
    with tempfile.TemporaryDirectory(prefix="halu_shared_") as tmp:
        for index, sample in enumerate(samples, 1):
            a = _isolated(sample)
            b = _shared(sample, tmp)
            if (a.predicted, a.status) != (b.predicted, b.status):
                flips.append(
                    (
                        sample.id,
                        "defect" if sample.is_hallucination else "correct",
                        f"{a.predicted}/{a.status}",
                        f"{b.predicted}/{b.status}",
                    )
                )
            if index % 25 == 0:
                print(f"  {index}/{len(samples)}  flips so far: {len(flips)}")

    print(f"\nverdicts that change without per-case isolation: {len(flips)} / {len(samples)}")
    for item in flips[:20]:
        print("  ", item)


if __name__ == "__main__":
    main()
