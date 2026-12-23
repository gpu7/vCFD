"""One guarded campaign run: copy, mesh, checkMesh, solve, record."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from vcfd.campaign.budget import assert_can_start, charge, load_budget, save_budget
from vcfd.campaign.constants import (
    GPU_MODE,
    IMAGE,
    ITERATION_CAP,
    MAX_RUNTIME_SEC,
    TARGET_SOLVE_SEC,
)
from vcfd.campaign.logs import early_stop_reason, parse_check_mesh, parse_solver_log
from vcfd.campaign.modes import (
    apply_mode_dictionaries,
    docker_argv,
    mesh_command,
    require_mode,
    set_end_time,
    solve_command,
)
from vcfd.campaign.physics import assert_campaign_physics
from vcfd.campaign.studies import apply_study_mesh, get_study, project_dir
from vcfd.gpu_verify import build_report
from vcfd.mcp_server.paths import validate_case_name

SKIP_COPY = shutil.ignore_patterns(
    "processor*",
    "VTK",
    "postProcessing",
    "dynamicCode",
    "results",
)


def _copy_case(source: Path, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(source, dest, ignore=SKIP_COPY)
    for child in list(dest.iterdir()):
        if child.is_dir() and child.name not in {"0", "0.orig", "constant", "system"}:
            try:
                float(child.name)
            except ValueError:
                continue
            shutil.rmtree(child)


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _mock_mesh_log(cells: int) -> str:
    return f"nCells: {cells}\n    cells: {cells}\nMesh OK.\n"


def _mock_solver_log(*, mode: str, iterations: int = 126) -> str:
    lines = ["Starting mock simpleFoam"]
    solver_p = "GAMG:  Solving for p, Initial residual = 0.1, Final residual = 0.01"
    solver_u = "PBiCG:  Solving for Ux, Initial residual = 0.1, Final residual = 0.01"
    if mode == GPU_MODE:
        lines.append("Initializing PETSc")
        lines.append("MatType aijcusparse")
        lines.append("vec_type cuda")
        solver_p = "PETSc:  Solving for p, Initial residual = 0.1, Final residual = 0.01"
        solver_u = "PETSc:  Solving for Ux, Initial residual = 0.1, Final residual = 0.01"
    for step in range(1, iterations + 1):
        decay = 0.1 * (0.9 ** step)
        lines.append(f"Time = {step}")
        lines.append(solver_p.replace("0.1", f"{decay:.6g}", 1))
        lines.append(solver_u.replace("0.1", f"{decay:.6g}", 1))
        lines.append(
            "time step continuity errors : sum local = 1e-8, "
            "global = 1e-9, cumulative = 1e-7"
        )
    lines.append(f"SIMPLE solution converged in {iterations} iterations")
    lines.append("ExecutionTime = 1.0 s")
    lines.append("End")
    return "\n".join(lines) + "\n"


def run_one(
    *,
    study_id: str,
    mesh_level: str,
    mode: str,
    repeat: int,
    work_root: Path,
    budget_path: Path,
    backend: str = "mock",
    image: str = IMAGE,
    repo_root: Path | None = None,
    max_runtime_sec: int = MAX_RUNTIME_SEC,
) -> dict[str, Any]:
    """Run one mesh/mode/repeat. Does not retry. Records why it stopped."""
    study = get_study(study_id)
    require_mode(mode)
    if backend not in {"mock", "docker"}:
        raise ValueError("backend must be mock or docker.")
    budget = load_budget(budget_path)
    assert_can_start(budget, needed_sec=1.0)

    source = project_dir(study, repo_root)
    case_name = validate_case_name(
        f"c{study.study_id}-{mesh_level}-{mode}-r{repeat}".replace(".", "")
    )
    case_dir = work_root / case_name
    _copy_case(source, case_dir)
    mesh = apply_study_mesh(study, case_dir, mesh_level)
    apply_mode_dictionaries(case_dir, mode)
    set_end_time(case_dir, ITERATION_CAP)
    physics = assert_campaign_physics(case_dir)

    out_dir = work_root / "runs" / case_name
    out_dir.mkdir(parents=True, exist_ok=True)
    record: dict[str, Any] = {
        "study": study.study_id,
        "project": study.project,
        "mesh_level": mesh.name,
        "target_cells": mesh.target_cells,
        "cells": mesh.cells,
        "mode": mode,
        "repeat": repeat,
        "backend": backend,
        "image": image,
        "case_dir": str(case_dir),
        "physics": physics,
        "max_runtime_sec": max_runtime_sec,
        "iteration_cap": ITERATION_CAP,
        "target_solve_sec": TARGET_SOLVE_SEC,
        "converged": False,
        "stop_reason": None,
        "offload_confirmed": None,
    }

    started = time.monotonic()
    mesh_started = time.monotonic()
    if backend == "mock":
        mesh_log = _mock_mesh_log(mesh.cells)
        mesh_code = 0
        mesh_time = 0.01
        check_log = mesh_log
    else:
        mesh_log, mesh_code = _docker_logged(
            case_dir,
            mesh_command(),
            mode,
            image,
            max_runtime_sec,
            out_dir / "log.mesh",
        )
        mesh_time = time.monotonic() - mesh_started
        check_log = mesh_log
    (out_dir / "log.blockMesh").write_text(mesh_log, encoding="utf-8")
    (out_dir / "log.checkMesh").write_text(check_log, encoding="utf-8")
    check = parse_check_mesh(check_log)
    record["mesh_time_sec"] = mesh_time
    record["check_mesh"] = check
    if mesh_code != 0 or not check["passed"]:
        record["stop_reason"] = "checkMesh_failed" if mesh_code == 0 else "mesh_failed"
        record["within_target"] = False
        return _finish(record, budget, budget_path, started, out_dir)

    remaining = max_runtime_sec - (time.monotonic() - started)
    if remaining <= 1:
        record["stop_reason"] = "wall_clock"
        return _finish(record, budget, budget_path, started, out_dir)

    solve_started = time.monotonic()
    if backend == "mock":
        solve_log = _mock_solver_log(mode=mode)
        solve_code = 0
        stop_reason = None
    else:
        solve_log, solve_code, stop_reason = _solve_monitored(
            case_dir,
            solve_command(mode),
            mode,
            image,
            int(remaining),
            out_dir / "log.simpleFoam",
        )
    solve_time = time.monotonic() - solve_started
    (out_dir / "log.simpleFoam").write_text(solve_log, encoding="utf-8")
    parsed = parse_solver_log(solve_log)
    record["solve_time_sec"] = solve_time
    record["iterations"] = parsed["iterations"]
    record["solver"] = parsed
    record["solve_returncode"] = solve_code
    if stop_reason:
        record["stop_reason"] = stop_reason
    elif parsed["stop_reason"]:
        record["stop_reason"] = parsed["stop_reason"]
    elif solve_code == 124:
        record["stop_reason"] = "wall_clock"
    elif parsed["converged"] and solve_code == 0:
        record["converged"] = True
        record["stop_reason"] = "converged"
    elif parsed["iterations"] and parsed["iterations"] >= ITERATION_CAP:
        record["stop_reason"] = "iteration_cap"
    else:
        record["stop_reason"] = "solver_failed" if solve_code != 0 else "not_converged"

    if mode == GPU_MODE:
        report = build_report(
            log_text=solve_log,
            util_text="",
            apps_text="",
            before_text="",
            wall_time_sec=solve_time,
            solver="simpleFoam",
        )
        record["offload_confirmed"] = report["offload_confirmed"]
        record["gpu_verification"] = report
        _write_json(out_dir / "gpu_verification.json", report)
        if backend == "docker" and not report["offload_confirmed"]:
            record["converged"] = False
            record["stop_reason"] = "offload_not_confirmed"
    record["within_target"] = bool(
        record["converged"] and solve_time <= TARGET_SOLVE_SEC
    )
    record["over_target"] = bool(record["converged"] and solve_time > TARGET_SOLVE_SEC)
    return _finish(record, budget, budget_path, started, out_dir)


def _finish(
    record: dict[str, Any],
    budget: dict[str, Any],
    budget_path: Path,
    started: float,
    out_dir: Path,
) -> dict[str, Any]:
    elapsed = time.monotonic() - started
    record["wall_time_sec"] = elapsed
    charge(
        budget,
        elapsed,
        f"{record['study']}:{record['mesh_level']}:{record['mode']}:r{record['repeat']}",
    )
    save_budget(budget_path, budget)
    record["campaign_used_sec"] = budget["used_sec"]
    record["campaign_stopped"] = budget.get("stopped", False)
    _write_json(out_dir / "run.json", record)
    return record


def _docker_logged(
    case_dir: Path,
    command: str,
    mode: str,
    image: str,
    timeout_sec: int,
    log_path: Path,
) -> tuple[str, int]:
    argv = docker_argv(
        case_dir=case_dir,
        command=command,
        mode=mode,
        image=image,
        timeout_sec=timeout_sec,
    )
    proc = subprocess.run(argv, capture_output=True, text=True, check=False)
    text = (proc.stdout or "") + (proc.stderr or "")
    log_path.write_text(text, encoding="utf-8")
    return text, proc.returncode


def _solve_monitored(
    case_dir: Path,
    command: str,
    mode: str,
    image: str,
    timeout_sec: int,
    log_path: Path,
) -> tuple[str, int, str | None]:
    argv = docker_argv(
        case_dir=case_dir,
        command=command,
        mode=mode,
        image=image,
        timeout_sec=None,
    )
    env = os.environ.copy()
    proc = subprocess.Popen(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    chunks: list[str] = []
    stop_reason = None
    deadline = time.monotonic() + timeout_sec
    assert proc.stdout is not None
    try:
        while True:
            if time.monotonic() > deadline:
                proc.kill()
                stop_reason = "wall_clock"
                break
            line = proc.stdout.readline()
            if line:
                chunks.append(line)
                reason = early_stop_reason("".join(chunks))
                if reason:
                    proc.kill()
                    stop_reason = reason
                    break
            elif proc.poll() is not None:
                rest = proc.stdout.read()
                if rest:
                    chunks.append(rest)
                break
            else:
                time.sleep(0.05)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
    text = "".join(chunks)
    log_path.write_text(text, encoding="utf-8")
    code = 124 if stop_reason == "wall_clock" else (proc.returncode or 0)
    return text, code, stop_reason
