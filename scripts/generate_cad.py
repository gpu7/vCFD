#!/usr/bin/env python3
"""Generate CAD and named STL patches for a workspace case.

Uses the same generator as the generate_cad_geometry MCP tool.
Mock OpenFOAM mode writes placeholder files and does not need FreeCAD.
"""

from __future__ import annotations

import argparse
import json
import sys

from vcfd.cad.generate import generate_cad_geometry
from vcfd.cad.params import (
    DEFAULT_ANGULAR_DEFLECTION_DEG,
    DEFAULT_LENGTH_M,
    DEFAULT_LINEAR_DEFLECTION_MM,
    DEFAULT_RADIUS_M,
)
from vcfd.config import get_settings
from vcfd.mcp_server.paths import resolve_case_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case_name")
    parser.add_argument("--shape", default="pipe")
    parser.add_argument("--radius-m", type=float, default=DEFAULT_RADIUS_M)
    parser.add_argument("--length-m", type=float, default=DEFAULT_LENGTH_M)
    parser.add_argument("--geometry-name", default=None)
    parser.add_argument(
        "--linear-deflection-mm", type=float, default=DEFAULT_LINEAR_DEFLECTION_MM
    )
    parser.add_argument(
        "--angular-deflection-deg", type=float, default=DEFAULT_ANGULAR_DEFLECTION_DEG
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    try:
        case_dir = resolve_case_dir(settings.cases_root, args.case_name, must_exist=True)
        meta = generate_cad_geometry(
            case_dir,
            settings,
            shape=args.shape,
            radius_m=args.radius_m,
            length_m=args.length_m,
            geometry_name=args.geometry_name,
            linear_deflection_mm=args.linear_deflection_mm,
            angular_deflection_deg=args.angular_deflection_deg,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(meta, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
