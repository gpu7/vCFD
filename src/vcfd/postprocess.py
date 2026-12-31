"""Build compact analysis artifacts from a solved OpenFOAM case directory.

Pure Python, no extra dependencies. Missing optional inputs are recorded as
nulls and notes; the writer never raises for absent logs or validation files.
"""

from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path
from typing import Any

from vcfd.campaign.fields import parse_phi_log
from vcfd.campaign.figures import write_residual_svg
from vcfd.campaign.logs import parse_check_mesh, parse_solver_log
from vcfd.mcp_server.cases import parse_check_mesh as parse_check_mesh_summary
from vcfd.mcp_server.sets_xy import axial_velocity, parse_sets_xy

ANALYSIS_DIR = "analysis"
MESH_LOG_NAMES = frozenset(
    {
        "log.checkMesh",
        "log.blockMesh",
        "log.snappyHexMesh",
        "log.surfaceFeatureExtract",
        "log.decomposePar",
        "log.reconstructPar",
        "log.gmshToFoam",
        "log.mesh",
    }
)
PREFERRED_SOLVER_LOGS = (
    "log.simpleFoam",
    "log.pimpleFoam",
    "log.icoFoam",
    "log.pisoFoam",
    "log.foamRun",
    "solver.log",
)

_TIME_LINE = re.compile(r"^Time = ([0-9.eE+-]+)\s*$")
_RESIDUAL = re.compile(
    r"Solving for ([A-Za-z0-9]+),\s+Initial residual = ([^,\s]+)"
    r"(?:,\s+Final residual = ([^,\s]+))?",
    re.IGNORECASE,
)
_CONTINUITY = re.compile(
    r"time step continuity errors\s*:\s*sum local\s*=\s*([^,\s]+),\s*"
    r"global\s*=\s*([^,\s]+),\s*cumulative\s*=\s*([^\s,]+)",
    re.IGNORECASE,
)
_PHI_SUM = re.compile(
    r"surfaceFieldValue\s+(\S+)\s+write:\s*\n\s*sum\(([^)]+)\)\s+of\s+phi\s+=\s+([^\s]+)",
    re.IGNORECASE,
)
_RESIDUAL_CONTROL_BLOCK = re.compile(
    r"residualControl\s*\{([^{}]*)\}",
    re.IGNORECASE | re.DOTALL,
)
_RESIDUAL_CONTROL_ENTRY = re.compile(
    r'("?[A-Za-z0-9_.*|()]+"?)\s+([0-9.eE+-]+)\s*;',
)
_NUMBER = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")


def build_run_artifacts(
    case_dir: Path,
    *,
    extra_solver_log: str | None = None,
    extra_solver_name: str | None = None,
) -> dict[str, Any]:
    """Write analysis CSVs, JSON, and SVGs under ``case_dir/analysis``.

    ``extra_solver_log`` is used only when the case has no solver log of its
    own. When provided, it is also saved as ``log.<solver>`` so archives can
    pick it up.
    """
    case_dir = Path(case_dir)
    notes: list[str] = []
    analysis = case_dir / ANALYSIS_DIR
    analysis.mkdir(parents=True, exist_ok=True)

    solver_log_path, solver_text = _load_solver_log(
        case_dir,
        extra_solver_log=extra_solver_log,
        extra_solver_name=extra_solver_name,
        notes=notes,
    )
    residuals = parse_residual_history(solver_text) if solver_text else []
    continuity = parse_continuity_history(solver_text) if solver_text else []
    residuals_csv = analysis / "residuals.csv"
    continuity_csv = analysis / "continuity.csv"
    _write_residuals_csv(residuals_csv, residuals)
    _write_continuity_csv(continuity_csv, continuity)

    profile_rows, profile_source = _load_profile(case_dir, notes)
    profile_csv = analysis / "profile.csv"
    if profile_rows:
        _write_profile_csv(profile_csv, profile_rows)
    else:
        _remove_if_present(profile_csv)
        notes.append(
            "Profile data was not available from validation.json, "
            "validation_summary.json, postProcessing radial samples, or "
            "figures/*_profile.csv, so analysis/profile.csv was not written."
        )

    residuals_svg = analysis / "residuals.svg"
    if solver_text:
        write_residual_svg(solver_text, residuals_svg)
    else:
        residuals_svg.write_text(_empty_svg("Residuals vs iteration"), encoding="utf-8")
        notes.append("No solver log was found, so residuals.svg is a placeholder.")

    profile_svg: Path | None = None
    profile_svg_path = analysis / "profile.svg"
    if profile_rows:
        profile_svg = profile_svg_path
        profile_svg.write_text(_svg_profile(profile_rows), encoding="utf-8")
    else:
        _remove_if_present(profile_svg_path)

    mesh = _mesh_summary(case_dir, notes)
    solver_summary = parse_solver_log(solver_text) if solver_text else {}
    residual_control = _read_residual_control(case_dir, notes)
    final_residuals = _final_residuals(residuals)
    residuals_meet = _residuals_meet_control(final_residuals, residual_control)
    mass = _mass_balance(case_dir, solver_text, notes)
    last_continuity = continuity[-1] if continuity else None

    convergence = {
        "check_mesh": mesh,
        "solver_log": str(solver_log_path.relative_to(case_dir)) if solver_log_path else None,
        "iterations": solver_summary.get("iterations"),
        "converged": solver_summary.get("converged") if solver_text else None,
        "final_residuals": final_residuals or None,
        "residual_control": residual_control,
        "residuals_meet_control": residuals_meet,
        "continuity": last_continuity,
        "mass_balance": mass,
        "profile_source": profile_source,
        "notes": notes,
    }
    mesh_json = analysis / "mesh_convergence.json"
    mesh_json.write_text(json.dumps(convergence, indent=2) + "\n", encoding="utf-8")

    written = {
        "residuals_csv": str(residuals_csv),
        "continuity_csv": str(continuity_csv),
        "profile_csv": str(profile_csv) if profile_rows else None,
        "mesh_convergence_json": str(mesh_json),
        "residuals_svg": str(residuals_svg),
        "profile_svg": str(profile_svg) if profile_svg else None,
    }
    return {
        "written": written,
        "analysis_dir": str(analysis),
        "iterations": convergence["iterations"],
        "converged": convergence["converged"],
        "check_mesh_passed": mesh.get("passed"),
        "cells": mesh.get("cells"),
        "final_residuals": final_residuals or None,
        "residual_control": residual_control,
        "residuals_meet_control": residuals_meet,
        "continuity": last_continuity,
        "mass_balance": mass,
        "profile_rows": len(profile_rows),
        "notes": notes,
        "solver_log": convergence["solver_log"],
    }


def parse_residual_history(text: str) -> list[dict[str, Any]]:
    """Iteration-by-iteration first-solve initial and final residuals."""
    rows: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    seen: set[str] = set()
    iteration = 0
    for line in text.splitlines():
        time_match = _TIME_LINE.match(line)
        if time_match:
            if current is not None:
                rows.append(current)
            iteration = _iteration_from_time(time_match.group(1), fallback=iteration + 1)
            current = {"iteration": iteration}
            seen = set()
            continue
        match = _RESIDUAL.search(line)
        if not match or current is None:
            continue
        field = match.group(1)
        if field in seen:
            continue
        seen.add(field)
        initial = _as_float(match.group(2))
        final = _as_float(match.group(3)) if match.group(3) else None
        current[f"{field}_initial"] = initial
        current[f"{field}_final"] = final
    if current is not None:
        rows.append(current)
    return rows


def parse_continuity_history(text: str) -> list[dict[str, Any]]:
    """Local, global, and cumulative continuity errors per iteration."""
    rows: list[dict[str, Any]] = []
    iteration = 0
    pending_time: int | None = None
    for line in text.splitlines():
        time_match = _TIME_LINE.match(line)
        if time_match:
            pending_time = _iteration_from_time(time_match.group(1), fallback=iteration + 1)
            continue
        match = _CONTINUITY.search(line)
        if not match:
            continue
        if pending_time is not None:
            iteration = pending_time
            pending_time = None
        else:
            iteration += 1
        rows.append(
            {
                "iteration": iteration,
                "local": _as_float(match.group(1)),
                "global": _as_float(match.group(2)),
                "cumulative": _as_float(match.group(3)),
            }
        )
    return rows


def parse_phi_sums(text: str) -> dict[str, dict[str, Any]]:
    """Last phi sum for every surfaceFieldValue function object in a log."""
    found: dict[str, dict[str, Any]] = {}
    for match in _PHI_SUM.finditer(text):
        value = _as_float(match.group(3))
        if value is None:
            continue
        found[match.group(1)] = {"patch": match.group(2), "phi": value}
    return found


def _load_solver_log(
    case_dir: Path,
    *,
    extra_solver_log: str | None,
    extra_solver_name: str | None,
    notes: list[str],
) -> tuple[Path | None, str]:
    path = find_solver_log(case_dir)
    if path is not None:
        return path, path.read_text(encoding="utf-8", errors="replace")
    if extra_solver_log:
        solver = extra_solver_name or "solver"
        dest = case_dir / f"log.{solver}"
        dest.write_text(extra_solver_log, encoding="utf-8")
        notes.append(f"Copied the latest job log to {dest.name}.")
        return dest, extra_solver_log
    notes.append("No solver log was found in the case directory.")
    return None, ""


def find_solver_log(case_dir: Path) -> Path | None:
    for name in PREFERRED_SOLVER_LOGS:
        path = case_dir / name
        if path.is_file():
            return path
    candidates = []
    for path in sorted(case_dir.glob("log.*")):
        if path.name in MESH_LOG_NAMES or not path.is_file():
            continue
        candidates.append(path)
    return candidates[0] if candidates else None


def _mesh_summary(case_dir: Path, notes: list[str]) -> dict[str, Any]:
    path = case_dir / "log.checkMesh"
    empty = {
        "present": False,
        "passed": None,
        "cells": None,
        "failed_checks": None,
        "mesh_ok": None,
        "max_non_orthogonality": None,
        "log_path": None,
    }
    if not path.is_file():
        notes.append("log.checkMesh is missing.")
        return empty
    text = path.read_text(encoding="utf-8", errors="replace")
    campaign = parse_check_mesh(text)
    summary = parse_check_mesh_summary(text)
    return {
        "present": True,
        "passed": campaign.get("passed"),
        "cells": (
            campaign.get("cells")
            if campaign.get("cells") is not None
            else summary.get("cells")
        ),
        "failed_checks": campaign.get("failed_checks"),
        "mesh_ok": summary.get("mesh_ok"),
        "max_non_orthogonality": summary.get("max_non_orthogonality"),
        "log_path": "log.checkMesh",
    }


def _read_residual_control(case_dir: Path, notes: list[str]) -> dict[str, float] | None:
    path = case_dir / "system" / "fvSolution"
    if not path.is_file():
        notes.append("system/fvSolution is missing, so residualControl was not read.")
        return None
    text = path.read_text(encoding="utf-8", errors="replace")
    block = _RESIDUAL_CONTROL_BLOCK.search(text)
    if not block:
        notes.append("system/fvSolution has no residualControl block.")
        return None
    control: dict[str, float] = {}
    for match in _RESIDUAL_CONTROL_ENTRY.finditer(block.group(1)):
        key = match.group(1).strip('"')
        value = _as_float(match.group(2))
        if value is not None:
            control[key] = value
    return control or None


def _final_residuals(rows: list[dict[str, Any]]) -> dict[str, float]:
    if not rows:
        return {}
    last = rows[-1]
    finals: dict[str, float] = {}
    for key, value in last.items():
        if key.endswith("_initial") and isinstance(value, float):
            finals[key[: -len("_initial")]] = value
    return finals


def _residuals_meet_control(
    finals: dict[str, float], control: dict[str, float] | None
) -> bool | None:
    if not finals or not control:
        return None
    checked = False
    for field, value in finals.items():
        limit = _control_for_field(field, control)
        if limit is None:
            continue
        checked = True
        if value > limit:
            return False
    return True if checked else None


def _control_for_field(field: str, control: dict[str, float]) -> float | None:
    if field in control:
        return control[field]
    if field.startswith("U") and "U" in control:
        return control["U"]
    if field.startswith("p") and "p" in control:
        return control["p"]
    return None


def mass_balance_for_case(
    case_dir: Path,
    solver_text: str = "",
    notes: list[str] | None = None,
) -> dict[str, Any]:
    """Inlet flux, outlet flux, and relative mass-balance error for a case."""
    return _mass_balance(Path(case_dir), solver_text, notes if notes is not None else [])


def _mass_balance(case_dir: Path, solver_text: str, notes: list[str]) -> dict[str, Any]:
    from_files = _phi_from_postprocessing(case_dir)
    from_log = parse_phi_sums(solver_text) if solver_text else {}
    campaign = parse_phi_log(solver_text) if solver_text else {}
    samples = from_files or from_log
    source = "postProcessing" if from_files else ("log" if from_log else None)
    inlet, outlet = _split_inlet_outlet(samples)
    if inlet is None and campaign.get("phi_inlet") is not None:
        inlet = float(campaign["phi_inlet"])
        source = source or "log"
    if outlet is None:
        single = campaign.get("phi_outlet")
        left = campaign.get("phi_outlet_left")
        right = campaign.get("phi_outlet_right")
        if single is not None:
            outlet = float(single)
            source = source or "log"
        elif left is not None or right is not None:
            outlet = float(left or 0.0) + float(right or 0.0)
            source = source or "log"
    result: dict[str, Any] = {
        "source": source,
        "inlet_phi": inlet,
        "outlet_phi": outlet,
        "imbalance": None,
        "relative": None,
        "samples": samples or None,
        "note": None,
    }
    if inlet is None or outlet is None:
        result["note"] = "Inlet or outlet phi was not found in postProcessing or the solver log."
        notes.append(result["note"])
        return result
    imbalance = inlet + outlet
    scale = max(abs(inlet), abs(outlet), 1e-30)
    result["imbalance"] = imbalance
    result["relative"] = abs(imbalance) / scale
    return result


_FLUX_OBJECT_NAMES = frozenset(
    {
        "inletphi",
        "outletphi",
        "inmassflow",
        "outmassflow",
        "inletmassflow",
        "outletmassflow",
        "outletleftphi",
        "outletrightphi",
    }
)


def _phi_from_postprocessing(case_dir: Path) -> dict[str, dict[str, Any]]:
    root = case_dir / "postProcessing"
    if not root.is_dir():
        return {}
    latest: dict[str, tuple[float, Path, str]] = {}
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in {".dat", ".csv"} and "surfaceFieldValue" not in path.name:
            continue
        name = path.parent.parent.name if path.parent.parent != root else path.parent.name
        text = path.read_text(encoding="utf-8", errors="replace")
        if not _is_flux_surface_file(name, text):
            continue
        value = _last_dat_value(text)
        if value is None:
            continue
        time_value = _dat_time_key(path, text)
        previous = latest.get(name)
        if previous is None or time_value >= previous[0]:
            latest[name] = (time_value, path, text)
    found: dict[str, dict[str, Any]] = {}
    for name, (_time_value, path, text) in latest.items():
        value = _last_dat_value(text)
        if value is None:
            continue
        patch = _patch_from_dat(text) or name
        found[name] = {"patch": patch, "phi": value, "path": str(path.relative_to(case_dir))}
    return found


def _is_flux_surface_file(name: str, text: str) -> bool:
    """True only for volumetric-flux or mass-flow surface files.

    Pressure averages such as inletP / outletP also live under postProcessing
    and must never be treated as phi.
    """
    lowered = text.lower()
    if "areaaverage" in lowered:
        return False
    if "sum(" in lowered and "phi" in lowered:
        return True
    key = name.lower()
    if key in _FLUX_OBJECT_NAMES or key.endswith("phi") or "massflow" in key:
        return "phi" in lowered or "mass" in lowered
    return False


def _dat_time_key(path: Path, text: str) -> float:
    """Latest sample time: numeric time folder, otherwise the last data row."""
    try:
        folder_time = float(path.parent.name)
    except ValueError:
        folder_time = None
    last_row_time: float | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        numbers = _NUMBER.findall(line)
        if not numbers:
            continue
        parsed = _as_float(numbers[0])
        if parsed is not None:
            last_row_time = parsed
    if last_row_time is not None:
        return last_row_time
    if folder_time is not None:
        return folder_time
    return 0.0


def _last_dat_value(text: str) -> float | None:
    last: float | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        numbers = _NUMBER.findall(line)
        if len(numbers) < 2:
            continue
        value = _as_float(numbers[-1])
        if value is not None:
            last = value
    return last


def _patch_from_dat(text: str) -> str | None:
    for raw in text.splitlines():
        lowered = raw.lower()
        if "patch" in lowered or "region" in lowered:
            tokens = re.findall(r"[A-Za-z][A-Za-z0-9_]*", raw)
            for token in reversed(tokens):
                if token.lower() not in {"region", "type", "patch", "faces", "area"}:
                    return token
    return None


def _split_inlet_outlet(
    samples: dict[str, dict[str, Any]],
) -> tuple[float | None, float | None]:
    inlet_vals: list[float] = []
    outlet_vals: list[float] = []
    for name, item in samples.items():
        key = name.lower()
        if not (
            key in _FLUX_OBJECT_NAMES
            or key.endswith("phi")
            or "massflow" in key
        ):
            continue
        label = f"{name} {item.get('patch', '')}".lower()
        phi = item.get("phi")
        if not isinstance(phi, (int, float)):
            continue
        if "outlet" in label or key.startswith("out"):
            outlet_vals.append(float(phi))
        elif "inlet" in label or key.startswith("in"):
            inlet_vals.append(float(phi))
    inlet = sum(inlet_vals) if inlet_vals else None
    outlet = sum(outlet_vals) if outlet_vals else None
    return inlet, outlet


def _load_profile(case_dir: Path, notes: list[str]) -> tuple[list[dict[str, Any]], str | None]:
    validation = case_dir / "validation.json"
    if validation.is_file():
        rows = _profile_from_validation(validation)
        if rows:
            return rows, "validation.json"
    summary = case_dir / "validation_summary.json"
    if summary.is_file():
        rows = _profile_from_validation_summary(summary)
        if rows:
            return rows, "validation_summary.json"
    rows, source = _profile_from_radial_samples(case_dir)
    if rows:
        return rows, source
    figures = case_dir / "figures"
    if figures.is_dir():
        csvs = sorted(figures.glob("*_profile.csv"))
        if csvs:
            rows = _profile_from_csv(csvs[0])
            if rows:
                return rows, str(csvs[0].relative_to(case_dir))
    notes.append(
        "No profile data was found in validation.json, validation_summary.json, "
        "postProcessing radial samples, or figures/*_profile.csv."
    )
    return [], None


def _profile_from_validation(path: Path) -> list[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        data = payload if isinstance(payload, dict) else {}
    points = data.get("points")
    rows: list[dict[str, Any]] = []
    if isinstance(points, list):
        for item in points:
            if not isinstance(item, dict):
                continue
            x = _first_number(item, ("r", "y", "x", "radius"))
            u = _first_number(item, ("u_numerical", "u", "Ux", "speed"))
            if x is None or u is None:
                continue
            row = {"x": x, "u": u}
            analytic = _first_number(item, ("u_analytical",))
            if analytic is not None:
                row["u_analytical"] = analytic
            rows.append(row)
        if rows:
            return rows
    bins = data.get("radial_bins")
    if isinstance(bins, list):
        rows = _profile_from_bin_list(bins)
        if rows:
            return rows
    profile = data.get("radial_profile")
    if isinstance(profile, list):
        return _profile_from_bin_list(profile)
    return rows


def _profile_from_validation_summary(path: Path) -> list[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(payload, dict):
        return []
    profile = payload.get("radial_profile")
    if isinstance(profile, list):
        rows = _profile_from_bin_list(profile)
        if rows:
            return rows
    return _profile_from_validation(path)


def _profile_from_bin_list(items: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        x = _first_number(item, ("r_mean", "r", "y"))
        u = _first_number(item, ("u_mean", "u_numerical", "u"))
        if x is None or u is None:
            continue
        row = {"x": x, "u": u}
        analytic = _first_number(item, ("u_analytical",))
        if analytic is not None:
            row["u_analytical"] = analytic
        rows.append(row)
    return rows


def _profile_from_radial_samples(case_dir: Path) -> tuple[list[dict[str, Any]], str | None]:
    """Latest-time radial sets samples. Uses Ux, never the pressure column."""
    root = case_dir / "postProcessing"
    if not root.is_dir():
        return [], None
    files = [
        path
        for path in root.rglob("*")
        if path.is_file()
        and path.suffix.lower() == ".xy"
        and path.name.lower().startswith("radial")
        and "u" in path.name.lower()
    ]
    if not files:
        return [], None
    chosen = _preferred_radial_sample(_latest_time_files(files))
    if chosen is None:
        return [], None
    rows: list[dict[str, Any]] = []
    for item in parse_sets_xy(chosen):
        coord = item.get("coord")
        speed = axial_velocity(item)
        if not isinstance(coord, (int, float)) or speed is None:
            continue
        rows.append({"x": abs(float(coord)), "u": float(speed)})
    if not rows:
        return [], None
    return rows, str(chosen.relative_to(case_dir))


def _latest_time_files(files: list[Path]) -> list[Path]:
    timed: list[tuple[float, Path]] = []
    untimed: list[Path] = []
    for path in files:
        try:
            timed.append((float(path.parent.name), path))
        except ValueError:
            untimed.append(path)
    if not timed:
        return untimed or files
    latest = max(item[0] for item in timed)
    return [path for time_value, path in timed if time_value == latest]


def _preferred_radial_sample(files: list[Path]) -> Path | None:
    if not files:
        return None
    ranked = sorted(
        files,
        key=lambda path: (
            0 if "radial9" in path.name.lower() else 1,
            0 if "radial8" in path.name.lower() else 1,
            path.name.lower(),
        ),
    )
    return ranked[0]


def _remove_if_present(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        return


def _profile_from_csv(path: Path) -> list[dict[str, Any]]:
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            rows: list[dict[str, Any]] = []
            for item in reader:
                x = _first_csv_number(
                    item, ("x", "r", "y", "arc_length", "radius", "radial")
                )
                u = _first_csv_number(
                    item, ("u", "Ux", "U", "u_numerical", "speed", "U_Magnitude")
                )
                if x is None or u is None:
                    values = [_as_float(v) for v in item.values()]
                    numbers = [v for v in values if v is not None]
                    if len(numbers) < 2:
                        continue
                    x, u = numbers[0], numbers[1]
                rows.append({"x": x, "u": u})
            return rows
    except OSError:
        return []


def _write_residuals_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = ["iteration"]
    extra: list[str] = []
    for row in rows:
        for key in row:
            if key != "iteration" and key not in extra:
                extra.append(key)
    fieldnames = fields + extra
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _write_continuity_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    fieldnames = ["iteration", "local", "global", "cumulative"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _write_profile_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    fieldnames = ["x", "u"]
    if any("u_analytical" in row for row in rows):
        fieldnames.append("u_analytical")
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _svg_profile(rows: list[dict[str, Any]]) -> str:
    width, height, pad = 640, 360, 40
    xs = [float(row["x"]) for row in rows]
    us = [float(row["u"]) for row in rows]
    analytics = [float(row["u_analytical"]) for row in rows if "u_analytical" in row]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(us + analytics), max(us + analytics)
    if math.isclose(xmax, xmin):
        xmax = xmin + 1.0
    if math.isclose(ymax, ymin):
        ymax = ymin + 1.0
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="{pad}" y="20" font-size="14">Velocity profile</text>',
        _polyline(rows, "u", "#1f77b4", xmin, xmax, ymin, ymax, width, height, pad),
    ]
    if analytics:
        parts.append(
            _polyline(
                rows,
                "u_analytical",
                "#d62728",
                xmin,
                xmax,
                ymin,
                ymax,
                width,
                height,
                pad,
            )
        )
    parts.append("</svg>\n")
    return "\n".join(parts)


def _polyline(
    rows: list[dict[str, Any]],
    key: str,
    color: str,
    xmin: float,
    xmax: float,
    ymin: float,
    ymax: float,
    width: int,
    height: int,
    pad: int,
) -> str:
    coords = []
    for row in rows:
        if key not in row:
            continue
        x = pad + (width - 2 * pad) * ((float(row["x"]) - xmin) / (xmax - xmin))
        y = height - pad - (height - 2 * pad) * ((float(row[key]) - ymin) / (ymax - ymin))
        coords.append(f"{x:.1f},{y:.1f}")
    return (
        f'<polyline fill="none" stroke="{color}" stroke-width="1.5" '
        f'points="{" ".join(coords)}"/>'
    )


def _empty_svg(title: str) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="720" height="360">\n'
        '<rect width="100%" height="100%" fill="white"/>\n'
        f'<text x="40" y="20" font-size="14">{title}</text>\n'
        "</svg>\n"
    )


def _iteration_from_time(raw: str, *, fallback: int) -> int:
    try:
        value = float(raw)
    except ValueError:
        return fallback
    if value.is_integer():
        return int(value)
    return fallback


def _as_float(token: str | None) -> float | None:
    if token is None:
        return None
    try:
        value = float(token)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _first_number(item: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    for key in keys:
        if key not in item:
            continue
        raw = item[key]
        value = float(raw) if isinstance(raw, (int, float)) else _as_float(str(raw))
        if isinstance(value, (int, float)) and math.isfinite(float(value)):
            return float(value)
    return None


def _first_csv_number(item: dict[str, str], keys: tuple[str, ...]) -> float | None:
    lowered = {key.lower(): value for key, value in item.items() if key}
    for key in keys:
        if key.lower() in lowered:
            value = _as_float(lowered[key.lower()])
            if value is not None:
                return value
    return None
