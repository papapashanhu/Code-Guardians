"""Scan every file in the workspace for bidi/RTL contamination.

The tracked-file scan in ``check_payload_safe.py`` uses ``git ls-files``,
which misses untracked files and anything outside the index.  A file that
gets read into an agent conversation carries its characters into the
transcript, so anything dirty can wedge the session.

This scan covers the whole workspace tree (skipping ``.git`` and the
large processed datasets, which are checked separately) and reports
paths and codepoints only -- never the offending text.
"""

from __future__ import annotations

import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

BIDI_CONTROLS = {
    0x061C, 0x200E, 0x200F,
    0x202A, 0x202B, 0x202C, 0x202D, 0x202E,
    0x2066, 0x2067, 0x2068, 0x2069,
}
INVISIBLE_FORMATS = {0x200B, 0x200C, 0x200D, 0xFEFF}
RTL_RANGES = (
    (0x0590, 0x05FF), (0x0600, 0x06FF), (0x0700, 0x074F),
    (0x0750, 0x077F), (0x08A0, 0x08FF),
    (0xFB1D, 0xFDFF), (0xFE70, 0xFEFF),
    (0x10800, 0x10FFF), (0x1E800, 0x1EFFF),
)

SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".pytest_cache"}
SKIP_SUFFIX = {".pyc", ".pyo", ".pkl", ".bin", ".sqlite", ".db", ".png", ".jpg", ".ico"}
# The processed datasets are hundreds of megabytes; they have their own check.
SKIP_REL = {"data/processed"}


def is_offending(ch: str) -> bool:
    cp = ord(ch)
    if cp in BIDI_CONTROLS or cp in INVISIBLE_FORMATS:
        return True
    return any(low <= cp <= high for low, high in RTL_RANGES)


def scan_text(path: Path) -> Counter:
    counts: Counter = Counter()
    with path.open("rb") as handle:
        raw = handle.read()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return counts
    for ch in text:
        if is_offending(ch):
            counts[ord(ch)] += 1
    return counts


def main() -> None:
    targets: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        rel_dir = Path(dirpath).relative_to(ROOT)
        dirnames[:] = [
            d for d in dirnames
            if d not in SKIP_DIRS and str(rel_dir / d).replace("\\", "/") not in SKIP_REL
        ]
        for name in filenames:
            if Path(name).suffix.lower() in SKIP_SUFFIX:
                continue
            targets.append(Path(dirpath) / name)

    dirty = 0
    for path in targets:
        try:
            counts = scan_text(path)
        except OSError:
            continue
        if not counts:
            continue
        dirty += 1
        rel = path.relative_to(ROOT)
        print(f"{rel}")
        for cp, n in sorted(counts.items()):
            print(f"    U+{cp:04X}  x{n}")

    print(f"\nscanned {len(targets)} files, dirty: {dirty}")
    return 1 if dirty else 0


if __name__ == "__main__":
    sys.exit(main())
