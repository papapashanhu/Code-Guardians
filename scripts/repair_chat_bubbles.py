"""Repair the bidi contamination in this chat's stored bubbles.

The chat's bubbles live in Cursor's global ``cursorDiskKV`` table, one row
per bubble, keyed ``bubbleId:<chatId>:<bubbleId>``.  Every one of them is
replayed into each request, so a single right-to-left character in one
bubble wedges the whole conversation.

This script finds the bubbles that carry the offending characters and
rewrites them with the characters removed.

It prints only counts and codepoints -- never the offending text, because
printing it would poison the conversation that is running this script.

Usage:
    python scripts/repair_chat_bubbles.py --dry-run
    python scripts/repair_chat_bubbles.py --apply
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
from collections import Counter
from pathlib import Path

BASE = Path(os.path.expanduser(r"~\AppData\Roaming\Cursor\User\globalStorage"))
DB = BASE / "state.vscdb"

CHAT_ID = "20d9fb7d-4124-4897-84ab-bca1081c8be2"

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

STRIP = BIDI_CONTROLS | INVISIBLE_FORMATS


def is_offending(ch: str) -> bool:
    cp = ord(ch)
    if cp in STRIP:
        return True
    return any(low <= cp <= high for low, high in RTL_RANGES)


def clean(text: str) -> tuple[str, Counter]:
    counts: Counter = Counter()
    out = []
    for ch in text:
        if is_offending(ch):
            counts[ord(ch)] += 1
            continue
        out.append(ch)
    return "".join(out), counts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="actually write the fix")
    parser.add_argument("--chat-id", default=CHAT_ID)
    args = parser.parse_args()

    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    rows = con.execute(
        "SELECT key, value FROM cursorDiskKV WHERE key LIKE ?",
        (f"bubbleId:{args.chat_id}:%",),
    ).fetchall()
    print(f"bubbles of chat {args.chat_id}: {len(rows)}")

    dirty = []
    total_counts: Counter = Counter()
    for key, value in rows:
        if not isinstance(value, str):
            continue
        cleaned, counts = clean(value)
        if counts:
            dirty.append((key, value, cleaned))
            total_counts.update(counts)

    print(f"bubbles carrying offending characters: {len(dirty)}")
    if total_counts:
        for cp, n in sorted(total_counts.items()):
            print(f"   U+{cp:04X}  x{n}")

    if not dirty:
        print("nothing to repair")
        return
    if not args.apply:
        print("\ndry run -- nothing written.  Re-run with --apply to repair.")
        return

    # Write through a fresh connection so the WAL is handled correctly.
    con.close()
    con = sqlite3.connect(DB)
    con.execute("PRAGMA busy_timeout = 10000")
    for key, old, new in dirty:
        con.execute(
            "UPDATE cursorDiskKV SET value = ? WHERE key = ?", (new, key)
        )
    con.commit()
    print(f"\nrepaired {len(dirty)} bubbles")


if __name__ == "__main__":
    main()
