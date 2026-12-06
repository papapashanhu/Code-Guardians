"""Find bidi control characters in a conversation transcript.

The transcript jsonl stores control characters as escaped sequences, so the
file has to be parsed with ``json.loads`` before the characters can be seen.

Usage: python scripts/find_payload_bidi.py <transcript.jsonl>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BIDI = {
    0x061C: "ALM", 0x200E: "LRM", 0x200F: "RLM",
    0x202A: "LRE", 0x202B: "RLE", 0x202C: "PDF", 0x202D: "LRO", 0x202E: "RLO",
    0x2066: "LRI", 0x2067: "RLI", 0x2068: "FSI", 0x2069: "PDI",
    0xFEFF: "BOM", 0x200B: "ZWSP", 0x200C: "ZWNJ", 0x200D: "ZWJ",
}


def walk(node, path, hits, sink):
    if isinstance(node, str):
        for ch in node:
            cp = ord(ch)
            if cp in BIDI:
                hits.setdefault(cp, []).append(path)
                if len(sink) < 40:
                    idx = node.index(ch)
                    sink.append(
                        f"    U+{cp:04X} {BIDI[cp]:5} in {path}  ctx={ascii(node[max(0, idx - 60):idx + 60])}"
                    )
    elif isinstance(node, list):
        for i, item in enumerate(node):
            walk(item, f"{path}[{i}]", hits, sink)
    elif isinstance(node, dict):
        for key, value in node.items():
            walk(value, f"{path}.{key}", hits, sink)


def main() -> None:
    path = Path(sys.argv[1])
    print(f"transcript: {path}")

    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        hits: dict[int, list[str]] = {}
        sink: list[str] = []
        walk(obj, f"line{lineno}", hits, sink)
        if hits:
            role = obj.get("role", "?")
            print(f"\n=== line {lineno} role={role} ===")
            for cp, paths in sorted(hits.items()):
                print(f"  U+{cp:04X} {BIDI[cp]:5} x{len(paths)}")
            for row in sink:
                print(row)


if __name__ == "__main__":
    main()
