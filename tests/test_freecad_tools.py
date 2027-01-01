"""Collect the tools/freecad tests in CI.

The FreeCAD scripts live outside the package under tools/freecad. This module
re-exports their tests so pytest (testpaths = ["tests"]) runs the pure-Python
checks; the FreeCAD integration tests skip when freecadcmd is not installed.
"""

from __future__ import annotations

import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parents[1] / "tools" / "freecad"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from test_job1 import *  # noqa: E402,F401,F403
