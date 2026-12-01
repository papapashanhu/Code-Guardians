"""Draw the budget frontier: F1 against the sandbox rate, with the baseline.

The decisive threshold turned out to be a degenerate knob -- the decisive
score only ever takes three values (1.00, 0.95, 0.92), so every
threshold between them behaves identically and the "curve" is really two
points.  This script draws the frontier that *does* have a shape: the
sandbox rate.

The frontier is built by giving the cascade a budget and letting the
static stage decide who gets it.

How the budget is spent
-----------------------
Every sample gets a *risk score* derived from the static findings.  The
cascade sorts the samples by that score and executes the most suspicious
ones first, up to the budget.  Samples that are not executed are reported
as clean.

That is the honest question to ask of a budget-limited detector: *if you
can only execute a fraction of the samples, which ones should you pick?*
Answering it with the static score is what makes the curve meaningful --
if the static signal could rank the errors, the curve would rise steeply
and a small budget would suffice.

The pure-dynamic baseline is drawn as a horizontal line: running the
sandbox on everything.  It is the reference the static stage has to beat.
A frontier that never rises above the baseline says the static stage is
not paying for itself, and that is a result worth showing.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: Chart geometry, in user units.
WIDTH = 780
HEIGHT = 480
LEFT = 86
RIGHT = 44
TOP = 52
BOTTOM = 76

COLORS = {
    "cascade": "#2563eb",
    "baseline": "#dc2626",
    "grid": "#e5e7eb",
    "axis": "#374151",
    "text": "#111827",
    "muted": "#6b7280",
    "point": "#1d4ed8",
    "highlight": "#059669",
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
    frontier: list[dict],
    baseline: dict,
    title: str,
    subtitle: str,
) -> str:
    xs = [row["sandbox_rate"] for row in frontier] + [baseline["sandbox_rate"]]
    ys = [row["f1"] for row in frontier] + [baseline["f1"]]
    x_lo, x_hi = min(xs), max(xs)
    y_lo, y_hi = min(ys), max(ys)
    y_lo = max(0.0, y_lo - 0.06)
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

    add(
        f'<text x="{LEFT + plot_w / 2}" y="{HEIGHT - 20}" font-size="12" '
        f'text-anchor="middle" fill="{COLORS["text"]}">'
        "sandbox execution rate (fraction of samples executed)</text>"
    )
    add(
        f'<text x="22" y="{TOP + plot_h / 2}" font-size="12" text-anchor="middle" '
        f'fill="{COLORS["text"]}" transform="rotate(-90 22 {TOP + plot_h / 2})">'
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

    # The frontier, as a connected line.
    points = " ".join(
        f"{px(row['sandbox_rate']):.1f},{py(row['f1']):.1f}" for row in frontier
    )
    add(
        f'<polyline points="{points}" fill="none" stroke="{COLORS["cascade"]}" '
        f'stroke-width="2.5" stroke-linejoin="round"/>'
    )

    # Mark the budget points.
    for row in frontier:
        cx = px(row["sandbox_rate"])
        cy = py(row["f1"])
        add(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.2" fill="{COLORS["point"]}"/>')

    # Label the two ends of the curve: the static-only point and the
    # full-budget point.  The middle is a crowd of markers.
    if frontier:
        first = frontier[0]
        fx, fy = px(first["sandbox_rate"]), py(first["f1"])
        add(
            f'<text x="{fx + 8:.1f}" y="{fy - 8:.1f}" font-size="10" '
            f'fill="{COLORS["muted"]}">static only '
            f'(F1={first["f1"]:.3f})</text>'
        )

        last = frontier[-1]
        lx, ly = px(last["sandbox_rate"]), py(last["f1"])
        add(
            f'<text x="{lx - 12:.1f}" y="{ly + 4:.1f}" font-size="10" '
            f'text-anchor="end" fill="{COLORS["muted"]}">'
            f'full budget (F1={last["f1"]:.3f})</text>'
        )

    # Highlight the cheapest budget that still matches the baseline.
    best = baseline.get("min_budget_to_match")
    if best is not None:
        bx, by = px(best["sandbox_rate"]), py(best["f1"])
        add(
            f'<circle cx="{bx:.1f}" cy="{by:.1f}" r="7" fill="none" '
            f'stroke="{COLORS["highlight"]}" stroke-width="2.5"/>'
        )
        add(
            f'<text x="{bx - 12:.1f}" y="{by + 22:.1f}" font-size="10" '
            f'text-anchor="end" fill="{COLORS["highlight"]}">'
            f'{best["sandbox_rate"]:.1%} executed = baseline</text>'
        )

    # Legend
    legend_x = LEFT + 12
    legend_y = TOP + 14
    add(f'<circle cx="{legend_x}" cy="{legend_y}" r="3.2" fill="{COLORS["point"]}"/>')
    add(
        f'<text x="{legend_x + 10}" y="{legend_y + 4}" font-size="11" '
        f'fill="{COLORS["text"]}">cascade at a given sandbox budget</text>'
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

    add("</svg>")
    return "\n".join(parts)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--input",
        type=str,
        default=str(ROOT / "results" / "budget_frontier_realllm.json"),
    )
    parser.add_argument(
        "--output",
        type=str,
        default=str(ROOT / "results" / "budget_frontier_realllm.svg"),
    )
    parser.add_argument(
        "--title", type=str, default="Sandbox budget frontier on real LLM output"
    )
    parser.add_argument(
        "--subtitle",
        type=str,
        default="CodeHalu benchmark, LLM-generated candidates labelled by execution",
    )
    args = parser.parse_args()

    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    svg = render(payload["frontier"], payload["baseline"], args.title, args.subtitle)
    Path(args.output).write_text(svg, encoding="utf-8")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
