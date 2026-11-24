"""Draw the Pareto frontier as a standalone SVG.

The project has no plotting dependency, and the figure is a paper
artefact that has to render identically on someone else's machine, so
the chart is written as plain SVG.  No fonts beyond the generic
``sans-serif`` family are needed.

The chart shows the trade-off the cascade offers:

* the x axis is the fraction of samples that had to be executed;
* the y axis is the F1 score;
* the curve is the cascade at each decisive threshold;
* the horizontal line is the pure-dynamic baseline -- running the
  sandbox on everything.

A curve that never rises above the baseline says the static stage is
not paying for itself, which is a result worth showing rather than
hiding.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: Chart geometry, in user units.
WIDTH = 760
HEIGHT = 460
LEFT = 80
RIGHT = 40
TOP = 50
BOTTOM = 70

COLORS = {
    "cascade": "#2563eb",
    "baseline": "#dc2626",
    "grid": "#e5e7eb",
    "axis": "#374151",
    "text": "#111827",
    "muted": "#6b7280",
    "point": "#1d4ed8",
}


def _scale(value: float, lo: float, hi: float, out_lo: float, out_hi: float) -> float:
    if hi == lo:
        return (out_lo + out_hi) / 2
    return out_lo + (value - lo) / (hi - lo) * (out_hi - out_lo)


def _escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def render(
    sweep: list[dict],
    baseline: dict,
    title: str,
    subtitle: str,
) -> str:
    xs = [row["sandbox_rate"] for row in sweep] + [baseline["sandbox_rate"]]
    ys = [row["f1"] for row in sweep] + [baseline["f1"]]
    x_lo, x_hi = min(xs), max(xs)
    y_lo, y_hi = min(ys), max(xs and ys) if ys else 1.0
    y_lo = max(0.0, min(0.9, y_lo - 0.05))
    y_hi = min(1.02, y_hi + 0.05)

    plot_w = WIDTH - LEFT - RIGHT
    plot_h = HEIGHT - TOP - BOTTOM

    def px(x: float) -> float:
        return LEFT + _scale(x, x_lo, x_hi, 0, plot_w)

    def py(y: float) -> float:
        return TOP + plot_h - _scale(y, y_lo, y_hi, 0, plot_h)

    parts: list[str] = []
    add = parts.append

    add(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
        f'viewBox="0 0 {WIDTH} {HEIGHT}" font-family="sans-serif">'
    )
    add(f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#ffffff"/>')

    # Title
    add(
        f'<text x="{LEFT}" y="26" font-size="16" font-weight="600" '
        f'fill="{COLORS["text"]}">{_escape(title)}</text>'
    )
    add(
        f'<text x="{LEFT}" y="44" font-size="11" fill="{COLORS["muted"]}">'
        f"{_escape(subtitle)}</text>"
    )

    # Grid and y ticks
    for i in range(6):
        y_val = y_lo + (y_hi - y_lo) * i / 5
        y = py(y_val)
        add(
            f'<line x1="{LEFT}" y1="{y:.1f}" x2="{LEFT + plot_w}" y2="{y:.1f}" '
            f'stroke="{COLORS["grid"]}" stroke-width="1"/>'
        )
        add(
            f'<text x="{LEFT - 10}" y="{y + 4:.1f}" font-size="10" text-anchor="end" '
            f'fill="{COLORS["muted"]}">{y_val:.2f}</text>'
        )

    # x ticks
    for i in range(6):
        x_val = x_lo + (x_hi - x_lo) * i / 5
        x = px(x_val)
        add(
            f'<text x="{x:.1f}" y="{TOP + plot_h + 20}" font-size="10" '
            f'text-anchor="middle" fill="{COLORS["muted"]}">{x_val:.2f}</text>'
        )

    # Axes
    add(
        f'<line x1="{LEFT}" y1="{TOP}" x2="{LEFT}" y2="{TOP + plot_h}" '
        f'stroke="{COLORS["axis"]}" stroke-width="1.5"/>'
    )
    add(
        f'<line x1="{LEFT}" y1="{TOP + plot_h}" x2="{LEFT + plot_w}" '
        f'y2="{TOP + plot_h}" stroke="{COLORS["axis"]}" stroke-width="1.5"/>'
    )

    # Axis labels
    add(
        f'<text x="{LEFT + plot_w / 2}" y="{HEIGHT - 18}" font-size="12" '
        f'text-anchor="middle" fill="{COLORS["text"]}">'
        "sandbox execution rate (fraction of samples executed)</text>"
    )
    add(
        f'<text x="20" y="{TOP + plot_h / 2}" font-size="12" text-anchor="middle" '
        f'fill="{COLORS["text"]}" transform="rotate(-90 20 {TOP + plot_h / 2})">'
        "F1</text>"
    )

    # Baseline: the pure-dynamic reference.
    base_y = py(baseline["f1"])
    add(
        f'<line x1="{LEFT}" y1="{base_y:.1f}" x2="{LEFT + plot_w}" y2="{base_y:.1f}" '
        f'stroke="{COLORS["baseline"]}" stroke-width="2" stroke-dasharray="6,4"/>'
    )
    add(
        f'<text x="{LEFT + plot_w - 4}" y="{base_y - 8:.1f}" font-size="11" '
        f'text-anchor="end" fill="{COLORS["baseline"]}">'
        f'pure dynamic (sandbox_rate=1.00, F1={baseline["f1"]:.3f})</text>'
    )

    # The sweep, as a connected line.
    points = " ".join(f"{px(row['sandbox_rate']):.1f},{py(row['f1']):.1f}" for row in sweep)
    add(
        f'<polyline points="{points}" fill="none" stroke="{COLORS["cascade"]}" '
        f'stroke-width="2.5" stroke-linejoin="round"/>'
    )

    # Mark each threshold.  Thresholds that produce the same verdict land
    # on the same point, so their labels are merged into one instead of
    # being drawn on top of each other.
    merged: dict[tuple[float, float], list[str]] = defaultdict(list)
    for row in sweep:
        merged[(round(row["sandbox_rate"], 4), round(row["f1"], 4))].append(
            str(row["threshold"])
        )

    for (sandbox_rate, f1), thresholds in merged.items():
        cx = px(sandbox_rate)
        cy = py(f1)
        add(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4" fill="{COLORS["point"]}"/>')
        label = "thr=" + ",".join(thresholds)
        # Keep the label inside the plot.
        anchor = "middle"
        label_x = cx
        if cx < LEFT + 40:
            anchor = "start"
            label_x = cx - 6
        elif cx > LEFT + plot_w - 40:
            anchor = "end"
            label_x = cx + 6
        add(
            f'<text x="{label_x:.1f}" y="{cy - 10:.1f}" font-size="9" '
            f'text-anchor="{anchor}" fill="{COLORS["muted"]}">{_escape(label)}</text>'
        )

    # Legend
    legend_x = LEFT + 12
    legend_y = TOP + 14
    add(f'<circle cx="{legend_x}" cy="{legend_y}" r="4" fill="{COLORS["point"]}"/>')
    add(
        f'<text x="{legend_x + 10}" y="{legend_y + 4}" font-size="11" '
        f'fill="{COLORS["text"]}">cascade at decisive threshold</text>'
    )
    add(
        f'<line x1="{legend_x}" y1="{legend_y + 20}" x2="{legend_x + 18}" '
        f'y2="{legend_y + 20}" stroke="{COLORS["baseline"]}" stroke-width="2" '
        f'stroke-dasharray="6,4"/>'
    )
    add(
        f'<text x="{legend_x + 24}" y="{legend_y + 24}" font-size="11" '
        f'fill="{COLORS["text"]}">pure dynamic baseline</text>'
    )

    # When the sweep is flat the chart says nothing on its own, so note it.
    distinct = {(round(r["sandbox_rate"], 4), round(r["f1"], 4)) for r in sweep}
    if len(distinct) <= 3:
        add(
            f'<text x="{LEFT + plot_w / 2}" y="{TOP + plot_h - 16}" font-size="11" '
            f'text-anchor="middle" fill="{COLORS["muted"]}">'
            "the decisive score takes only three distinct values, so every "
            "threshold in between behaves identically</text>"
        )

    add("</svg>")
    return "\n".join(parts)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--input", type=str, default=str(ROOT / "results" / "pareto_frontier_realllm.json")
    )
    parser.add_argument(
        "--output", type=str, default=str(ROOT / "results" / "pareto_frontier.svg")
    )
    parser.add_argument("--title", type=str, default="Cascade trade-off on real LLM output")
    parser.add_argument(
        "--subtitle",
        type=str,
        default="CodeHalu benchmark, LLM-generated candidates labelled by execution",
    )
    args = parser.parse_args()

    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    svg = render(payload["sweep"], payload["baseline"], args.title, args.subtitle)
    Path(args.output).write_text(svg, encoding="utf-8")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
