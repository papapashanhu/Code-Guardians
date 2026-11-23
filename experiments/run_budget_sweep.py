"""Sweep time budget and static-high threshold; write the main comparison table."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.runner import evaluate, load_samples, print_table  # noqa: E402

DEFAULT_BUDGETS = [0.05, 0.2, 1.0, 5.0]
DEFAULT_HIGHS = [0.6, 0.7, 0.8, 0.9]


def parse_floats(text: str) -> list[float]:
    return [float(part.strip()) for part in text.split(",") if part.strip()]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--budgets", type=str, default="0.05,0.2,1.0,5.0")
    parser.add_argument("--highs", type=str, default="0.6,0.7,0.8,0.9")
    parser.add_argument("--injected", action="store_true")
    args = parser.parse_args()

    budgets = parse_floats(args.budgets) or DEFAULT_BUDGETS
    highs = parse_floats(args.highs) or DEFAULT_HIGHS
    samples = load_samples(use_injected=args.injected)
    if not samples:
        raise SystemExit("没有样本。")

    summaries = []
    all_rows = []

    print("running static ...")
    static = evaluate("static", samples, timeout_s=budgets[0], high=0.8)
    static["summary"]["timeout_s"] = "n/a"
    summaries.append(static["summary"])
    all_rows.extend(static["rows"])

    for timeout_s in budgets:
        print(f"running dynamic timeout={timeout_s}s ...")
        dynamic = evaluate("dynamic", samples, timeout_s=timeout_s, high=0.8)
        summaries.append(dynamic["summary"])
        all_rows.extend(dynamic["rows"])

        for high in highs:
            print(f"running cascade timeout={timeout_s}s high={high} ...")
            cascade = evaluate("cascade", samples, timeout_s=timeout_s, high=high)
            summaries.append(cascade["summary"])
            all_rows.extend(cascade["rows"])

    print("\n=== 预算网格 ===")
    print_table(summaries)

    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    summary_path = out_dir / "budget_sweep.json"
    summary_path.write_text(json.dumps(summaries, ensure_ascii=False, indent=2), encoding="utf-8")
    csv_path = out_dir / "budget_sweep.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(summaries[0].keys()))
        writer.writeheader()
        writer.writerows(summaries)
    rows_path = out_dir / "budget_sweep_rows.csv"
    with rows_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(all_rows[0].keys()))
        writer.writeheader()
        writer.writerows(all_rows)
    print(f"\n已写入 {summary_path}\n{csv_path}\n{rows_path}")


if __name__ == "__main__":
    main()
