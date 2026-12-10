"""Can several samples share one child process?

The batch runner already puts all the cases of *one* sample in one
process; the remaining cost is the interpreter start-up, paid once per
sample (~55 ms, measured).  Grouping several samples into one child
would pay it once per group instead.

That is only worth considering if the verdicts do not change.  Samples
are not isolated from each other the way cases of one sample are:
a candidate can leave state behind in the process -- the measured one
is ``sys.setrecursionlimit`` (22 samples call it), and ``atexit``
handlers, monkeypatched modules and changed working directories are the
same class of hazard.  So this script measures the disagreement instead
of arguing about it:

* every sample is judged alone, as today (the reference);
* the same samples are judged in groups of ``--group`` in one child;
* the two verdicts are compared per sample, and the wall clock of both
  is reported.

It restores what can be restored between samples (recursion limit,
cwd, argv, path, warnings filters, stream objects, newly imported
modules), which is the *best case* for sharing: whatever still
disagrees disagrees because of state that cannot be restored.

This is a prototype, not production code: it writes its own child
script rather than changing :mod:`src.batch_runner`.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.batch_runner import records_to_results  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402
from src.graded import BudgetPlan, _verdict_from  # noqa: E402
from src.sandbox import _execute  # noqa: E402
from src.schema import Sample  # noqa: E402

CHILD_TEMPLATE = '''
import atexit, io, json, os, sys, traceback
sys.path.insert(0, {root!r})
from src.compare import stdout_matches

_GROUPS = {groups!r}
_RESULT = {result!r}
_TMP = {tmp!r}
_CASE_TIMEOUT = {case_timeout!r}


def _emit(record):
    with open(_RESULT, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\\n")
        handle.flush()


_ORIGINAL_RECURSION = sys.getrecursionlimit()
_ORIGINAL_CWD = os.getcwd()
_ORIGINAL_ARGV = list(sys.argv)
_ORIGINAL_PATH = list(sys.path)
_ORIGINAL_MODULES = set(sys.modules)
_ORIGINAL_STDIN = sys.stdin
_ORIGINAL_STDOUT = sys.stdout
_ORIGINAL_DUNDER = sys.__stdout__
_ORIGINAL_FILTERS = list(__import__("warnings").filters)


def _restore():
    sys.setrecursionlimit(_ORIGINAL_RECURSION)
    os.chdir(_ORIGINAL_CWD)
    sys.argv[:] = _ORIGINAL_ARGV
    sys.path[:] = _ORIGINAL_PATH
    __import__("warnings").filters[:] = _ORIGINAL_FILTERS
    sys.stdin = _ORIGINAL_STDIN
    sys.stdout = _ORIGINAL_STDOUT
    sys.__stdout__ = _ORIGINAL_DUNDER
    for name in list(sys.modules):
        if name not in _ORIGINAL_MODULES:
            del sys.modules[name]


for _sample_index, _sample in enumerate(_GROUPS):
    _COMPILED = compile(_sample["code"], "<sample>", "exec")
    try:
        for _case_index, _case in enumerate(_sample["cases"]):
            _in = os.path.join(_TMP, "{{}}_{{}}_in.txt".format(_sample_index, _case_index))
            _out = os.path.join(_TMP, "{{}}_{{}}_out.txt".format(_sample_index, _case_index))
            with open(_in, "w", encoding="utf-8") as _h:
                _h.write(_case["stdin"])
            _status = "ok"
            _detail = ""
            with open(_in, encoding="utf-8") as _ih, open(_out, "w", encoding="utf-8") as _oh:
                _saved_in = os.dup(0)
                _saved_out = os.dup(1)
                os.dup2(_ih.fileno(), 0)
                os.dup2(_oh.fileno(), 1)
                sys.stdin = _ih
                sys.stdout = _oh
                sys.__stdout__ = _oh
                try:
                    _ns = {{"__name__": "__main__", "__builtins__": __builtins__}}
                    exec(_COMPILED, _ns, _ns)
                except SystemExit:
                    pass
                except BaseException as _exc:
                    _status = "exception"
                    _detail = type(_exc).__name__
                finally:
                    try:
                        atexit._run_exitfuncs()
                    except BaseException:
                        pass
                    try:
                        sys.stdout.flush()
                        _oh.flush()
                    except BaseException:
                        pass
                    os.dup2(_saved_in, 0)
                    os.dup2(_saved_out, 1)
                    os.close(_saved_in)
                    os.close(_saved_out)
                    sys.stdin = _ORIGINAL_STDIN
                    sys.stdout = _ORIGINAL_STDOUT
                    sys.__stdout__ = _ORIGINAL_DUNDER
            _produced = ""
            try:
                _produced = open(_out, encoding="utf-8").read()
            except OSError:
                pass
            if _status == "ok":
                try:
                    if not stdout_matches(_produced, _case["expected"]):
                        _status = "wrong_output"
                except BaseException:
                    _status = "wrong_output"
            _emit({{"sample": _sample_index, "case": _case_index,
                   "status": _status, "detail": _detail}})
    finally:
        _restore()
'''


def _prepare(sample: Sample) -> dict:
    code = sample.code
    from src.batch_runner import _needs_rewrite
    from src.codehalu_stdio import rewrite_as_function

    if _needs_rewrite(code):
        code = rewrite_as_function(code)
        # The harness calls the wrapped function after defining it.
        code = code + "\ncode()\n"
    cases = list((sample.meta or {}).get("all_cases") or [])[:3]
    return {
        "id": sample.id,
        "code": code,
        "cases": [{"stdin": s, "expected": e} for s, e in cases],
    }


def _alone(sample: Sample):
    # The single-case path, like _run_single: the rewriteless probe goes
    # through the sandbox's own script builder.
    from src.graded import _probe, run_graded

    cases = sample.meta["all_cases"]
    stdin, expected = cases[0]
    return run_graded(
        _probe(sample, stdin, expected), BudgetPlan(cases=1), timeout_s=6.0
    )


def _in_group(group: list[dict], tmp: str) -> dict[str, dict]:
    result_path = str(Path(tmp) / "records.jsonl")
    Path(result_path).write_text("", encoding="utf-8")
    script = CHILD_TEMPLATE.format(
        root=str(ROOT),
        groups=group,
        result=result_path,
        tmp=tmp,
        case_timeout=24.0,
    )
    _execute(script, 24.0 * max(1, sum(len(g["cases"]) for g in group)) + 10.0, None)
    per_sample: dict[int, list[dict]] = {}
    for line in Path(result_path).read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        per_sample.setdefault(record["sample"], []).append(record)
    return {
        group[index]["id"]: _verdict_from(
            records_to_results(
                [
                    {"status": r["status"], "detail": r.get("detail", "")}
                    for r in per_sample.get(index, [])
                ]
            )
        )
        for index in range(len(group))
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--limit", type=int, default=80)
    parser.add_argument("--group", type=int, default=8)
    args = parser.parse_args()

    samples = [s for s in load_jsonl(args.dataset) if (s.meta or {}).get("all_cases")]
    samples = samples[: args.limit]
    print(f"samples: {len(samples)}  group size: {args.group}")

    started = time.perf_counter()
    reference = {s.id: _alone(s) for s in samples}
    alone_seconds = time.perf_counter() - started
    print(f"alone: {alone_seconds:.1f}s")

    groups = [samples[i : i + args.group] for i in range(0, len(samples), args.group)]
    started = time.perf_counter()
    shared: dict[str, object] = {}
    with tempfile.TemporaryDirectory(prefix="halu_group_") as tmp:
        for group in groups:
            shared.update(_in_group([_prepare(s) for s in group], tmp))
    group_seconds = time.perf_counter() - started
    print(f"grouped: {group_seconds:.1f}s")

    disagree = []
    for sample in samples:
        a = reference[sample.id]
        b = shared.get(sample.id)
        if b is None:
            disagree.append((sample.id, "missing", ""))
            continue
        if (a.predicted, a.status) != (b.predicted, b.status):
            disagree.append((sample.id, f"{a.predicted}/{a.status}", f"{b.predicted}/{b.status}"))

    print(f"\nverdict disagreements: {len(disagree)} / {len(samples)}")
    for item in disagree[:20]:
        print("  ", item)
    if alone_seconds:
        print(f"wall clock ratio (grouped/alone): {group_seconds / alone_seconds:.2f}")


if __name__ == "__main__":
    main()
