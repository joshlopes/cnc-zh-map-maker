#!/usr/bin/env python3
"""Download real community maps for the corpus tests.

The maps come from https://github.com/TheSuperHackers/GeneralsRankedMaps
(MIT license). The tests in tests/test_corpus.py use them when the folder
exists, or when the environment variable ZH_MAP_CORPUS points to it.

Usage:
    python tools/fetch_corpus.py [target dir]      default: maps/corpus
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_URL = "https://github.com/TheSuperHackers/GeneralsRankedMaps.git"
DEFAULT_TARGET = Path(__file__).resolve().parent.parent / "maps" / "corpus"


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_TARGET
    if (target / ".git").exists():
        print(f"{target} exists, updating")
        return subprocess.call(["git", "-C", str(target), "pull", "--ff-only"])
    target.parent.mkdir(parents=True, exist_ok=True)
    return subprocess.call(["git", "clone", "--depth", "1", REPO_URL, str(target)])


if __name__ == "__main__":
    sys.exit(main())
