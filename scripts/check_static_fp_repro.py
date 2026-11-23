"""Reproduce the two static false positives seen on real LLM output.

1. ``input = sys.stdin.readline`` -- rebinding a builtin is a standard
   idiom in model-written stdio code, so ``input`` is perfectly defined.
2. ``try: import mypc / except: pass`` -- a conditional import that the
   code guards itself.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.static_analyzer import analyze_code  # noqa: E402

CASES = {
    "rebound input": (
        "import sys\n"
        "input = sys.stdin.readline\n"
        "n = int(input())\n"
        "print(n)\n"
    ),
    "guarded import": (
        "try: import mypc\n"
        "except: pass\n"
        "print('ok')\n"
    ),
    "guarded tqdm import": (
        "try:\n"
        "    from tqdm import tqdm\n"
        "except:\n"
        "    def tqdm(iterable):\n"
        "        return iterable\n"
        "print('ok')\n"
    ),
    "genuinely undefined": (
        "print(undefined_thing)\n"
    ),
    "guarded import, then use": (
        "try:\n"
        "    import numpy as np\n"
        "except ImportError:\n"
        "    np = None\n"
        "print(np is not None)\n"
    ),
}


def main() -> None:
    for name, code in CASES.items():
        result = analyze_code(code)
        rules = [f.rule for f in result.findings]
        decisive = [f.rule for f in result.findings if f.severity == "decisive"]
        print(f"{name:28s} decisive={result.decisive_score:.2f} rules={rules}")
        if decisive:
            print(f"{'':28s}   ^ DECISIVE: {decisive}")


if __name__ == "__main__":
    main()
