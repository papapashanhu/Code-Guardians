from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from src.schema import Sample

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_PATH = ROOT / "data" / "golden" / "samples.jsonl"
PROCESSED_DIR = ROOT / "data" / "processed"
CODEHALU_BENCH = ROOT / "third_party" / "CodeHalu" / "benchmarks"


def load_jsonl(path: Path) -> list[Sample]:
    samples: list[Sample] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            samples.append(Sample.from_dict(json.loads(line)))
    return samples


def write_jsonl(path: Path, samples: Iterable[Sample]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for sample in samples:
            handle.write(json.dumps(sample.to_dict(), ensure_ascii=False) + "\n")


def load_golden() -> list[Sample]:
    return load_jsonl(GOLDEN_PATH)
