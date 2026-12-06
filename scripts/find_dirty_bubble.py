"""Find the exact bubble that carries an offending character.

Prints the bubble key and a fully escaped context window -- never the
raw text, because the raw text is what poisons the conversation.
"""

from __future__ import annotations

import os
import sqlite3
from collections import Counter
from pathlib import Path

CHAT_ID = "20d9fb7d-4124-4897-84ab-bca1081c8be2"
DB = Path(os.path.expanduser(r"~\AppData\Roaming\Cursor\User\globalStorage\state.vscdb"))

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
TABLE: dict[int, None] = {cp: None for cp in BIDI_CONTROLS | INVISIBLE_FORMATS}
for _low, _high in RTL_RANGES:
    for _cp in range(_low, _high + 1):
        TABLE[_cp] = None


def main() -> None:
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    rows = con.execute(
        "SELECT key, value FROM cursorDiskKV WHERE key LIKE ?",
        (f"bubbleId:{CHAT_ID}:%",),
    ).fetchall()
    con.close()

    for key, value in rows:
        if not isinstance(value, str):
            continue
        new = value.translate(TABLE)
        if new == value:
            continue
        counts: Counter = Counter()
        for ch in value:
            if ord(ch) in TABLE:
                counts[ord(ch)] += 1
        print(f"key: {key}")
        print(f"   length: {len(value)}")
        for cp, n in sorted(counts.items()):
            print(f"   U+{cp:04X}  x{n}")
        idx = next(i for i, ch in enumerate(value) if ord(ch) in TABLE)
        window = value[max(0, idx - 120): idx + 120]
        print(f"   context: {ascii(window)}")


if __name__ == "__main__":
    main()
