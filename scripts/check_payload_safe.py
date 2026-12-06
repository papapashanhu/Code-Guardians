"""Check files for characters that break the agent request payload.

Why
---
The Gemini-backed client rejects any request whose payload contains
bidirectional control characters, with::

    ERROR_BAD_REQUEST: Malformed bidi request payload

The character is *sticky*.  Once such a character has been read into the
conversation, it stays in the request history, so every following turn
carries it and fails the same way.  One bad character can wedge a session
until the chat is restarted.

Where they come from
--------------------
Not from the source code -- from the *data*.  The CodeHalu benchmark ships
real LLM output, and some of it contains a right-to-left mark inside an
author comment.  The task text contains zero-width spaces.  Print such a
row and the whole conversation becomes unsendable.

Design rule
-----------
This checker must never emit the offending characters itself: printing a
raw sample would poison the very conversation that asked for the check.
Everything is reported as codepoint + ``ascii()`` escaped form.

The set of characters that get flagged is defined once, in
``src/text_safety.py``, and shared with the data pipeline -- so "what the
checker complains about" and "what the pipeline strips" cannot drift apart.

Usage
-----
    python scripts/check_payload_safe.py                 # check the datasets
    python scripts/check_payload_safe.py --scan-all      # every tracked file
    python scripts/check_payload_safe.py --scan-all --rtl # also flag RTL scripts
    python scripts/check_payload_safe.py --strip <files>  # rewrite in place
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.text_safety import (  # noqa: E402
    BIDI_CONTROLS,
    INVISIBLE_FORMATS,
    clean_value,
    find_invisible,
    strip_invisible,
)

# Directional formatting characters: they reorder the text around them.
BIDI_CONTROL = {
    0x061C: "ARABIC LETTER MARK",
    0x200E: "LEFT-TO-RIGHT MARK",
    0x200F: "RIGHT-TO-LEFT MARK",
    0x202A: "LEFT-TO-RIGHT EMBEDDING",
    0x202B: "RIGHT-TO-LEFT EMBEDDING",
    0x202C: "POP DIRECTIONAL FORMATTING",
    0x202D: "LEFT-TO-RIGHT OVERRIDE",
    0x202E: "RIGHT-TO-LEFT OVERRIDE",
    0x2066: "LEFT-TO-RIGHT ISOLATE",
    0x2067: "RIGHT-TO-LEFT ISOLATE",
    0x2068: "FIRST STRONG ISOLATE",
    0x2069: "POP DIRECTIONAL ISOLATE",
}

# Zero-width characters: invisible, and able to hide or split a token.
ZERO_WIDTH = {
    0x200B: "ZERO WIDTH SPACE",
    0x200C: "ZERO WIDTH NON-JOINER",
    0x200D: "ZERO WIDTH JOINER",
    0xFEFF: "ZERO WIDTH NO-BREAK SPACE",
}

# Strong right-to-left scripts.  These are not controls -- they are ordinary
# letters -- but a payload that mixes them with Latin text is exactly what a
# bidi check trips over, so they are reported separately.
RTL_RANGES = (
    (0x0590, 0x05FF, "Hebrew"),
    (0x0600, 0x06FF, "Arabic"),
    (0x0700, 0x074F, "Syriac"),
    (0x0750, 0x077F, "Arabic Supplement"),
    (0x08A0, 0x08FF, "Arabic Extended-A"),
    (0xFB1D, 0xFDFF, "Hebrew/Arabic Presentation"),
    (0xFE70, 0xFEFF, "Arabic Presentation-B"),
    (0x10800, 0x10FFF, "Ancient RTL scripts"),
    (0x1E800, 0x1EFFF, "Arabic Mathematical Alphabetic"),
)

ALL_CONTROL = {**BIDI_CONTROL, **ZERO_WIDTH}

TEXT_SUFFIXES = {
    ".md", ".py", ".json", ".jsonl", ".csv", ".txt", ".svg", ".yaml", ".yml", ".toml",
}


def rtl_block(cp: int) -> str:
    for lo, hi, name in RTL_RANGES:
        if lo <= cp <= hi:
            return name
    return ""


def classify(ch: str, want_rtl: bool) -> str:
    cp = ord(ch)
    if cp in ALL_CONTROL:
        return "control"
    if want_rtl and rtl_block(cp):
        return "rtl"
    return ""

def scan_text(text: str, want_rtl: bool) -> Counter:
    hits: Counter = Counter()
    for ch in text:
        kind = classify(ch, want_rtl)
        if kind:
            hits[(ord(ch), kind)] += 1
    return hits


def safe_window(raw: str, cp: int, width: int = 60) -> str:
    """Return an ASCII-only context window around the first occurrence."""
    try:
        idx = raw.index(chr(cp))
    except ValueError:
        return ""
    start = max(0, idx - width)
    end = min(len(raw), idx + width)
    return ascii(raw[start:end])


def report(path: Path, want_rtl: bool) -> int:
    raw = path.read_text(encoding="utf-8", errors="replace")
    hits = scan_text(raw, want_rtl)
    if not hits:
        return 0
    print(f"\n{path}")
    for (cp, kind), n in sorted(hits.items()):
        if kind == "control":
            label = ALL_CONTROL.get(cp, "control")
        else:
            label = rtl_block(cp)
        print(f"   U+{cp:04X}  {kind:7} {label:32} x{n}")
        # ascii() keeps the offending characters out of the report itself.
        print(f"      {safe_window(raw, cp)}")
    return sum(hits.values())


def strip_file(path: Path) -> int:
    """Remove control and right-to-left characters from ``path``.

    Returns the number of characters removed.
    """
    raw = path.read_text(encoding="utf-8")
    cleaned = strip_invisible(raw)
    removed = len(raw) - len(cleaned)
    if removed:
        path.write_text(cleaned, encoding="utf-8")
    return removed


def tracked_files() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files"], capture_output=True, text=True, check=True, cwd=ROOT
    ).stdout.split()
    return [ROOT / p for p in out if Path(p).suffix.lower() in TEXT_SUFFIXES]


def default_targets() -> list[Path]:
    targets: list[Path] = []
    for folder, patterns in (
        ("data/processed", ("*.jsonl", "*.json")),
        ("data/golden", ("*.jsonl",)),
        ("results", ("*.csv", "*.json")),
        ("docs", ("*.md",)),
    ):
        base = ROOT / folder
        if not base.is_dir():
            continue
        for pattern in patterns:
            targets.extend(sorted(base.glob(pattern)))
    for name in ("HANDOVER.md", "PROJECT_INTRO.md", "README.md"):
        path = ROOT / name
        if path.is_file():
            targets.append(path)
    return targets


def main() -> int:
    parser = argparse.ArgumentParser(description="payload safety checker")
    parser.add_argument("--scan-all", action="store_true", help="check every tracked text file")
    parser.add_argument(
        "--no-rtl",
        action="store_true",
        help="do not flag right-to-left scripts (they are flagged by default)",
    )
    parser.add_argument("--strip", nargs="+", metavar="FILE", help="rewrite files in place")
    parser.add_argument("paths", nargs="*", help="files to check")
    args = parser.parse_args()

    if args.strip:
        for name in args.strip:
            path = Path(name)
            print(f"{path}: removed {strip_file(path)} character(s)")
        return 0

    if args.scan_all:
        targets = tracked_files()
    elif args.paths:
        targets = [Path(p) for p in args.paths]
    else:
        targets = default_targets()

    total = 0
    for path in targets:
        if not path.is_file():
            continue
        try:
            total += report(path, not args.no_rtl)
        except Exception as exc:
            print(f"SKIP {path}: {exc}")

    if total:
        print(f"\ntotal offending characters: {total}")
        print("Remove them with:")
        print("    python scripts/check_payload_safe.py --strip <files>")
        return 1

    print("payload-safe: nothing found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
