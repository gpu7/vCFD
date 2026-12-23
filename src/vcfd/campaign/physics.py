"""Reject cases that are outside the campaign physics envelope."""

from __future__ import annotations

import re
from pathlib import Path

_APPLICATION = re.compile(r"^\s*application\s+([^;]+);", re.MULTILINE)
_DDT = re.compile(r"default\s+(\S+)\s*;")
_SIMTYPE = re.compile(r"simulationType\s+(\S+)\s*;")
_EMPTY = re.compile(r"\btype\s+empty\s*;")
_WEDGE = re.compile(r"\btype\s+wedge\s*;")


class PhysicsError(ValueError):
    """The case is not 3-D steady laminar simpleFoam internal airflow."""


def _read(path: Path) -> str:
    if not path.is_file():
        raise PhysicsError(f"Missing {path.name} at {path}.")
    return path.read_text(encoding="utf-8", errors="replace")


def inspect_physics(case_dir: Path) -> dict[str, str | bool]:
    """Return the physics facts the campaign guard checks."""
    control = _read(case_dir / "system" / "controlDict")
    schemes = _read(case_dir / "system" / "fvSchemes")
    turbulence = _read(case_dir / "constant" / "turbulenceProperties")
    velocity = _read(case_dir / "0" / "U")
    block = _read(case_dir / "system" / "blockMeshDict")
    app_match = _APPLICATION.search(control)
    application = app_match.group(1).strip() if app_match else ""
    ddt_block = schemes.split("ddtSchemes", 1)[-1]
    ddt_match = _DDT.search(ddt_block)
    ddt = ddt_match.group(1) if ddt_match else ""
    sim_match = _SIMTYPE.search(turbulence)
    simulation = sim_match.group(1).rstrip(";") if sim_match else ""
    empty = bool(_EMPTY.search(velocity) or _EMPTY.search(block))
    wedge = bool(_WEDGE.search(velocity) or _WEDGE.search(block))
    has_inlet = "inlet" in velocity
    has_outlet = "outlet" in velocity
    has_wall = "noSlip" in velocity or "wall" in block
    return {
        "application": application,
        "ddt": ddt,
        "simulationType": simulation,
        "empty_patch": empty,
        "wedge_patch": wedge,
        "has_inlet": has_inlet,
        "has_outlet": has_outlet,
        "has_wall": has_wall,
    }


def assert_campaign_physics(case_dir: Path) -> dict[str, str | bool]:
    """Raise PhysicsError unless the case is 3-D steady laminar simpleFoam."""
    facts = inspect_physics(case_dir)
    problems: list[str] = []
    if facts["application"] != "simpleFoam":
        problems.append(f"application is {facts['application']!r}, not simpleFoam")
    if facts["ddt"] != "steadyState":
        problems.append(f"ddt default is {facts['ddt']!r}, not steadyState")
    if facts["simulationType"] != "laminar":
        problems.append(f"simulationType is {facts['simulationType']!r}, not laminar")
    if facts["empty_patch"]:
        problems.append("an empty patch is present, so the mesh is not 3-D")
    if facts["wedge_patch"]:
        problems.append("a wedge patch is present, so the mesh is not a full 3-D volume")
    if not (facts["has_inlet"] and facts["has_outlet"] and facts["has_wall"]):
        problems.append("internal airflow needs inlet, outlet, and wall boundaries")
    if problems:
        raise PhysicsError("Campaign physics check failed: " + "; ".join(problems) + ".")
    return facts
