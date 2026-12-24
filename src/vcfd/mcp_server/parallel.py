"""Local parallel MPI helpers for start_solver.

Serial runs (num_procs == 1) do not use this module. Parallel runs write
system/decomposeParDict inside the case directory and build the
decomposePar / mpirun / reconstructPar sequence.
"""

from __future__ import annotations

import re
from pathlib import Path

MIN_NUM_PROCS = 1
MAX_NUM_PROCS = 64

# Proven Open MPI flags from the campaign harness on opencfd/openfoam-default:2506
# and the CUDA image: containers run as root, and Docker may expose fewer slots
# than hardware threads unless --use-hwthread-cpus is set.
MPIRUN_FLAGS = ("--allow-run-as-root", "--use-hwthread-cpus")

_SUBDOMAINS = re.compile(r"numberOfSubdomains\s+(\d+)\s*;")


def validate_num_procs(num_procs: object) -> int:
    """Return num_procs when it is an int in 1..64. Raise ValueError otherwise."""
    if isinstance(num_procs, bool) or not isinstance(num_procs, int):
        raise ValueError(
            f"num_procs must be an integer from {MIN_NUM_PROCS} to {MAX_NUM_PROCS}, "
            f"got {num_procs!r}."
        )
    if num_procs < MIN_NUM_PROCS or num_procs > MAX_NUM_PROCS:
        raise ValueError(
            f"num_procs must be an integer from {MIN_NUM_PROCS} to {MAX_NUM_PROCS}, "
            f"got {num_procs}."
        )
    return num_procs


def decompose_par_dict_text(num_procs: int) -> str:
    """Standard Scotch decomposeParDict for the given rank count."""
    n = validate_num_procs(num_procs)
    return f"""/*--------------------------------*- C++ -*----------------------------------*\\
| =========                 |                                                 |
| \\\\      /  F ield         | OpenFOAM: The Open Source CFD Toolbox           |
|  \\\\    /   O peration     | Version:  v2506                                 |
|   \\\\  /    A nd           | Web:      www.openfoam.com                      |
|    \\\\/     M anipulation  |                                                 |
\\*---------------------------------------------------------------------------*/
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      decomposeParDict;
}}
// * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * //

numberOfSubdomains {n};

method          scotch;

// ************************************************************************* //
"""


def read_number_of_subdomains(text: str) -> int | None:
    match = _SUBDOMAINS.search(text)
    if not match:
        return None
    return int(match.group(1))


def decompose_par_dict_path(case_dir: Path) -> Path:
    """Return system/decomposeParDict jailed to the resolved case directory."""
    case_root = case_dir.resolve()
    system = case_root / "system"
    system.mkdir(parents=True, exist_ok=True)
    resolved_system = system.resolve()
    if not resolved_system.is_relative_to(case_root):
        raise ValueError("system directory escapes the case directory.")
    path = resolved_system / "decomposeParDict"
    if path.exists() or path.is_symlink():
        resolved = path.resolve()
        if not resolved.is_relative_to(case_root):
            raise ValueError("decomposeParDict path escapes the case directory.")
        return resolved
    return path


def write_decompose_par_dict(case_dir: Path, num_procs: int) -> Path:
    """Create or update decomposeParDict when numberOfSubdomains differs."""
    n = validate_num_procs(num_procs)
    path = decompose_par_dict_path(case_dir)
    if path.is_file():
        existing = read_number_of_subdomains(path.read_text(encoding="utf-8", errors="replace"))
        if existing == n:
            return path
    path.write_text(decompose_par_dict_text(n), encoding="utf-8")
    return path


def parallel_solve_steps(solver: str, num_procs: int) -> list[list[str]]:
    """Ordered OpenFOAM/MPI argv lists for a parallel solve."""
    n = validate_num_procs(num_procs)
    if n == 1:
        raise ValueError("parallel_solve_steps requires num_procs > 1.")
    return [
        ["decomposePar", "-force"],
        ["mpirun", *MPIRUN_FLAGS, "-np", str(n), solver, "-parallel"],
        ["reconstructPar", "-latestTime"],
    ]


def parallel_commands_run(solver: str, num_procs: int) -> list[str]:
    return [" ".join(step) for step in parallel_solve_steps(solver, num_procs)]


def parallel_solve_shell(solver: str, num_procs: int) -> str:
    """Join the parallel steps so reconstructPar runs only after a successful solve."""
    return " && ".join(parallel_commands_run(solver, num_procs))
