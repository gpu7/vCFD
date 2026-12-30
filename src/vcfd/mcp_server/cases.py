"""Case directory management and status helpers."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from vcfd.case_access import public_demos_for, safe_copytree
from vcfd.classification import (
    choose_creation_classification,
    preserve_classification,
    stamp_meta,
    strip_classification_fields,
)
from vcfd.config import Settings
from vcfd.mcp_server.case_spec import (
    read_case_spec,
    read_control_dict_application,
)
from vcfd.mcp_server.paths import resolve_case_dir, validate_case_name

META_NAME = "vcfd.json"


def list_projects(projects_root: Path) -> list[dict[str, Any]]:
    """Committed project directories, with geometry and application when readable."""
    if not projects_root.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for path in sorted(projects_root.iterdir()):
        if not path.is_dir() or path.name.startswith("."):
            continue
        geometry = None
        application = None
        try:
            geometry = read_case_spec(path).geometry
        except OSError:
            geometry = None
        try:
            application = read_control_dict_application(path)
        except (OSError, ValueError):
            application = None
        items.append(
            {
                "name": path.name,
                "geometry": geometry,
                "application": application,
            }
        )
    return items


def create_case_from_project(
    cases_root: Path,
    projects_root: Path,
    name: str,
    project: str,
    description: str = "",
) -> tuple[Path, list[str]]:
    """Copy a committed project into the workspace without rewriting dictionaries.

    Returns the destination and any warnings. An illegal controlDict application
    removes the copy and raises ValueError.
    """
    validate_case_name(name)
    validate_case_name(project)
    dest = resolve_case_dir(cases_root, name, must_exist=False)
    if dest.exists():
        raise FileExistsError(f"Case '{name}' already exists.")
    src = _resolve_project_dir(projects_root, project)
    warnings: list[str] = []
    safe_copytree(src, dest)
    _strip_copied_classification(dest)
    try:
        application = read_control_dict_application(dest)
    except ValueError:
        shutil.rmtree(dest)
        raise
    if application is None:
        application = "simpleFoam"
        warnings.append(
            "No controlDict application found. Solver recorded as simpleFoam."
        )
    spec = read_case_spec(dest)
    physics: dict[str, Any] = {}
    if spec.geometry:
        physics["geometry"] = spec.geometry
    meta: dict[str, Any] = {
        "name": name,
        "project": project,
        "description": description,
        "solver": application,
        "parameters": {},
        "physics": physics,
    }
    write_meta(dest, meta)
    return dest, warnings


def _resolve_project_dir(projects_root: Path, name: str) -> Path:
    validate_case_name(name)
    root = projects_root.resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Path escapes projects root.")
    if not path.is_dir():
        available = ", ".join(item["name"] for item in list_projects(projects_root))
        raise FileNotFoundError(
            f"Project '{name}' not found. Available: {available or '(none)'}"
        )
    return path


def list_templates(templates_root: Path) -> list[str]:
    if not templates_root.is_dir():
        return []
    return sorted(
        p.name
        for p in templates_root.iterdir()
        if p.is_dir() and not p.name.startswith(".")
    )


def create_case_from_template(
    cases_root: Path,
    templates_root: Path,
    name: str,
    template: str,
    description: str = "",
) -> Path:
    validate_case_name(name)
    dest = resolve_case_dir(cases_root, name, must_exist=False)
    if dest.exists():
        raise FileExistsError(f"Case '{name}' already exists.")
    src = templates_root / template
    if not src.is_dir():
        available = list_templates(templates_root)
        raise FileNotFoundError(
            f"Template '{template}' not found. Available: {', '.join(available) or '(none)'}"
        )
    safe_copytree(src, dest)
    _strip_copied_classification(dest)
    meta = {
        "name": name,
        "template": template,
        "description": description,
        "parameters": {},
    }
    # Preserve template defaults if present
    template_meta = src / META_NAME
    if template_meta.is_file():
        try:
            base = json.loads(template_meta.read_text(encoding="utf-8"))
            if isinstance(base, dict):
                meta["parameters"] = base.get("parameters", {})
                meta["solver"] = base.get("solver", "simpleFoam")
                meta["physics"] = base.get("physics", {})
        except json.JSONDecodeError:
            pass
    write_meta(dest, meta)
    return dest


def apply_creation_classification(
    case_dir: Path,
    settings: Settings,
    *,
    requested: str | None,
    client_id: str | None,
    template: str | None,
    project: str | None,
) -> dict[str, Any]:
    fields = choose_creation_classification(
        requested=requested,
        client_id=client_id,
        template=template,
        project=project,
        demos=public_demos_for(settings),
    )
    meta = stamp_meta(read_meta(case_dir), fields)
    write_meta(case_dir, meta)
    return meta


def _strip_copied_classification(case_dir: Path) -> None:
    path = case_dir / META_NAME
    if not path.is_file():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(data, dict):
        return
    cleaned = strip_classification_fields(data)
    if cleaned != data:
        path.write_text(json.dumps(cleaned, indent=2) + "\n", encoding="utf-8")


def write_meta(case_dir: Path, meta: dict[str, Any]) -> None:
    existing = read_meta(case_dir) if (case_dir / META_NAME).is_file() else {}
    payload = preserve_classification(existing, meta) if existing else dict(meta)
    (case_dir / META_NAME).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def read_meta(case_dir: Path) -> dict[str, Any]:
    path = case_dir / META_NAME
    if not path.is_file():
        return {"name": case_dir.name}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    return {"name": case_dir.name}


def list_cases(cases_root: Path) -> list[dict[str, Any]]:
    if not cases_root.is_dir():
        return []
    result = []
    for path in sorted(cases_root.iterdir()):
        if not path.is_dir() or path.name.startswith("."):
            continue
        result.append(case_status(path))
    return result


def case_status(case_dir: Path) -> dict[str, Any]:
    meta = read_meta(case_dir)
    meshed = (case_dir / "constant" / "polyMesh" / "points").is_file()
    times = time_directories(case_dir)
    physics = meta.get("physics") if isinstance(meta.get("physics"), dict) else {}
    geometry = physics.get("geometry")
    try:
        spec = read_case_spec(case_dir)
    except OSError:
        spec = None
    if spec is not None and spec.geometry:
        geometry = spec.geometry
    solver = meta.get("solver") or "simpleFoam"
    try:
        application = read_control_dict_application(case_dir)
    except (OSError, ValueError):
        application = None
    if application:
        solver = application
    return {
        "name": case_dir.name,
        "template": meta.get("template"),
        "project": meta.get("project"),
        "geometry": geometry,
        "description": meta.get("description", ""),
        "meshed": meshed,
        "latest_time": times[-1] if times else None,
        "n_time_dirs": len(times),
        "parameters": meta.get("parameters", {}),
        "solver": solver,
        "classification": meta.get("classification"),
        "approved_public": meta.get("approved_public"),
        "client_id": meta.get("client_id"),
    }


def time_directories(case_dir: Path) -> list[str]:
    times: list[tuple[float, str]] = []
    for p in case_dir.iterdir():
        if not p.is_dir():
            continue
        name = p.name
        if name in {"0", "0.orig"}:
            times.append((0.0, name))
            continue
        try:
            t = float(name)
        except ValueError:
            continue
        times.append((t, name))
    times.sort(key=lambda x: x[0])
    return [t[1] for t in times]


def clean_case(case_dir: Path, *, keep_zero: bool = True) -> list[str]:
    removed: list[str] = []
    for name in time_directories(case_dir):
        if keep_zero and name in {"0", "0.orig"}:
            continue
        path = case_dir / name
        if path.is_dir():
            shutil.rmtree(path)
            removed.append(name)
    for extra in ("VTK", "postProcessing", "dynamicCode"):
        p = case_dir / extra
        if p.exists():
            if p.is_dir():
                shutil.rmtree(p)
            else:
                p.unlink()
            removed.append(extra)
    for p in case_dir.glob("processor*"):
        if p.is_dir():
            shutil.rmtree(p)
            removed.append(p.name)
    return removed


def delete_case(cases_root: Path, name: str) -> None:
    path = resolve_case_dir(cases_root, name, must_exist=True)
    shutil.rmtree(path)


_MAX_NON_ORTHO = re.compile(
    r"(?:Max non-orthogonality\s*=\s*|Mesh non-orthogonality Max:\s*)([0-9.eE+-]+)",
    re.IGNORECASE,
)


def max_non_orthogonality_from_log(output: str) -> float | None:
    """Max non-orthogonality from either OpenFOAM checkMesh wording."""
    match = _MAX_NON_ORTHO.search(output)
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def parse_check_mesh(output: str) -> dict[str, Any]:
    cells = _search_int(output, r"cells:\s*(\d+)")
    max_nonortho = max_non_orthogonality_from_log(output)
    mesh_ok = "Mesh OK" in output or "mesh OK" in output.lower()
    return {
        "cells": cells,
        "max_non_orthogonality": max_nonortho,
        "mesh_ok": mesh_ok,
        "raw_tail": "\n".join(output.strip().splitlines()[-15:]),
    }


def parse_residuals_from_log(log: str) -> dict[str, Any]:
    # Grab last residual-like lines
    lines = [ln for ln in log.splitlines() if "residual" in ln.lower() or "Solving for" in ln]
    return {"residual_lines": lines[-12:], "n_lines": len(lines)}


_INITIAL_RESIDUAL = re.compile(
    r"Initial residual\s*=\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)"
)


def last_initial_residual(log: str) -> float | None:
    """Last OpenFOAM ``Initial residual`` in a solver log, or None."""
    matches = _INITIAL_RESIDUAL.findall(log)
    if not matches:
        return None
    try:
        return float(matches[-1])
    except ValueError:
        return None


def _search_int(text: str, pattern: str) -> int | None:
    m = re.search(pattern, text, re.IGNORECASE)
    return int(m.group(1)) if m else None
