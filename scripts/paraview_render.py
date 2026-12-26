#!/usr/bin/env python3
"""Render ParaView PNG presets for an OpenFOAM case.

Examples:
  uv run python scripts/paraview_render.py cases/workspace/pipe1 --preset deliverables
  uv run python scripts/paraview_render.py cases/workspace/pipe1 --preset deliverables --dry-run
"""

from __future__ import annotations

from vcfd.paraview_render import cli_main

if __name__ == "__main__":
    raise SystemExit(cli_main())
