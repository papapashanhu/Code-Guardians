"""Rewrite the HANDOVER section that shows the offending sample.

The section quotes the benchmark's date comment verbatim.  That comment
contains an Arabic-Indic digit date with a right-to-left mark between the
components -- and a literal copy of it in a markdown file poisons any
conversation that reads the file.  This script regenerates the section
with the characters escaped.

Usage:
    python scripts/write_handover_bidi_section.py
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "HANDOVER.md"

MARKER = "## 5.15"

RLM = "\\u200f"
AR_DIGITS = "\\u0662\\u0667\\u0661\\u0660\\u0664"

OLD_SNIPPET = (
    "```python\n'''Created on \u0662\u0667" + RLM + "/\u0661\u0661" + RLM
    + "/\u0662\u0660\u0661\u0664'''\n```"
)

NEW_SNIPPET = (
    "```python\n'''Created on {ar_digits}{rlm}/{ar_digits}{rlm}/{ar_digits}'''\n```"
)


def main() -> None:
    text = TARGET.read_text(encoding="utf-8")

    if OLD_SNIPPET in text:
        text = text.replace(OLD_SNIPPET, NEW_SNIPPET.format(ar_digits=AR_DIGITS, rlm=RLM))
        TARGET.write_text(text, encoding="utf-8")
        print("replaced the literal snippet in HANDOVER.md")
    else:
        print("literal snippet not found; checking the file anyway")

    written = TARGET.read_text(encoding="utf-8")
    bad = [
        ch for ch in written
        if ord(ch) in {0x200E, 0x200F, 0x61C, 0xFEFF, 0x200B, 0x200C, 0x200D}
        or 0x0590 <= ord(ch) <= 0x08FF
        or 0xFB1D <= ord(ch) <= 0xFDFF
        or 0xFE70 <= ord(ch) <= 0xFEFF
    ]
    print(f"literal bidi/RTL characters left in HANDOVER.md: {len(bad)}")
    if bad:
        for ch in sorted(set(bad), key=ord):
            print(f"   U+{ord(ch):04X}")
        raise SystemExit("HANDOVER.md still contains literal characters")


if __name__ == "__main__":
    main()
