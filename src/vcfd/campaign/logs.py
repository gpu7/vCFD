"""Parse OpenFOAM mesh and solver logs for campaign guardrails."""

from __future__ import annotations

import math
import re
from typing import Any

from vcfd.campaign.constants import CONTINUITY_BLOWUP, RESIDUAL_RISE_FACTOR

_TIME = re.compile(r"^Time = ([0-9.eE+-]+)\s*$", re.MULTILINE)
_TIME_LINE = re.compile(r"^Time = ([0-9.eE+-]+)\s*$")
_RESIDUAL = re.compile(
    r"Solving for ([A-Za-z0-9]+),\s+Initial residual = ([^,\s]+)",
    re.IGNORECASE,
)
_CONT = re.compile(
    r"cumulative\s*=\s*([^\s,]+)",
    re.IGNORECASE,
)
_CONVERGED = re.compile(r"SIMPLE solution converged in (\d+) iterations")
_EXEC = re.compile(r"ExecutionTime = ([0-9.eE+-]+) s")
_CELLS = re.compile(r"^\s*cells:\s+(\d+)\s*$", re.MULTILINE)
_NCELLS = re.compile(r"nCells:\s*(\d+)")
_FAILED_CHECKS = re.compile(r"Failed (\d+) mesh checks")
_NAN_TOKEN = re.compile(r"(?<![A-Za-z])(?:nan|inf|-nan|-inf)(?![A-Za-z])", re.IGNORECASE)


def _as_float(token: str) -> float | None:
    try:
        value = float(token)
    except ValueError:
        return None
    return value


def parse_check_mesh(text: str) -> dict[str, Any]:
    """Pass only when checkMesh reports Mesh OK and no failed checks."""
    cells = None
    found_cells = _CELLS.search(text) or _NCELLS.search(text)
    if found_cells:
        cells = int(found_cells.group(1))
    failed = _FAILED_CHECKS.search(text)
    failed_count = int(failed.group(1)) if failed else 0
    mesh_ok = "Mesh OK" in text and failed_count == 0 and "FOAM FATAL" not in text
    return {
        "passed": mesh_ok,
        "cells": cells,
        "failed_checks": failed_count,
        "mesh_ok_line": "Mesh OK" in text,
    }


def parse_solver_log(text: str) -> dict[str, Any]:
    """Iterations, residuals, convergence, NaN/Inf, and continuity.

    Residual-rise uses the first linear solve of each field in a SIMPLE
    iteration. Later solves of the same field are non-orthogonal correctors
    and can report a tiny residual that is not the outer-iteration residual.
    NaN/Inf still stops on any solve, including a corrector.
    """
    times = [float(match.group(1)) for match in _TIME.finditer(text)]
    last_time = times[-1] if times else None
    residuals: list[dict[str, Any]] = []
    minima: dict[str, float] = {}
    nan_or_inf = bool(_NAN_TOKEN.search(text))
    rising: list[str] = []
    seen_fields: set[str] = set()
    for line in text.splitlines():
        if _TIME_LINE.match(line):
            seen_fields = set()
            continue
        match = _RESIDUAL.search(line)
        if not match:
            continue
        field = match.group(1)
        raw = match.group(2)
        value = _as_float(raw)
        if value is None or not math.isfinite(value):
            nan_or_inf = True
            residuals.append({"field": field, "initial": raw, "finite": False})
            continue
        first_solve = field not in seen_fields
        residuals.append(
            {
                "field": field,
                "initial": value,
                "finite": True,
                "corrector": not first_solve,
            }
        )
        if not first_solve:
            continue
        seen_fields.add(field)
        previous = minima.get(field)
        if previous is None or value < previous:
            minima[field] = value
        elif previous > 0 and value > previous * RESIDUAL_RISE_FACTOR:
            rising.append(field)
    continuity: list[float] = []
    continuity_blowup = False
    for match in _CONT.finditer(text):
        value = _as_float(match.group(1))
        if value is None or not math.isfinite(value):
            nan_or_inf = True
            continuity_blowup = True
            continue
        continuity.append(value)
        if abs(value) >= CONTINUITY_BLOWUP:
            continuity_blowup = True
    converged_match = _CONVERGED.search(text)
    exec_matches = list(_EXEC.finditer(text))
    execution_time = float(exec_matches[-1].group(1)) if exec_matches else None
    iterations = int(converged_match.group(1)) if converged_match else None
    if iterations is None and last_time is not None:
        iterations = int(last_time)
    stop_reason = None
    if nan_or_inf:
        stop_reason = "nan_or_inf"
    elif rising:
        stop_reason = "residual_rise"
    elif continuity_blowup:
        stop_reason = "continuity_blowup"
    return {
        "iterations": iterations,
        "last_time": last_time,
        "converged": bool(converged_match),
        "execution_time_sec": execution_time,
        "nan_or_inf": nan_or_inf,
        "residual_rise_fields": sorted(set(rising)),
        "continuity_blowup": continuity_blowup,
        "min_residuals": minima,
        "n_residual_samples": len(residuals),
        "stop_reason": stop_reason,
        "ended": text.rstrip().endswith("End") or "\nEnd\n" in text or text.endswith("End\n"),
    }


def early_stop_reason(text: str) -> str | None:
    """Return a guardrail stop reason if the log so far has already failed."""
    parsed = parse_solver_log(text)
    return parsed["stop_reason"]
