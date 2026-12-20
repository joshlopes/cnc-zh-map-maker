#!/usr/bin/env python3
"""Run the self test of a built program and print its report.

The build workflows run this before they keep or publish the exe:

    python tools/exe_self_test.py dist/ZH-Map-Maker.exe

The program gets ``--self-test <folder>``. It makes its window without
showing it, makes a map, checks the map and writes ``self-test.json``. The
Windows program has no console, so this tool prints the report for it.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

TIMEOUT_SECONDS = 300


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    program = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as folder:
        try:
            done = subprocess.run([str(program), "--self-test", folder], timeout=TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            print(f"FAIL: {program.name} did not finish in {TIMEOUT_SECONDS} seconds. It probably shows an error window.")
            return 1
        report_path = Path(folder) / "self-test.json"
        if not report_path.is_file():
            print(f"FAIL: no report, exit code {done.returncode}. {program.name} did not reach the self test.")
            return 1
        text = report_path.read_text(encoding="utf-8")
        print(text)
        report = json.loads(text)
        if "error" in report:
            # The traceback is one JSON string; print it with its line breaks.
            print(report["error"])
        if done.returncode != 0 or not report.get("ok"):
            print(f"FAIL: the self test of {program.name} failed (exit code {done.returncode}).")
            return 1
    print(f"OK: {program.name} starts, makes a valid map and holds the anthropic SDK.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
