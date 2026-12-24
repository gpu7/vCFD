"""Mesh a case STEP file with Gmsh and write MSH version 2.2."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from vcfd.cad.gmsh_discover import require_gmsh
from vcfd.config import OpenFOAMMode, Settings

DEFAULT_SCALE_FACTOR = 0.001
GMSH_TIMEOUT_SEC = 180
PATCH_NAMES = ("inlet", "outlet", "walls")
VOLUME_NAME = "fluid"


def _assert_inside(case_dir: Path, path: Path) -> Path:
    resolved = path.resolve()
    root = case_dir.resolve()
    if not str(resolved).startswith(str(root) + os.sep) and resolved != root:
        raise ValueError("Gmsh path escapes the case directory.")
    return resolved


def find_case_step(case_dir: Path, geometry_name: str | None = None) -> Path:
    """Return the jailed STEP path, defaulting to cad/<name>.step."""
    case_dir = case_dir.resolve()
    cad_dir = case_dir / "cad"
    _assert_inside(case_dir, cad_dir)
    name = geometry_name or case_dir.name
    preferred = cad_dir / f"{name}.step"
    if preferred.is_file():
        return _assert_inside(case_dir, preferred)
    steps = sorted(cad_dir.glob("*.step")) if cad_dir.is_dir() else []
    jailed = [_assert_inside(case_dir, path) for path in steps if path.is_file()]
    if len(jailed) == 1:
        return jailed[0]
    if not jailed:
        raise ValueError(
            "No .step file found in cad/. Run generate_cad_geometry first."
        )
    listed = ", ".join(path.name for path in jailed)
    raise ValueError(
        f"Multiple .step files in cad/ ({listed}). Expected cad/{name}.step."
    )


def msh_path_for(case_dir: Path, geometry_name: str | None = None) -> Path:
    name = geometry_name or case_dir.name
    path = case_dir / "cad" / f"{name}.msh"
    return _assert_inside(case_dir, path)


def validate_gmsh_params(
    *,
    scale_factor: float,
    mesh_size_m: float | None,
    mesh_size_min_m: float | None,
    mesh_size_max_m: float | None,
    face_map: dict[str, list[int]] | None,
) -> dict[str, Any]:
    if scale_factor <= 0:
        raise ValueError("scale_factor must be positive.")
    for label, value in (
        ("mesh_size_m", mesh_size_m),
        ("mesh_size_min_m", mesh_size_min_m),
        ("mesh_size_max_m", mesh_size_max_m),
    ):
        if value is not None and value <= 0:
            raise ValueError(f"{label} must be positive.")
    if (
        mesh_size_min_m is not None
        and mesh_size_max_m is not None
        and mesh_size_min_m > mesh_size_max_m
    ):
        raise ValueError("mesh_size_min_m cannot exceed mesh_size_max_m.")
    cleaned_map = None
    if face_map is not None:
        if not isinstance(face_map, dict) or not face_map:
            raise ValueError("face_map must be a non-empty mapping of patch name to surface tags.")
        cleaned_map = {}
        for patch, tags in face_map.items():
            key = str(patch).strip()
            if not key:
                raise ValueError("face_map patch names must be non-empty.")
            if not isinstance(tags, (list, tuple)) or not tags:
                raise ValueError(f"face_map['{key}'] must be a non-empty list of surface tags.")
            cleaned_map[key] = [int(tag) for tag in tags]
    return {
        "scale_factor": float(scale_factor),
        "mesh_size_m": None if mesh_size_m is None else float(mesh_size_m),
        "mesh_size_min_m": None if mesh_size_min_m is None else float(mesh_size_min_m),
        "mesh_size_max_m": None if mesh_size_max_m is None else float(mesh_size_max_m),
        "face_map": cleaned_map,
    }


def write_mock_msh(path: Path, *, geometry_name: str) -> None:
    """Write a minimal valid MSH 2.2 ASCII file for mock / CI runs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(
            [
                "$MeshFormat",
                "2.2 0 8",
                "$EndMeshFormat",
                "$Comments",
                "mock: true",
                f"geometry_name: {geometry_name}",
                "$EndComments",
                "$PhysicalNames",
                "4",
                '2 1 "inlet"',
                '2 2 "outlet"',
                '2 3 "walls"',
                '3 4 "fluid"',
                "$EndPhysicalNames",
                "$Nodes",
                "4",
                "1 0 0 0",
                "2 1 0 0",
                "3 0 1 0",
                "4 0 0 1",
                "$EndNodes",
                "$Elements",
                "5",
                "1 2 2 1 1 1 2 3",
                "2 2 2 2 2 1 2 4",
                "3 2 2 3 3 2 3 4",
                "4 2 2 3 4 1 4 3",
                "5 4 2 4 5 1 2 3 4",
                "$EndElements",
                "",
            ]
        ),
        encoding="utf-8",
    )


def _write_meta(case_dir: Path, payload: dict[str, Any]) -> Path:
    name = str(payload["geometry_name"])
    path = case_dir / "cad" / f"{name}.msh.json"
    _assert_inside(case_dir, path)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def _classify_pipe_surfaces(gmsh_mod: Any) -> dict[str, list[int]]:
    surfaces = gmsh_mod.model.getEntities(2)
    if not surfaces:
        raise RuntimeError("Gmsh found no surfaces in the STEP file.")
    boxes: list[tuple[int, tuple[float, float, float, float, float, float]]] = []
    for dim, tag in surfaces:
        boxes.append((tag, tuple(gmsh_mod.model.getBoundingBox(dim, tag))))
    xmin = min(box[0] for _, box in boxes)
    xmax = max(box[3] for _, box in boxes)
    span = max(xmax - xmin, 1.0e-12)
    tol = max(1.0e-6, 1.0e-4 * span)
    inlet: list[int] = []
    outlet: list[int] = []
    walls: list[int] = []
    for tag, (x0, y0, z0, x1, y1, z1) in boxes:
        dx = x1 - x0
        radial = max(y1 - y0, z1 - z0, 1.0e-12)
        planar = dx <= tol or (dx < 0.25 * radial and dx < 0.05 * span)
        cx = 0.5 * (x0 + x1)
        if planar and abs(cx - xmin) <= max(tol, 0.05 * span):
            inlet.append(tag)
        elif planar and abs(cx - xmax) <= max(tol, 0.05 * span):
            outlet.append(tag)
        else:
            walls.append(tag)
    if not inlet or not outlet or not walls:
        raise RuntimeError(
            "Could not classify STEP surfaces into inlet (min-X cap), "
            "outlet (max-X cap), and walls. Pass face_map for custom CAD."
        )
    return {"inlet": inlet, "outlet": outlet, "walls": walls}


def _apply_physical_groups(
    gmsh_mod: Any,
    groups: dict[str, list[int]],
) -> None:
    for name, tags in groups.items():
        gmsh_mod.model.addPhysicalGroup(2, tags, name=name)
    volumes = [tag for _dim, tag in gmsh_mod.model.getEntities(3)]
    if not volumes:
        raise RuntimeError("Gmsh found no volume in the STEP file.")
    gmsh_mod.model.addPhysicalGroup(3, volumes, name=VOLUME_NAME)


def _set_mesh_sizes(
    gmsh_mod: Any,
    *,
    mesh_size_m: float | None,
    mesh_size_min_m: float | None,
    mesh_size_max_m: float | None,
) -> None:
    size_max = mesh_size_max_m if mesh_size_max_m is not None else mesh_size_m
    size_min = mesh_size_min_m
    if size_max is not None:
        gmsh_mod.option.setNumber("Mesh.MeshSizeMax", size_max)
        gmsh_mod.option.setNumber("Mesh.CharacteristicLengthMax", size_max)
    if size_min is not None:
        gmsh_mod.option.setNumber("Mesh.MeshSizeMin", size_min)
        gmsh_mod.option.setNumber("Mesh.CharacteristicLengthMin", size_min)
    elif mesh_size_m is not None:
        gmsh_mod.option.setNumber("Mesh.MeshSizeMin", mesh_size_m)
        gmsh_mod.option.setNumber("Mesh.CharacteristicLengthMin", mesh_size_m)


def _mesh_with_python_api(
    step_path: Path,
    msh_path: Path,
    *,
    scale_factor: float,
    mesh_size_m: float | None,
    mesh_size_min_m: float | None,
    mesh_size_max_m: float | None,
    face_map: dict[str, list[int]] | None,
) -> dict[str, list[int]]:
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("vcfd")
        gmsh.option.setNumber("Geometry.OCCScaling", scale_factor)
        gmsh.model.occ.importShapes(str(step_path))
        gmsh.model.occ.synchronize()
        groups = face_map if face_map is not None else _classify_pipe_surfaces(gmsh)
        _apply_physical_groups(gmsh, groups)
        _set_mesh_sizes(
            gmsh,
            mesh_size_m=mesh_size_m,
            mesh_size_min_m=mesh_size_min_m,
            mesh_size_max_m=mesh_size_max_m,
        )
        gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
        gmsh.model.mesh.generate(3)
        msh_path.parent.mkdir(parents=True, exist_ok=True)
        gmsh.write(str(msh_path))
        return groups
    finally:
        gmsh.finalize()


def _geo_list(tags: list[int]) -> str:
    return ", ".join(str(tag) for tag in tags)


def write_gmsh_geo(
    geo_path: Path,
    *,
    step_rel: str,
    msh_rel: str,
    scale_factor: float,
    mesh_size_m: float | None,
    mesh_size_min_m: float | None,
    mesh_size_max_m: float | None,
    face_map: dict[str, list[int]] | None,
) -> None:
    """Write a CLI .geo script that loads STEP, classifies faces, and writes MSH 2.2."""
    size_max = mesh_size_max_m if mesh_size_max_m is not None else mesh_size_m
    size_min = mesh_size_min_m if mesh_size_min_m is not None else mesh_size_m
    lines = [
        'SetFactory("OpenCASCADE");',
        f"Geometry.OCCScaling = {scale_factor:.9g};",
        f'Merge "{step_rel}";',
        "Mesh.MshFileVersion = 2.2;",
        "Mesh.Binary = 0;",
    ]
    if size_max is not None:
        lines.append(f"Mesh.CharacteristicLengthMax = {size_max:.9g};")
        lines.append(f"Mesh.MeshSizeMax = {size_max:.9g};")
    if size_min is not None:
        lines.append(f"Mesh.CharacteristicLengthMin = {size_min:.9g};")
        lines.append(f"Mesh.MeshSizeMin = {size_min:.9g};")

    if face_map is not None:
        for name, tags in face_map.items():
            lines.append(f'Physical Surface("{name}") = {{{_geo_list(tags)}}};')
    else:
        lines.extend(
            [
                "s() = Surface{:};",
                "n = #s();",
                "xmin = 1.0e22;",
                "xmax = -1.0e22;",
                "For i In {0:n-1}",
                "  bb() = BoundingBox Surface{s(i)};",
                "  xmin = (bb(0) < xmin) ? bb(0) : xmin;",
                "  xmax = (bb(3) > xmax) ? bb(3) : xmax;",
                "EndFor",
                "span = xmax - xmin;",
                "tol = 1.0e-4 * span;",
                "If (tol < 1.0e-6)",
                "  tol = 1.0e-6;",
                "EndIf",
                "inlet[] = {};",
                "outlet[] = {};",
                "walls[] = {};",
                "For i In {0:n-1}",
                "  bb() = BoundingBox Surface{s(i)};",
                "  dx = bb(3) - bb(0);",
                "  dy = bb(4) - bb(1);",
                "  dz = bb(5) - bb(2);",
                "  cx = 0.5 * (bb(0) + bb(3));",
                "  radial = (dy > dz) ? dy : dz;",
                "  planar = 0;",
                "  If (dx <= tol || (radial > 0 && dx < 0.25 * radial && dx < 0.05 * span))",
                "    planar = 1;",
                "  EndIf",
                "  If (planar && Fabs(cx - xmin) <= 0.05 * span + tol)",
                "    inlet[] += s(i);",
                "  ElseIf (planar && Fabs(cx - xmax) <= 0.05 * span + tol)",
                "    outlet[] += s(i);",
                "  Else",
                "    walls[] += s(i);",
                "  EndIf",
                "EndFor",
                'Physical Surface("inlet") = {inlet[]};',
                'Physical Surface("outlet") = {outlet[]};',
                'Physical Surface("walls") = {walls[]};',
            ]
        )
    lines.extend(
        [
            "v() = Volume{:};",
            'Physical Volume("fluid") = {v()};',
            "Mesh 3;",
            f'Save "{msh_rel}";',
            "",
        ]
    )
    geo_path.parent.mkdir(parents=True, exist_ok=True)
    geo_path.write_text("\n".join(lines), encoding="utf-8")


def _mesh_with_cli(
    cmd: str,
    case_dir: Path,
    step_path: Path,
    msh_path: Path,
    *,
    scale_factor: float,
    mesh_size_m: float | None,
    mesh_size_min_m: float | None,
    mesh_size_max_m: float | None,
    face_map: dict[str, list[int]] | None,
) -> None:
    geo_path = case_dir / "cad" / ".gmsh_mesh.geo"
    _assert_inside(case_dir, geo_path)
    write_gmsh_geo(
        geo_path,
        step_rel=str(step_path.relative_to(case_dir)),
        msh_rel=str(msh_path.relative_to(case_dir)),
        scale_factor=scale_factor,
        mesh_size_m=mesh_size_m,
        mesh_size_min_m=mesh_size_min_m,
        mesh_size_max_m=mesh_size_max_m,
        face_map=face_map,
    )
    result = subprocess.run(
        [cmd, str(geo_path), "-nopopup"],
        cwd=str(case_dir),
        capture_output=True,
        text=True,
        timeout=GMSH_TIMEOUT_SEC,
        check=False,
    )
    if result.returncode != 0:
        tail = (result.stderr or result.stdout or "").strip()[-1500:]
        raise RuntimeError(
            "Gmsh failed while meshing the STEP file." + (f" {tail}" if tail else "")
        )


def generate_gmsh_mesh(
    case_dir: Path,
    settings: Settings,
    *,
    geometry_name: str | None = None,
    scale_factor: float = DEFAULT_SCALE_FACTOR,
    mesh_size_m: float | None = None,
    mesh_size_min_m: float | None = None,
    mesh_size_max_m: float | None = None,
    face_map: dict[str, list[int]] | None = None,
) -> dict[str, Any]:
    """Load cad/*.step, mesh with Gmsh, and write cad/<name>.msh as MSH 2.2."""
    case_dir = case_dir.resolve()
    name = geometry_name or case_dir.name
    params = validate_gmsh_params(
        scale_factor=scale_factor,
        mesh_size_m=mesh_size_m,
        mesh_size_min_m=mesh_size_min_m,
        mesh_size_max_m=mesh_size_max_m,
        face_map=face_map,
    )
    step_path = find_case_step(case_dir, name)
    msh_path = msh_path_for(case_dir, name)
    use_mock = settings.openfoam_mode == OpenFOAMMode.MOCK
    groups = {patch: [] for patch in PATCH_NAMES}
    gmsh_cmd = None
    used_python_api = False

    if use_mock:
        write_mock_msh(msh_path, geometry_name=name)
    else:
        gmsh_cmd, used_python_api = require_gmsh(settings.gmsh_cmd)
        if used_python_api:
            groups = _mesh_with_python_api(
                step_path,
                msh_path,
                scale_factor=float(params["scale_factor"]),
                mesh_size_m=params["mesh_size_m"],
                mesh_size_min_m=params["mesh_size_min_m"],
                mesh_size_max_m=params["mesh_size_max_m"],
                face_map=params["face_map"],
            )
        else:
            if not gmsh_cmd:
                raise RuntimeError("Gmsh CLI path was not resolved.")
            _mesh_with_cli(
                gmsh_cmd,
                case_dir,
                step_path,
                msh_path,
                scale_factor=float(params["scale_factor"]),
                mesh_size_m=params["mesh_size_m"],
                mesh_size_min_m=params["mesh_size_min_m"],
                mesh_size_max_m=params["mesh_size_max_m"],
                face_map=params["face_map"],
            )
            if params["face_map"] is not None:
                groups = params["face_map"]
        _assert_inside(case_dir, msh_path)
        if not msh_path.is_file():
            raise RuntimeError("Gmsh did not write the MSH file.")
        text = msh_path.read_text(encoding="utf-8", errors="replace")
        if "$MeshFormat" not in text or "2.2" not in text.split("$EndMeshFormat", 1)[0]:
            raise RuntimeError("Gmsh did not write an MSH version 2.2 file.")

    meta = {
        "geometry_name": name,
        "mock": use_mock,
        "step_path": str(step_path),
        "msh_path": str(msh_path),
        "msh_version": "2.2",
        "scale_factor": params["scale_factor"],
        "mesh_size_m": params["mesh_size_m"],
        "mesh_size_min_m": params["mesh_size_min_m"],
        "mesh_size_max_m": params["mesh_size_max_m"],
        "face_map": params["face_map"],
        "patches": list(groups.keys()) if groups else list(PATCH_NAMES),
        "physical_volume": VOLUME_NAME,
        "surface_groups": groups,
        "gmsh_cmd": gmsh_cmd,
        "used_python_api": used_python_api,
    }
    meta_path = _write_meta(case_dir, meta)
    meta["metadata_path"] = str(meta_path)
    return meta
