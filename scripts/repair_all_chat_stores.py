"""Repair every local store that can replay this chat -- fast path.

The naive per-character Python loop over 3 GB of JSON blobs takes many
minutes.  ``str.translate`` with a prebuilt lookup table does the same
work at C speed, so the whole scan finishes in seconds.

Stores that can replay this chat:

* ``state.vscdb`` -> ``cursorDiskKV`` bubbles, ``ItemTable``, ``composerHeaders``
* the agent transcript JSONL under ``~/.cursor/projects``
* ``conversation-search.db``

Usage:
    python scripts/repair_all_chat_stores.py          # report only
    python scripts/repair_all_chat_stores.py --apply  # repair
"""

from __future__ import annotations

import argparse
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

# Lookup table for str.translate: every offending codepoint maps to None,
# which makes translate delete it.
TABLE: dict[int, None] = {cp: None for cp in BIDI_CONTROLS | INVISIBLE_FORMATS}
for _low, _high in RTL_RANGES:
    for _cp in range(_low, _high + 1):
        TABLE[_cp] = None

_GLOBAL = Path(os.path.expanduser(r"~\AppData\Roaming\Cursor\User\globalStorage"))
PROJECTS = Path(os.path.expanduser(r"~\.cursor\projects"))


def counts_of(text: str) -> Counter:
    counts: Counter = Counter()
    for ch in text:
        if ord(ch) in TABLE:
            counts[ord(ch)] += 1
    return counts


def show(label: str, counts: Counter, changed: int) -> None:
    if not counts and not changed:
        print(f"{label}: clean")
        return
    print(f"{label}: {changed} records changed")
    for cp, n in sorted(counts.items()):
        print(f"    U+{cp:04X}  x{n}")


def repair_table(
    db_path: Path,
    table: str,
    key_col: str,
    value_col: str,
    apply: bool,
) -> None:
    if not db_path.exists():
        print(f"{db_path.name}: not found")
        return
    read = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    read.execute("PRAGMA busy_timeout = 15000")
    try:
        rows = read.execute(
            f'SELECT "{key_col}", "{value_col}" FROM "{table}"'
        ).fetchall()
    except Exception as exc:
        print(f"{db_path.name}.{table}: {exc}")
        read.close()
        return
    read.close()

    total: Counter = Counter()
    pending = []
    for key, value in rows:
        if not isinstance(value, str):
            continue
        new = value.translate(TABLE)
        if new != value:
            total.update(counts_of(value))
            pending.append((new, key))

    show(f"{db_path.name}.{table} ({len(rows)} rows)", total, len(pending))
    if not apply or not pending:
        return

    write = sqlite3.connect(db_path)
    write.execute("PRAGMA busy_timeout = 15000")
    write.executemany(
        f'UPDATE "{table}" SET "{value_col}" = ? WHERE "{key_col}" = ?',
        pending,
    )
    write.commit()
    write.close()


def repair_transcripts(apply: bool) -> None:
    root = PROJECTS / "e-vscode-py-nlp" / "agent-transcripts" / CHAT_ID
    if not root.exists():
        print("transcripts: not found")
        return
    files = list(root.rglob("*.jsonl"))
    total: Counter = Counter()
    changed_files = 0
    for path in files:
        original = path.read_text(encoding="utf-8")
        new = original.translate(TABLE)
        if new != original:
            total.update(counts_of(original))
            changed_files += 1
            if apply:
                path.write_text(new, encoding="utf-8")
    show(f"transcripts ({len(files)} files)", total, changed_files)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    apply = args.apply

    state = _GLOBAL / "state.vscdb"
    repair_table(state, "cursorDiskKV", "key", "value", apply)
    repair_table(state, "ItemTable", "key", "value", apply)
    repair_table(state, "composerHeaders", "composerId", "value", apply)

    search = _GLOBAL / "conversation-search.db"
    if search.exists():
        read = sqlite3.connect(f"file:{search}?mode=ro", uri=True)
        tables = [r[0] for r in read.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        read.close()
        for table in tables:
            probe = sqlite3.connect(f"file:{search}?mode=ro", uri=True)
            cols = [r[1] for r in probe.execute(f'PRAGMA table_info("{table}")')]
            probe.close()
            for col in cols:
                if col.lower() in ("text", "content", "body", "value", "message", "summary"):
                    repair_table(search, table, "rowid", col, apply)
                    break

    repair_transcripts(apply)


if __name__ == "__main__":
    main()
