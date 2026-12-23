"""CPU-only and CPU+GPU dictionary selection and docker argv."""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

from vcfd.campaign.constants import (
    GPU_MODE,
    IMAGE,
    MODES,
    OPENFOAM_SOURCE,
    PARALLEL_RANKS,
    PETSC_OPTIONS_DEFAULT,
)

_END_TIME = re.compile(r"(endTime\s+)\S+;")


def require_mode(mode: str) -> str:
    if mode not in MODES:
        allowed = ", ".join(MODES)
        raise ValueError(f"Unknown mode {mode!r}. Use one of: {allowed}.")
    return mode


def apply_mode_dictionaries(case_dir: Path, mode: str) -> dict[str, str]:
    """Install CPU or GPU dictionaries on a workspace copy.

    CPU modes leave GAMG/PBiCG in place even when .gpu files exist.
    CPU+GPU copies controlDict.gpu and fvSolution.gpu over the CPU files.
    """
    require_mode(mode)
    system = case_dir / "system"
    cpu_control = (system / "controlDict").read_text(encoding="utf-8")
    cpu_solution = (system / "fvSolution").read_text(encoding="utf-8")
    if mode == GPU_MODE:
        gpu_control = system / "controlDict.gpu"
        gpu_solution = system / "fvSolution.gpu"
        if not gpu_control.is_file() or not gpu_solution.is_file():
            raise FileNotFoundError(
                "CPU+GPU mode needs system/controlDict.gpu and system/fvSolution.gpu."
            )
        (system / "controlDict").write_text(
            gpu_control.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        (system / "fvSolution").write_text(
            gpu_solution.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        solver_path = "petsc-cuda"
    else:
        if "GAMG" not in cpu_solution or "petsc" in cpu_solution.lower():
            raise ValueError("CPU-only mode requires the committed GAMG/PBiCG fvSolution.")
        if "petscFoam" in cpu_control:
            raise ValueError("CPU-only mode must not load petscFoam.")
        solver_path = "gamg-pbicg"
    return {
        "mode": mode,
        "solver_path": solver_path,
        "gpus": "all" if mode == GPU_MODE else "",
    }


def set_end_time(case_dir: Path, end_time: int) -> None:
    """Cap SIMPLE iterations on the workspace copy of controlDict."""
    path = case_dir / "system" / "controlDict"
    text = path.read_text(encoding="utf-8")
    updated, count = _END_TIME.subn(rf"\g<1>{end_time};", text, count=1)
    if count != 1:
        raise ValueError("controlDict is missing endTime.")
    path.write_text(updated, encoding="utf-8")


def petsc_options() -> str:
    return os.environ.get("PETSC_OPTIONS") or PETSC_OPTIONS_DEFAULT


def docker_argv(
    *,
    case_dir: Path,
    command: str,
    mode: str,
    image: str = IMAGE,
    timeout_sec: int | None = None,
    container_name: str | None = None,
) -> list[str]:
    """Build docker argv. Sources OpenFOAM before set -e. CPU modes omit --gpus."""
    require_mode(mode)
    case_dir = case_dir.resolve()
    parent = str(case_dir.parent)
    inner = f"/work/{case_dir.name}"
    shell = f"{OPENFOAM_SOURCE}cd {shlex.quote(inner)} && {command}"
    argv = ["docker", "run", "--rm"]
    if container_name:
        argv.extend(["--name", container_name])
    if mode == GPU_MODE:
        argv.extend(["--gpus", "all", "-e", f"PETSC_OPTIONS={petsc_options()}"])
    argv.extend(["-v", f"{parent}:/work", image, "bash", "-lc", shell])
    if timeout_sec is not None:
        argv = ["timeout", str(timeout_sec), *argv]
    return argv


def container_name_for(case_dir: Path, stage: str) -> str:
    """Docker name so an early stop can kill the container, not only the client."""
    raw = f"vcfd-{case_dir.name}-{stage}-{os.getpid()}"
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "-", raw)
    if not cleaned[0].isalnum():
        cleaned = f"c{cleaned}"
    return cleaned[:63]


def mesh_command(study_id: str = "1") -> str:
    if str(study_id) in {"2", "3"}:
        return "blockMesh && snappyHexMesh -overwrite && checkMesh"
    return "blockMesh && checkMesh"


def solve_command(mode: str, solver: str = "simpleFoam") -> str:
    require_mode(mode)
    if mode == "cpu-parallel":
        return (
            "decomposePar && "
            "mpirun --allow-run-as-root --use-hwthread-cpus "
            f"-np {PARALLEL_RANKS} {solver} -parallel "
            "&& reconstructPar"
        )
    return solver
