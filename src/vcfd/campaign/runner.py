"""One guarded campaign run: copy, mesh, checkMesh, solve, record."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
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
from vcfd.campaign.fields import extract_run_metrics, parse_p_log, parse_phi_log
from vcfd.campaign.logs import early_stop_reason, parse_check_mesh, parse_solver_log
from vcfd.campaign.modes import (
    apply_mode_dictionaries,
    container_name_for,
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

GPU_POLL_SEC = 0.2


def _docker_root(image: str, parent: Path, command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "run", "--rm", "-v", f"{parent.resolve()}:/cleanup", image, *command],
        capture_output=True,
        text=True,
        check=False,
    )


def restore_host_owner(path: Path, image: str = IMAGE) -> None:
    """Give container output back to the host user so a rerun needs no sudo."""
    if not path.exists():
        return
    _docker_root(
        image,
        path.parent,
        ["chown", "-R", f"{os.getuid()}:{os.getgid()}", f"/cleanup/{path.name}"],
    )


def remove_run_path(path: Path, image: str = IMAGE) -> None:
    """Delete a previous run directory, including root-owned container output."""
    if not path.exists():
        return
    try:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        return
    except PermissionError:
        pass
    _docker_root(image, path.parent, ["rm", "-rf", f"/cleanup/{path.name}"])
    if path.exists():
        raise PermissionError(
            f"Could not remove {path} after container cleanup. "
            "The harness does not use sudo on the host."
        )


def _copy_case(source: Path, dest: Path, image: str = IMAGE) -> None:
    if dest.exists():
        remove_run_path(dest, image=image)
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
        solver_p = "PETSc-cg:  Solving for p, Initial residual = 0.1, Final residual = 0.01"
        solver_u = "PETSc-bicg:  Solving for Ux, Initial residual = 0.1, Final residual = 0.01"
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


def stop_container(name: str) -> None:
    """Kill and remove a named container. Safe if it has already exited."""
    subprocess.run(
        ["docker", "kill", name],
        capture_output=True,
        text=True,
        check=False,
    )
    subprocess.run(
        ["docker", "rm", "-f", name],
        capture_output=True,
        text=True,
        check=False,
    )
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        inspect = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", name],
            capture_output=True,
            text=True,
            check=False,
        )
        running = (inspect.stdout or "").strip().lower()
        if inspect.returncode != 0 or running in {"", "false"}:
            return
        time.sleep(0.1)


def _wait_client(proc: subprocess.Popen[str], name: str) -> None:
    if proc.poll() is None:
        proc.kill()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        stop_container(name)
        proc.wait()


class GpuSampler:
    """Poll nvidia-smi while a CPU+GPU solve is running."""

    def __init__(self, out_dir: Path) -> None:
        self.out_dir = out_dir
        self.before_path = out_dir / "nvidia-smi-before.txt"
        self.util_path = out_dir / "nvidia-smi-during-solve.csv"
        self.apps_path = out_dir / "nvidia-smi-apps.csv"
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        before = _nvidia_smi(["nvidia-smi"])
        query = _nvidia_smi(
            [
                "nvidia-smi",
                "--query-gpu=name,driver_version,memory.total",
                "--format=csv,noheader",
            ]
        )
        self.before_path.write_text(
            "# nvidia-smi before the solve\n"
            + before
            + "# name, driver_version, memory.total\n"
            + query,
            encoding="utf-8",
        )
        self.util_path.write_text("", encoding="utf-8")
        self.apps_path.write_text("", encoding="utf-8")
        self._thread = threading.Thread(target=self._poll, daemon=True)
        self._thread.start()

    def stop(self) -> tuple[str, str, str]:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        return (
            _read_text(self.util_path),
            _read_text(self.apps_path),
            _read_text(self.before_path),
        )

    def _poll(self) -> None:
        while not self._stop.is_set():
            util = _nvidia_smi(
                [
                    "nvidia-smi",
                    "--query-gpu=timestamp,utilization.gpu,utilization.memory,memory.used",
                    "--format=csv,noheader",
                ]
            )
            apps = _nvidia_smi(
                [
                    "nvidia-smi",
                    "--query-compute-apps=pid,process_name,used_memory",
                    "--format=csv,noheader",
                ]
            )
            if util:
                with self.util_path.open("a", encoding="utf-8") as handle:
                    handle.write(util if util.endswith("\n") else util + "\n")
            if apps:
                with self.apps_path.open("a", encoding="utf-8") as handle:
                    handle.write(apps if apps.endswith("\n") else apps + "\n")
            self._stop.wait(GPU_POLL_SEC)


def _nvidia_smi(argv: list[str]) -> str:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, check=False, timeout=5)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return ""
    return (proc.stdout or "") + (proc.stderr or "")


def _read_text(path: Path) -> str:
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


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
    _copy_case(source, case_dir, image=image)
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
        "peak_gpu_utilization_pct": None,
        "peak_vram_mib": None,
        "delta_p_pa": None,
        "delta_p_developed_pa": None,
        "delta_p_analytical_pa": None,
        "delta_p_developed_rel_error": None,
        "u_max_m_s": None,
        "u_centerline_m_s": None,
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
            mesh_command(study.study_id),
            mode,
            image,
            max_runtime_sec,
            out_dir / "log.mesh",
            container_name_for(case_dir, "mesh"),
        )
        mesh_time = time.monotonic() - mesh_started
        restore_host_owner(case_dir, image)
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

    sampler = GpuSampler(out_dir) if mode == GPU_MODE and backend == "docker" else None
    if sampler is not None:
        sampler.start()
    solve_started = time.monotonic()
    if backend == "mock":
        solve_log = _mock_solver_log(mode=mode)
        solve_code = 0
        stop_reason = None
        if mode == GPU_MODE:
            util_text = (
                "timestamp, utilization.gpu [%], utilization.memory [%], memory.used [MiB]\n"
                "2026/12/23 17:00:01.000, 54 %, 10 %, 259 MiB\n"
            )
            apps_text = (
                "pid, process_name, used_gpu_memory [MiB]\n"
                "1, simpleFoam, 259 MiB\n"
            )
            before_text = ""
        else:
            util_text = apps_text = before_text = ""
    else:
        solve_log, solve_code, stop_reason = _solve_monitored(
            case_dir,
            solve_command(mode),
            mode,
            image,
            int(remaining),
            out_dir / "log.simpleFoam",
            container_name_for(case_dir, "solve"),
        )
        restore_host_owner(case_dir, image)
        if sampler is not None:
            util_text, apps_text, before_text = sampler.stop()
        else:
            util_text = apps_text = before_text = ""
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

    metrics = extract_run_metrics(case_dir)
    p_log = parse_p_log(solve_log)
    if p_log["delta_p_kinematic"] is not None:
        density = metrics["density_kg_m3"] or 1.0
        metrics["delta_p_kinematic"] = p_log["delta_p_kinematic"]
        metrics["delta_p_pa"] = density * p_log["delta_p_kinematic"]
    record["delta_p_pa"] = metrics["delta_p_pa"]
    record["delta_p_kinematic"] = metrics["delta_p_kinematic"]
    record["delta_p_developed_pa"] = metrics.get("delta_p_developed_pa")
    record["delta_p_developed_kinematic"] = metrics.get("delta_p_developed_kinematic")
    record["delta_p_analytical_pa"] = metrics.get("delta_p_analytical_pa")
    record["delta_p_developed_rel_error"] = metrics.get("delta_p_developed_rel_error")
    record["developed_window_m"] = metrics.get("developed_window_m")
    record["u_max_m_s"] = metrics["u_max_m_s"]
    record["u_centerline_m_s"] = metrics["u_centerline_m_s"]
    record["density_kg_m3"] = metrics["density_kg_m3"]
    record["metrics_time"] = metrics["metrics_time"]
    phi = parse_phi_log(solve_log)
    record["flow_split_left"] = phi["flow_split_left"] or metrics.get("flow_split_left")
    record["flow_split_right"] = phi["flow_split_right"] or metrics.get("flow_split_right")
    record["mass_balance_rel"] = (
        phi["mass_balance_rel"]
        if phi["mass_balance_rel"] is not None
        else metrics.get("mass_balance_rel")
    )
    record["phi"] = phi

    if mode == GPU_MODE:
        report = build_report(
            log_text=solve_log,
            util_text=util_text,
            apps_text=apps_text,
            before_text=before_text,
            wall_time_sec=solve_time,
            solver="simpleFoam",
        )
        ran_ok = (
            solve_code == 0
            and record.get("stop_reason") == "converged"
            and bool(parsed.get("ended") or parsed.get("converged"))
        )
        confirmed = bool(report["offload_confirmed"] and ran_ok)
        report["offload_confirmed"] = confirmed
        record["offload_confirmed"] = confirmed
        record["peak_gpu_utilization_pct"] = report["peak_gpu_utilization_pct"]
        record["peak_vram_mib"] = report["peak_vram_mib"]
        record["gpu_verification"] = report
        _write_json(out_dir / "gpu_verification.json", report)
        if backend == "docker" and not confirmed:
            record["converged"] = False
            if record.get("stop_reason") == "converged":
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
    container_name: str,
) -> tuple[str, int]:
    argv = docker_argv(
        case_dir=case_dir,
        command=command,
        mode=mode,
        image=image,
        timeout_sec=None,
        container_name=container_name,
    )
    proc = subprocess.Popen(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=os.environ.copy(),
    )
    timed_out = False
    try:
        stdout, _stderr = proc.communicate(timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        timed_out = True
        stop_container(container_name)
        _wait_client(proc, container_name)
        stdout, _stderr = proc.communicate()
    text = stdout or ""
    if timed_out:
        stop_container(container_name)
        text = text + "\nwall_clock: mesh container killed after timeout.\n"
        log_path.write_text(text, encoding="utf-8")
        return text, 124
    log_path.write_text(text, encoding="utf-8")
    return text, proc.returncode or 0


def _solve_monitored(
    case_dir: Path,
    command: str,
    mode: str,
    image: str,
    timeout_sec: int,
    log_path: Path,
    container_name: str,
) -> tuple[str, int, str | None]:
    argv = docker_argv(
        case_dir=case_dir,
        command=command,
        mode=mode,
        image=image,
        timeout_sec=None,
        container_name=container_name,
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
                stop_container(container_name)
                _wait_client(proc, container_name)
                stop_reason = "wall_clock"
                break
            line = proc.stdout.readline()
            if line:
                chunks.append(line)
                reason = early_stop_reason("".join(chunks))
                if reason:
                    stop_container(container_name)
                    _wait_client(proc, container_name)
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
            stop_container(container_name)
            _wait_client(proc, container_name)
        else:
            proc.wait()
    text = "".join(chunks)
    log_path.write_text(text, encoding="utf-8")
    code = 124 if stop_reason == "wall_clock" else (proc.returncode or 0)
    return text, code, stop_reason
