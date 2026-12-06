"""Scan every local store that can replay this chat for bidi contamination.

Cursor can rebuild a request from several places:

* ``state.vscdb`` -> ``cursorDiskKV`` bubbles and composer state
* the agent transcript JSONL under ``~/.cursor/projects``
* ``conversation-search.db``

A bubble that still carries a right-to-left character will wedge the
conversation again, so all of them have to be clean.

Prints counts and codepoints only -- never the offending text.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections import Counter
from pathlib import Path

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


def offending_codepoints(text: str) -> Counter:
    counts: Counter = Counter()
    for ch in text:
        cp = ord(ch)
        if cp in STRIP or any(low <= cp <= high for low, high in RTL_RANGES):
            counts[cp] += 1
    return counts


def report(label: str, counts: Counter) -> None:
    if not counts:
        print(f"{label}: clean")
        return
    print(f"{label}: DIRTY")
    for cp, n in sorted(counts.items()):
        print(f"    U+{cp:04X}  x{n}")


def scan_db() -> None:
    base = Path(os.path.expanduser(r"~\AppData\Roaming\Cursor\User\globalStorage"))
    db = base / "state.vscdb"
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)

    total: Counter = Counter()
    rows = con.execute(
        "SELECT key, value FROM cursorDiskKV WHERE key LIKE ? OR value LIKE ?",
        (f"%{CHAT_ID}%", f"%{CHAT_ID}%"),
    ).fetchall()
    for _key, value in rows:
        if isinstance(value, str):
            total.update(offending_codepoints(value))
    report(f"state.vscdb cursorDiskKV ({len(rows)} rows)", total)

    total = Counter()
    rows = con.execute("SELECT value FROM composerHeaders WHERE composerId = ?", (CHAT_ID,)).fetchall()
    for (value,) in rows:
        if isinstance(value, str):
            total.update(offending_codepoints(value))
    report(f"state.vscdb composerHeaders ({len(rows)} rows)", total)

    total = Counter()
    for (value,) in con.execute("SELECT value FROM ItemTable WHERE value LIKE ?", (f"%{CHAT_ID}%",)):
        if isinstance(value, str):
            total.update(offending_codepoints(value))
    report("state.vscdb ItemTable", total)


def scan_transcripts() -> None:
    root = Path(os.path.expanduser(r"~\.cursor\projects\e-vscode-py-nlp\agent-transcripts"))
    target = root / CHAT_ID
    if not target.exists():
        print("transcripts: not found")
        return
    total: Counter = Counter()
    files = list(target.rglob("*.jsonl"))
    for path in files:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                total.update(offending_codepoints(line))
    report(f"transcripts ({len(files)} files)", total)


def scan_conversation_search() -> None:
    base = Path(os.path.expanduser(r"~\AppData\Roaming\Cursor\User\globalStorage"))
    db = base / "conversation-search.db"
    if not db.exists():
        print("conversation-search.db: not found")
        return
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    total: Counter = Counter()
    for table in tables:
        cols = [r[1] for r in con.execute(f'PRAGMA table_info("{table}")')]
        text_cols = [c for c in cols if c.lower() in ("text", "content", "body", "value", "message", "summary")]
        for col in text_cols:
            try:
                rows = con.execute(f'SELECT "{col}" FROM "{table}"').fetchall()
            except Exception:
                continue
            for (value,) in rows:
                if isinstance(value, str):
                    total.update(offending_codepoints(value))
    report(f"conversation-search.db ({tables})", total)


if __name__ == "__main__":
    scan_db()
    scan_transcripts()
    scan_conversation_search()
