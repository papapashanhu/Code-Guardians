"""Inspect the Cursor workspace state database for chat data.

The chat's conversation state is what gets replayed into every request.
If it lives in the workspace database, it can be inspected -- and
possibly repaired -- without opening a new chat.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

BASE = Path(
    os.path.expanduser(
        r"~\AppData\Roaming\Cursor\User\workspaceStorage\2c3af85e030614c3d536291dcd0cc79c"
    )
)
DB = BASE / "state.vscdb"


def main() -> None:
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    print(f"tables: {con.execute('SELECT name FROM sqlite_master WHERE type=\"table\"').fetchall()}")
    for (table,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        try:
            rows = con.execute(f'SELECT key, length(value) FROM "{table}"').fetchall()
        except Exception as exc:
            print(f"  {table}: {exc}")
            continue
        print(f"\n{table}: {len(rows)} rows")
        for key, length in sorted(rows, key=lambda r: -(r[1] or 0))[:15]:
            print(f"   {length:>9}  {key[:100]}")


if __name__ == "__main__":
    main()
