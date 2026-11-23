"""Compare static / dynamic / cascade on golden (+ optional injected) samples."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.runner import evaluate, load_samples, print_per_type, print_table  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout", type=float, default=1.0)
    parser.add_argument("--high", type=float, default=0.8)
    parser.add_argument("--injected", action="store_true", help="同时跑 CodeHalu 样本")
    parser.add_argument(
        "--dataset",
        type=str,
        default=None,
        help="指定数据集路径（默认优先用已校验的 preexp_verified.jsonl）",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="并发评估的样本数（每个样本在子进程里跑，所以是 I/O bound）",
    )
    args = parser.parse_args()

    samples = load_samples(use_injected=args.injected, injected_path=args.dataset)
    if not samples:
        raise SystemExit("没有样本。先确认 data/golden/samples.jsonl 存在。")

    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)

    summaries = []
    all_rows = []
    per_type_all: dict[str, dict] = {}
    for name in ("static", "dynamic", "cascade"):
        result = evaluate(
            name,
            samples,
            timeout_s=args.timeout,
            high=args.high,
            workers=args.workers,
        )
        summaries.append(result["summary"])
        all_rows.extend(result["rows"])
        per_type_all[name] = result.get("per_type", {})
        print(f"\n[{name}] {result['summary']}")
        print_per_type(result)

    print("\n=== 预实验对比 ===")
    print_table(summaries)

    summary_path = out_dir / "preexp_summary.json"
    summary_path.write_text(json.dumps(summaries, ensure_ascii=False, indent=2), encoding="utf-8")
    per_type_path = out_dir / "preexp_per_type.json"
    per_type_path.write_text(
        json.dumps(per_type_all, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    csv_path = out_dir / "preexp_rows.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(all_rows[0].keys()))
        writer.writeheader()
        writer.writerows(all_rows)
    print(f"\n已写入 {summary_path}、{per_type_path} 和 {csv_path}")


if __name__ == "__main__":
    main()
