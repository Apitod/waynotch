#!/usr/bin/env python3
"""Import smoke test for the GTK layer.

The unit test suite deliberately avoids ``gi`` so it can run anywhere. This
script is the opposite: it checks that every GTK-dependent module still
imports when a real toolkit is present. Run it in CI (under Xvfb) and locally
after touching UI code.

    python3 tools/smoke_import.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

MODULES = (
    "waynotch.app",
    "waynotch.surface",
    "waynotch.ui.island",
    "waynotch.ui.pages",
    "waynotch.backends.mpris",
    "waynotch.backends.system",
)


def main() -> int:
    failures: list[tuple[str, str]] = []
    for name in MODULES:
        try:
            __import__(name)
        except Exception as exc:  # noqa: BLE001 - report, do not raise
            failures.append((name, f"{type(exc).__name__}: {exc}"))
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")
        else:
            print(f"ok   {name}")

    if failures:
        print(f"\n{len(failures)} module(s) failed to import", file=sys.stderr)
        return 1
    print("\nall GTK modules import cleanly")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
