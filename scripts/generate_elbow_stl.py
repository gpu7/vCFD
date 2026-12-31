#!/usr/bin/env python3
"""Regenerate the independent 90-degree elbow STL patches in metres."""

from __future__ import annotations

import argparse
from pathlib import Path

from vcfd.cad.elbow import ElbowSpec, write_elbow_stls

REPO = Path(__file__).resolve().parents[1]
DEFAULT_DEST = (
    REPO / "cases" / "projects" / "laminar-elbow-90-3d" / "constant" / "triSurface"
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dest",
        type=Path,
        default=DEFAULT_DEST,
        help="Directory for inlet.stl, outlet.stl, and walls.stl",
    )
    args = parser.parse_args()
    counts = write_elbow_stls(args.dest, ElbowSpec())
    print(f"Wrote elbow STLs to {args.dest}")
    for name, count in counts.items():
        print(f"  {name}.stl: {count} triangles")


if __name__ == "__main__":
    main()
