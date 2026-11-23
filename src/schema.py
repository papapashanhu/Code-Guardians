from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Optional


@dataclass
class Sample:
    id: str
    code: str
    is_hallucination: bool
    halu_type: Optional[str]
    mode: str  # "call" | "stdio"
    tests: Optional[str] = None
    stdin: Optional[str] = None
    expected_stdout: Optional[str] = None
    fn_name: Optional[str] = None
    source: str = "golden"
    # Call-based samples need the function under test and its arguments.
    call_args: Optional[list] = None
    expected_value: Optional[Any] = None
    # The category the CodeHalu benchmark assigns to the *task* (its
    # ``halu_type`` field).  For a correct sample this is the category the
    # task was designed to elicit; for a hallucinated sample it is the
    # category the defect belongs to.
    task_halu_type: Optional[str] = None
    # Where the label came from:
    #   "benchmark_reference" - the code is a benchmark reference solution,
    #                           known to be the intended correct answer
    #   "injected"             - a defect was injected into a reference
    #                           solution to create the negative sample
    #   "execution"            - the label was derived by running the code
    #                           and mapping the raised exception to a
    #                           category (the benchmark's own scheme)
    label_source: str = "unknown"
    # Extra provenance for samples mined from the benchmark's LLM-generated
    # candidates.  Kept as a free-form mapping so the dataclass does not
    # have to grow a field for every new provenance detail.  The keys used
    # by the real-LLM pipeline are:
    #   task_id        - the benchmark task the candidate came from
    #   solution_index - index inside the task's ``solutions`` array
    #                    (0 is the reference solution, so > 0 is model
    #                    output)
    #   all_cases      - every test case of the task, as
    #                    (stdin, expected stdout) pairs
    meta: Optional[dict[str, Any]] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Sample":
        return cls(
            id=str(data["id"]),
            code=data["code"],
            is_hallucination=bool(data["is_hallucination"]),
            halu_type=data.get("halu_type"),
            mode=data.get("mode", "call"),
            tests=data.get("tests"),
            stdin=data.get("stdin"),
            expected_stdout=data.get("expected_stdout"),
            fn_name=data.get("fn_name"),
            source=data.get("source", "unknown"),
            call_args=data.get("call_args"),
            expected_value=data.get("expected_value"),
            task_halu_type=data.get("task_halu_type"),
            label_source=data.get("label_source", "unknown"),
            meta=data.get("meta"),
        )


@dataclass
class Finding:
    rule: str
    category: str
    score: float
    line: Optional[int]
    message: str
    # "decisive" -> provably wrong, may convict on its own.
    # "uncertain" -> suspicious but legal, only justifies sandbox budget.
    severity: str = "decisive"


@dataclass
class StaticResult:
    score: float
    findings: list[Finding]
    elapsed_ms: float
    decisive_score: float = 0.0
    routing_score: float = 0.0

    def predicts(self, threshold: float = 0.8) -> bool:
        return self.score >= threshold

    @property
    def predicted(self) -> bool:
        return self.predicts(0.8)

    @property
    def decisive(self) -> bool:
        return self.decisive_score >= 0.80

    @property
    def uncertain(self) -> bool:
        return self.routing_score > 0.0


@dataclass
class DynamicResult:
    predicted: bool
    status: str
    elapsed_ms: float
    detail: str
    # True when the sandbox could not reach a verdict (timeout, crash of the
    # harness itself).  Such samples are counted as "undetermined" rather
    # than silently counted as hallucinations.
    inconclusive: bool = False
    # Name of the exception raised by the sample, e.g. "NameError".
    # This is what the CodeHalu benchmark uses to derive the hallucination
    # category of a sample (see ``src/codehalu_labels.py``); it is empty
    # for samples that failed with a wrong answer rather than an exception.
    exception_name: str = ""


@dataclass
class CascadeResult:
    predicted: bool
    used_sandbox: bool
    static: StaticResult
    dynamic: Optional[DynamicResult]
    elapsed_ms: float
    decision: str
    inconclusive: bool = False
