"""Detect and prepare OpenFOAM snappyHexMesh cases."""

from __future__ import annotations

import json
import re
from pathlib import Path

SNAPPY_DICT = Path("system") / "snappyHexMeshDict"
FEATURE_DICT = Path("system") / "surfaceFeatureExtractDict"
BLOCK_DICT = Path("system") / "blockMeshDict"
TRI_SURFACE = Path("constant") / "triSurface"

PIPE_STL_NAMES = ("inlet.stl", "outlet.stl", "walls.stl")
PIPE_X_PAD_M = 0.2
PIPE_RADIAL_PAD_M = 0.1
DEFAULT_PIPE_CELLS = (40, 10, 10)

_STL_TOKEN = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*\.stl)")
_SAFE_STL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.stl$")
_HEX_CELLS = re.compile(
    r"hex\s*\([^)]+\)\s*\(\s*(\d+)\s+(\d+)\s+(\d+)\s*\)",
    re.IGNORECASE,
)
_LOCATION = re.compile(r"locationInMesh\s+\([^)]+\)")
_YAML_RADIUS = re.compile(r"^(\s*radius_m:\s*)([0-9.eE+-]+)\s*$", re.MULTILINE)
_YAML_DIAMETER = re.compile(r"^(\s*diameter_m:\s*)([0-9.eE+-]+)\s*$", re.MULTILINE)
_YAML_LENGTH = re.compile(r"^(\s*length_m:\s*)([0-9.eE+-]+)\s*$", re.MULTILINE)
_YAML_X = re.compile(r"^(\s*x_m:\s*)\[[^\]]*\]\s*$", re.MULTILINE)


def has_snappy_hex_mesh(case_dir: Path) -> bool:
    """True when the case is set up for snappyHexMesh."""
    return (case_dir / SNAPPY_DICT).is_file()


def referenced_stl_names(case_dir: Path) -> list[str]:
    """STL file names mentioned in snappyHexMeshDict, in first-seen order."""
    path = case_dir / SNAPPY_DICT
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8", errors="replace")
    names: list[str] = []
    seen: set[str] = set()
    for match in _STL_TOKEN.finditer(text):
        name = match.group(1)
        if name in seen:
            continue
        seen.add(name)
        names.append(name)
    return names


def _binary_stl_has_triangles(data: bytes) -> bool:
    """True when *data* is a binary STL with a matching triangle count."""
    if len(data) < 84:
        return False
    n_tri = int.from_bytes(data[80:84], "little")
    return n_tri > 0 and len(data) == 84 + 50 * n_tri


def _stl_is_nonempty(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size <= 0:
        return False
    data = path.read_bytes()
    text = data.decode("utf-8", errors="replace")
    if "facet" in text or "solid" in text.lower():
        return True
    return _binary_stl_has_triangles(data)


def require_snappy_surfaces(case_dir: Path) -> list[str]:
    """Return the STL names snappyHexMesh needs, or raise a speakable error."""
    tri = case_dir / TRI_SURFACE
    referenced = referenced_stl_names(case_dir)
    missing: list[str] = []
    if referenced:
        for name in referenced:
            if not _SAFE_STL.fullmatch(name):
                raise ValueError(
                    f"snappyHexMeshDict references an unsafe STL name '{name}'."
                )
            if not _stl_is_nonempty(tri / name):
                missing.append(name)
        if missing:
            listed = ", ".join(missing)
            raise ValueError(
                "Case has system/snappyHexMeshDict but is missing STL surfaces "
                f"in constant/triSurface/ ({listed}). Run generate_cad_geometry first."
            )
        return referenced

    present = []
    if tri.is_dir():
        present = sorted(
            p.name for p in tri.iterdir() if p.suffix.lower() == ".stl" and _stl_is_nonempty(p)
        )
    if not present:
        raise ValueError(
            "Case has system/snappyHexMeshDict but constant/triSurface/ has no STL files. "
            "Run generate_cad_geometry first."
        )
    return present


ALLOWED_MESHERS = ("auto", "blockMesh", "snappyHexMesh", "gmsh")


def resolve_mesher(case_dir: Path, mesher: str = "auto") -> str:
    """Return the mesher that will run. auto keeps the previous dispatch."""
    key = (mesher or "auto").strip()
    if key not in ALLOWED_MESHERS:
        allowed = ", ".join(ALLOWED_MESHERS)
        raise ValueError(f"Unsupported mesher '{mesher}'. Use one of: {allowed}.")
    if key == "auto":
        return "snappyHexMesh" if has_snappy_hex_mesh(case_dir) else "blockMesh"
    if key == "snappyHexMesh" and not has_snappy_hex_mesh(case_dir):
        raise ValueError(
            "mesher='snappyHexMesh' requires system/snappyHexMeshDict. "
            "Use mesher='blockMesh' or mesher='auto' for blockMesh-only cases."
        )
    return key


def mesh_commands(case_dir: Path, mesher: str = "auto") -> list[list[str]]:
    """OpenFOAM argv lists for meshing this case.

    Cases without snappyHexMeshDict stay on blockMesh only. CAD/STL cases run
    blockMesh, then surfaceFeatureExtract when that dictionary exists, then
    snappyHexMesh -overwrite. mesher='blockMesh' forces blockMesh even when a
    snappy dictionary is present. mesher='gmsh' is handled outside this helper.
    """
    resolved = resolve_mesher(case_dir, mesher)
    if resolved == "gmsh":
        raise ValueError("gmsh meshing is not an OpenFOAM-only command sequence.")
    if resolved == "blockMesh":
        return [["blockMesh"]]
    require_snappy_surfaces(case_dir)
    steps: list[list[str]] = [["blockMesh"]]
    if (case_dir / FEATURE_DICT).is_file():
        steps.append(["surfaceFeatureExtract"])
    steps.append(["snappyHexMesh", "-overwrite"])
    return steps


def mesh_shell(steps: list[list[str]]) -> str:
    """Join mesh steps for a single bash -lc invocation. Steps are internal."""
    parts = [" ".join(args) for args in steps]
    return " && ".join(parts)


def is_pipe_cad_snappy_case(case_dir: Path) -> bool:
    """True when snappyHexMeshDict names the CAD pipe patches."""
    if not has_snappy_hex_mesh(case_dir):
        return False
    names = set(referenced_stl_names(case_dir))
    return set(PIPE_STL_NAMES).issubset(names)


def _existing_cells(case_dir: Path) -> tuple[int, int, int]:
    path = case_dir / BLOCK_DICT
    if not path.is_file():
        return DEFAULT_PIPE_CELLS
    match = _HEX_CELLS.search(path.read_text(encoding="utf-8", errors="replace"))
    if not match:
        return DEFAULT_PIPE_CELLS
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def render_pipe_block_mesh(
    radius_m: float,
    length_m: float,
    cells: tuple[int, int, int] = DEFAULT_PIPE_CELLS,
) -> str:
    """Background Cartesian box enclosing a +X pipe from x=0 to x=length."""
    x0 = -PIPE_X_PAD_M
    x1 = length_m + PIPE_X_PAD_M
    half = radius_m + PIPE_RADIAL_PAD_M
    nx, ny, nz = cells
    return f"""FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      blockMeshDict;
}}
// Background hex mesh for snappyHexMesh of a CAD pipe.
// Pipe axis +X from x=0 to x={length_m:g} m, radius {radius_m:g} m.
// Box padding: {PIPE_X_PAD_M:g} m in x, {PIPE_RADIAL_PAD_M:g} m beyond the radius.

scale 1;

vertices
(
    ({x0:g} {-half:g} {-half:g})
    ({x1:g} {-half:g} {-half:g})
    ({x1:g} {half:g} {-half:g})
    ({x0:g} {half:g} {-half:g})
    ({x0:g} {-half:g} {half:g})
    ({x1:g} {-half:g} {half:g})
    ({x1:g} {half:g} {half:g})
    ({x0:g} {half:g} {half:g})
);

blocks
(
    hex (0 1 2 3 4 5 6 7) ({nx} {ny} {nz}) simpleGrading (1 1 1)
);

boundary
(
    background
    {{
        type patch;
        faces
        (
            (0 3 2 1)
            (4 5 6 7)
            (0 1 5 4)
            (3 7 6 2)
            (0 4 7 3)
            (1 2 6 5)
        );
    }}
);
"""


def fit_pipe_cad_background(
    case_dir: Path,
    *,
    radius_m: float,
    length_m: float,
) -> dict[str, float | list[float] | tuple[int, int, int]] | None:
    """Resize the CAD-pipe background box and locationInMesh to the STL pipe.

    No-op unless the case is a pipe CAD snappy case. Returns the fitted box
    when dictionaries were updated.
    """
    if not is_pipe_cad_snappy_case(case_dir):
        return None
    if radius_m <= 0 or length_m <= 0:
        raise ValueError("Pipe radius_m and length_m must be positive to fit the mesh.")

    cells = _existing_cells(case_dir)
    block_path = case_dir / BLOCK_DICT
    block_path.write_text(
        render_pipe_block_mesh(radius_m, length_m, cells),
        encoding="utf-8",
    )

    location = (length_m / 2.0, 0.0, 0.0)
    snap_path = case_dir / SNAPPY_DICT
    snap_text = snap_path.read_text(encoding="utf-8")
    replacement = f"locationInMesh ({location[0]:g} {location[1]:g} {location[2]:g})"
    if _LOCATION.search(snap_text):
        snap_text = _LOCATION.sub(replacement, snap_text, count=1)
    else:
        snap_text = snap_text.rstrip() + f"\n{replacement};\n"
    snap_path.write_text(snap_text, encoding="utf-8")

    yaml_path = case_dir / "case.yaml"
    if yaml_path.is_file():
        yaml_text = yaml_path.read_text(encoding="utf-8")
        yaml_text = _YAML_RADIUS.sub(rf"\g<1>{radius_m:g}", yaml_text)
        yaml_text = _YAML_DIAMETER.sub(rf"\g<1>{(2.0 * radius_m):g}", yaml_text)
        yaml_text = _YAML_LENGTH.sub(rf"\g<1>{length_m:g}", yaml_text)
        yaml_text = _YAML_X.sub(rf"\g<1>[0, {length_m:g}]", yaml_text)
        yaml_path.write_text(yaml_text, encoding="utf-8")

    half = radius_m + PIPE_RADIAL_PAD_M
    return {
        "radius_m": radius_m,
        "length_m": length_m,
        "location_in_mesh": [location[0], location[1], location[2]],
        "box_min": [-PIPE_X_PAD_M, -half, -half],
        "box_max": [length_m + PIPE_X_PAD_M, half, half],
        "cells": cells,
    }


def fit_pipe_cad_background_from_case(case_dir: Path) -> dict | None:
    """Fit the background from cad/*.json when a resized pipe was generated."""
    if not is_pipe_cad_snappy_case(case_dir):
        return None
    cad_dir = case_dir / "cad"
    if not cad_dir.is_dir():
        return None
    metas = sorted(cad_dir.glob("*.json"))
    for meta_path in metas:
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        radius = data.get("radius_m")
        length = data.get("length_m")
        if isinstance(radius, (int, float)) and isinstance(length, (int, float)):
            return fit_pipe_cad_background(
                case_dir,
                radius_m=float(radius),
                length_m=float(length),
            )
    return None
