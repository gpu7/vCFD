"""Rewrite gmshToFoam boundary types so walls is a wall patch."""

from __future__ import annotations

import re
from pathlib import Path

_PATCH_BLOCK = re.compile(
    r"(?P<head>^[ \t]*(?P<name>[A-Za-z0-9_]+)\s*\{)(?P<body>.*?)(?P<tail>^[ \t]*\})",
    re.MULTILINE | re.DOTALL,
)
_TYPE_PATCH = re.compile(r"^([ \t]*type[ \t]+)patch(\s*;)", re.MULTILINE)


def set_walls_patch_type_wall(boundary_path: Path) -> list[str]:
    """Set the walls patch type from patch to wall. Return updated patch names."""
    if not boundary_path.is_file():
        raise FileNotFoundError(
            f"constant/polyMesh/boundary is missing after gmshToFoam: {boundary_path}"
        )
    text = boundary_path.read_text(encoding="utf-8", errors="replace")
    updated: list[str] = []

    def _replace(match: re.Match[str]) -> str:
        name = match.group("name")
        body = match.group("body")
        if name != "walls":
            return match.group(0)
        new_body, count = _TYPE_PATCH.subn(r"\1wall\2", body, count=1)
        if count:
            updated.append(name)
            return f"{match.group('head')}{new_body}{match.group('tail')}"
        return match.group(0)

    new_text = _PATCH_BLOCK.sub(_replace, text)
    if updated:
        boundary_path.write_text(new_text, encoding="utf-8")
    return updated


def mock_gmsh_boundary() -> str:
    """Boundary file gmshToFoam would write: every 2-D group is type patch."""
    return """FoamFile
{
    version     2.0;
    format      ascii;
    class       polyBoundaryMesh;
    object      boundary;
}
// * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * //

3
(
    inlet
    {
        type            patch;
        nFaces          1;
        startFace       4;
    }
    outlet
    {
        type            patch;
        nFaces          1;
        startFace       5;
    }
    walls
    {
        type            patch;
        nFaces          2;
        startFace       6;
    }
)

// ************************************************************************* //
"""
