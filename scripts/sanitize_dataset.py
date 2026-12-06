"""Remove invisible/bidi control characters from an existing dataset file.

Used to repair datasets that were built before ``src/text_safety.py`` existed.
The rewrite preserves sample ids, labels and order; only the offending
characters are removed.

The file is processed line by line and only lines that actually contain a
control character are parsed and rewritten, so a multi-hundred-megabyte
dataset is handled without loading it into memory.

Usage:
    python scripts/sanitize_dataset.py data/processed/realllm_labeled.jsonl
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.text_safety import clean_value, find_invisible  # noqa: E402


def sanitize(path: Path) -> int:
    """Rewrite ``path`` without control characters; return how many were removed."""
    removed = 0
    # Write to a temporary file first so a crash cannot truncate the dataset.
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp"
    ) as out:
        tmp_path = Path(out.name)
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if not stripped:
                    continue
                if not any(ord(ch) in _TARGETS for ch in stripped):
                    # The common case: nothing to do, keep the line verbatim.
                    out.write(stripped + "\n")
                    continue
                record = json.loads(stripped)
                removed += len(find_invisible(json.dumps(record, ensure_ascii=False)))
                out.write(json.dumps(clean_value(record), ensure_ascii=False) + "\n")
    tmp_path.replace(path)
    return removed


# Fast membership test for the characters we care about.
_TARGETS = frozenset(
    {0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0x061C, 0xFEFF}
    | set(range(0x202A, 0x202F))
    | set(range(0x2066, 0x206A))
)


def main() -> None:
    if len(sys.argv) < 2:
        print("usage: python scripts/sanitize_dataset.py <file> [<file> ...]")
        raise SystemExit(2)
    for name in sys.argv[1:]:
        path = Path(name)
        if not path.is_file():
            print(f"skip (not a file): {path}")
            continue
        removed = sanitize(path)
        print(f"{path}: removed {removed} control characters")


if __name__ == "__main__":
    main()
