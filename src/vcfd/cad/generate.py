"""Generate CAD and named, meter-scaled STL patches for an OpenFOAM case."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from vcfd.cad.discover import require_freecad_cmd
from vcfd.cad.mock_pipe import write_mock_pipe
from vcfd.cad.params import (
    DEFAULT_ANGULAR_DEFLECTION_DEG,
    DEFAULT_LENGTH_M,
    DEFAULT_LINEAR_DEFLECTION_MM,
    DEFAULT_RADIUS_M,
    validate_cad_params,
)
from vcfd.config import OpenFOAMMode, Settings

GENERATOR_SCRIPT = Path(__file__).resolve().parent / "freecad_generate.py"
CAD_TIMEOUT_SEC = 120


def _assert_inside(case_dir: Path, path: Path) -> Path:
    resolved = path.resolve()
    root = case_dir.resolve()
    if not str(resolved).startswith(str(root) + os.sep) and resolved != root:
        raise ValueError("CAD output path escapes the case directory.")
    return resolved


def _write_params_file(case_dir: Path, payload: dict[str, Any]) -> Path:
    cad_dir = case_dir / "cad"
    cad_dir.mkdir(parents=True, exist_ok=True)
    path = cad_dir / ".generate_params.json"
    _assert_inside(case_dir, path)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def _run_freecad(cmd: str, params_path: Path, case_dir: Path) -> None:
    env = os.environ.copy()
    env["VCFD_CAD_PARAMS"] = str(params_path)
    result = subprocess.run(
        [cmd, str(GENERATOR_SCRIPT)],
        cwd=str(case_dir),
        env=env,
        capture_output=True,
        text=True,
        timeout=CAD_TIMEOUT_SEC,
        check=False,
    )
    if result.returncode != 0:
        tail = (result.stderr or result.stdout or "").strip()[-1500:]
        raise RuntimeError(
            "FreeCADCmd failed while generating CAD geometry."
            + (f" {tail}" if tail else "")
        )


def _load_metadata(case_dir: Path, geometry_name: str) -> dict[str, Any]:
    meta_path = case_dir / "cad" / f"{geometry_name}.json"
    _assert_inside(case_dir, meta_path)
    if not meta_path.is_file():
        raise RuntimeError("CAD generator did not write metadata.")
    data = json.loads(meta_path.read_text(encoding="utf-8"))
    data["metadata_path"] = str(meta_path)
    for key in ("fcstd_path", "step_path"):
        _assert_inside(case_dir, Path(data[key]))
        if not Path(data[key]).is_file():
            raise RuntimeError(f"CAD generator did not write {key}.")
    for patch, stl in data.get("stl_paths", {}).items():
        stl_path = Path(stl)
        _assert_inside(case_dir, stl_path)
        if not stl_path.is_file():
            raise RuntimeError(f"CAD generator did not write {patch}.stl.")
    return data


def generate_cad_geometry(
    case_dir: Path,
    settings: Settings,
    *,
    shape: str = "pipe",
    radius_m: float = DEFAULT_RADIUS_M,
    length_m: float = DEFAULT_LENGTH_M,
    geometry_name: str | None = None,
    linear_deflection_mm: float = DEFAULT_LINEAR_DEFLECTION_MM,
    angular_deflection_deg: float = DEFAULT_ANGULAR_DEFLECTION_DEG,
) -> dict[str, Any]:
    """Write CAD archives and named meter-scaled STLs into an existing case."""
    name = geometry_name or case_dir.name
    params = validate_cad_params(
        shape=shape,
        radius_m=radius_m,
        length_m=length_m,
        geometry_name=name,
        linear_deflection_mm=linear_deflection_mm,
        angular_deflection_deg=angular_deflection_deg,
    )
    case_dir = case_dir.resolve()
    use_mock = settings.openfoam_mode == OpenFOAMMode.MOCK
    if use_mock:
        return write_mock_pipe(
            case_dir,
            geometry_name=str(params["geometry_name"]),
            radius_m=float(params["radius_m"]),
            length_m=float(params["length_m"]),
            linear_deflection_mm=float(params["linear_deflection_mm"]),
            angular_deflection_deg=float(params["angular_deflection_deg"]),
        )

    cmd = require_freecad_cmd(settings.freecad_cmd)
    payload = {
        "case_dir": str(case_dir),
        **params,
    }
    params_path = _write_params_file(case_dir, payload)
    _run_freecad(cmd, params_path, case_dir)
    meta = _load_metadata(case_dir, str(params["geometry_name"]))
    meta["mock"] = False
    meta["freecad_cmd"] = cmd
    return meta
