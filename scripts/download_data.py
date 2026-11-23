"""Re-clone CodeHalu if third_party is missing."""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "third_party" / "CodeHalu"
REPO = "https://github.com/yuchen814/CodeHalu.git"


def main() -> None:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    if (TARGET / "benchmarks").exists():
        print(f"already present: {TARGET}")
        return
    subprocess.run(["git", "clone", "--depth", "1", REPO, str(TARGET)], check=True)
    print(f"cloned into {TARGET}")


if __name__ == "__main__":
    main()
