"""Locate this chat's conversation state in Cursor's global database.

The chat's history is what gets replayed into every request.  If it is
stored locally, the offending characters can be found -- and removed --
without opening a new chat.

This script only reports; it never writes.  The database is 3 GB, so the
scan is done in chunks and only the keys of interest are printed.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

BASE = Path(os.path.expanduser(r"~\AppData\Roaming\Cursor\User\globalStorage"))
DB = BASE / "state.vscdb"

# The chat id we are trying to repair, and the project it belongs to.
CHAT_HINTS = ("20d9fb7d-4124-4897-84ab-bca1081c8be2", "e-vscode-py-nlp")


def main() -> None:
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    print(f"tables: {tables}\n")

    for table in tables:
        try:
            cols = [r[1] for r in con.execute(f'PRAGMA table_info("{table}")')]
        except Exception as exc:
            print(f"{table}: {exc}")
            continue
        print(f"=== {table} ===")
        print(f"   columns: {cols}")

        key_col = next((c for c in cols if c.lower() in ("key", "id", "name")), None)
        if not key_col:
            # Print a sample of whatever columns exist.
            try:
                for row in con.execute(f'SELECT * FROM "{table}" LIMIT 3'):
                    print("   sample:", [str(v)[:60] for v in row])
            except Exception as exc:
                print(f"   {exc}")
            print()
            continue

        try:
            rows = con.execute(
                f'SELECT "{key_col}" FROM "{table}"'
            ).fetchall()
        except Exception as exc:
            print(f"   {exc}\n")
            continue

        hits = [r[0] for r in rows if r[0] and any(h in str(r[0]) for h in CHAT_HINTS)]
        print(f"   rows: {len(rows)}, matching our chat: {len(hits)}")
        for h in hits[:10]:
            print(f"     {str(h)[:120]}")
        print()


if __name__ == "__main__":
    main()
