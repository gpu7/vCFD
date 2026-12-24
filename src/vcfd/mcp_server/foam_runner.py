"""OpenFOAM command execution: mock, Docker, or native."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from vcfd.config import OpenFOAMMode, OpenFOAMRuntime, Settings
from vcfd.mcp_server.gmsh_boundary import mock_gmsh_boundary
from vcfd.mcp_server.parallel import parallel_solve_shell, parallel_solve_steps
from vcfd.mcp_server.snappy import mesh_commands, mesh_shell


@dataclass
class RunResult:
    returncode: int
    stdout: str
    command: list[str]
    mode: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0


class FoamRunner:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def run(
        self,
        case_dir: Path,
        args: list[str],
        *,
        timeout: int | None = 600,
    ) -> RunResult:
        mode = self.settings.openfoam_mode
        if mode == OpenFOAMMode.MOCK:
            return self._run_mock(case_dir, args)
        if mode == OpenFOAMMode.DOCKER:
            return self._run_docker(case_dir, args, timeout=timeout)
        if mode == OpenFOAMMode.NATIVE:
            return self._run_native(case_dir, args, timeout=timeout)
        raise ValueError(f"Unknown OpenFOAM mode: {mode}")

    def build_command(self, case_dir: Path, args: list[str]) -> list[str]:
        """Build argv for async job launch (non-mock)."""
        mode = self.settings.openfoam_mode
        if mode == OpenFOAMMode.MOCK:
            return ["python3", "-c", self._mock_script(case_dir, args)]
        if mode == OpenFOAMMode.DOCKER:
            return self._docker_argv(case_dir, args)
        if mode == OpenFOAMMode.NATIVE:
            return self._native_argv(case_dir, args)
        raise ValueError(f"Unknown OpenFOAM mode: {mode}")

    def run_mesh(
        self,
        case_dir: Path,
        *,
        timeout: int | None = 600,
        mesher: str = "auto",
    ) -> RunResult:
        """Mesh a case: blockMesh, or the snappyHexMesh pipeline when configured."""
        try:
            steps = mesh_commands(case_dir, mesher=mesher)
        except ValueError as exc:
            return RunResult(1, str(exc), ["mesh"], self.settings.openfoam_mode.value)
        logs: list[str] = []
        last = RunResult(1, "No mesh commands.", ["mesh"], self.settings.openfoam_mode.value)
        for args in steps:
            last = self.run(case_dir, args, timeout=timeout)
            logs.append(f"==> {' '.join(args)}\n{last.stdout}")
            if not last.ok:
                return RunResult(
                    last.returncode,
                    "\n".join(logs),
                    last.command,
                    last.mode,
                )
        return RunResult(0, "\n".join(logs), last.command, last.mode)

    def build_solver_command(
        self,
        case_dir: Path,
        solver: str,
        *,
        num_procs: int = 1,
    ) -> list[str]:
        """Argv for an async solver job. num_procs == 1 keeps the serial command."""
        if num_procs == 1:
            return self.build_command(case_dir, [solver])
        mode = self.settings.openfoam_mode
        if mode == OpenFOAMMode.MOCK:
            return ["python3", "-c", self._mock_parallel_script(case_dir, solver, num_procs)]
        shell = parallel_solve_shell(solver, num_procs)
        if mode == OpenFOAMMode.DOCKER:
            return self._docker_shell(case_dir, shell)
        if mode == OpenFOAMMode.NATIVE:
            return self._native_shell(case_dir, shell)
        raise ValueError(f"Unknown OpenFOAM mode: {mode}")

    def run_parallel_solve(
        self,
        case_dir: Path,
        solver: str,
        num_procs: int,
        *,
        timeout: int | None = 600,
    ) -> RunResult:
        """Run decomposePar, the parallel solver, then reconstructPar -latestTime."""
        logs: list[str] = []
        last = RunResult(
            1,
            "No parallel solver commands.",
            ["parallel"],
            self.settings.openfoam_mode.value,
        )
        for args in parallel_solve_steps(solver, num_procs):
            last = self.run(case_dir, args, timeout=timeout)
            logs.append(f"==> {' '.join(args)}\n{last.stdout}")
            if not last.ok:
                return RunResult(
                    last.returncode,
                    "\n".join(logs),
                    last.command,
                    last.mode,
                )
        return RunResult(0, "\n".join(logs), last.command, last.mode)

    def build_mesh_command(self, case_dir: Path, mesher: str = "auto") -> list[str]:
        """Argv for an async mesh job. CAD cases run the snappyHexMesh chain."""
        steps = mesh_commands(case_dir, mesher=mesher)
        mode = self.settings.openfoam_mode
        if mode == OpenFOAMMode.MOCK:
            return ["python3", "-c", self._mock_mesh_script(case_dir, mesher=mesher)]
        shell = mesh_shell(steps)
        if mode == OpenFOAMMode.DOCKER:
            return self._docker_shell(case_dir, shell)
        if mode == OpenFOAMMode.NATIVE:
            return self._native_shell(case_dir, shell)
        raise ValueError(f"Unknown OpenFOAM mode: {mode}")

    def _write_mock_polymesh(self, case_dir: Path) -> None:
        poly = case_dir / "constant" / "polyMesh"
        poly.mkdir(parents=True, exist_ok=True)
        (poly / "points").write_text("// mock points\n", encoding="utf-8")
        (poly / "owner").write_text("// mock owner\n", encoding="utf-8")
        (poly / "neighbour").write_text("// mock neighbour\n", encoding="utf-8")
        (poly / "faces").write_text("// mock faces\n", encoding="utf-8")
        (poly / "boundary").write_text("// mock boundary\n", encoding="utf-8")

    def _run_mock(self, case_dir: Path, args: list[str]) -> RunResult:
        cmd = args[0] if args else "unknown"
        # Simulate common OpenFOAM utilities for offline tests.
        if cmd == "blockMesh":
            self._write_mock_polymesh(case_dir)
            out = (
                "/* mock blockMesh */\n"
                "Mesh OK.\n"
                "nCells: 400\n"
                "Max non-orthogonality = 0\n"
            )
            return RunResult(0, out, ["mock", *args], "mock")
        if cmd == "surfaceFeatureExtract":
            tri = case_dir / "constant" / "triSurface"
            tri.mkdir(parents=True, exist_ok=True)
            written = 0
            if tri.is_dir():
                for stl in sorted(tri.glob("*.stl")):
                    (tri / f"{stl.stem}.eMesh").write_text(
                        f"/* mock features for {stl.name} */\n",
                        encoding="utf-8",
                    )
                    written += 1
            out = f"/* mock surfaceFeatureExtract */\nExtracted features from {written} surfaces.\n"
            return RunResult(0, out, ["mock", *args], "mock")
        if cmd == "gmshToFoam":
            self._write_mock_polymesh(case_dir)
            boundary = case_dir / "constant" / "polyMesh" / "boundary"
            boundary.write_text(mock_gmsh_boundary(), encoding="utf-8")
            msh = args[1] if len(args) > 1 else "mesh.msh"
            out = (
                "/* mock gmshToFoam */\n"
                f"Reading mesh from {msh}\n"
                "Mesh OK.\n"
                "nCells: 1\n"
            )
            return RunResult(0, out, ["mock", *args], "mock")
        if cmd == "snappyHexMesh":
            self._write_mock_polymesh(case_dir)
            out = (
                "/* mock snappyHexMesh */\n"
                "Mesh OK.\n"
                "nCells: 800\n"
                "cells: 800\n"
                "Max non-orthogonality = 0\n"
            )
            return RunResult(0, out, ["mock", *args], "mock")
        if cmd == "checkMesh":
            out = (
                "/* mock checkMesh */\n"
                "Mesh stats\n"
                "    cells: 400\n"
                "    faces: 1600\n"
                "    points: 500\n"
                "Max non-orthogonality = 0 OK.\n"
                "Mesh OK.\n"
            )
            return RunResult(0, out, ["mock", *args], "mock")
        if cmd in {"simpleFoam", "foamRun", "pimpleFoam", "icoFoam"}:
            return self._mock_solver_result(case_dir, args)
        if cmd == "mpirun":
            solver = _solver_from_mpirun(args)
            if solver is None:
                return RunResult(
                    1,
                    "/* mock mpirun */\nCould not find a solver after -np.\n",
                    ["mock", *args],
                    "mock",
                )
            return self._mock_solver_result(case_dir, [solver, "-parallel"])
        if cmd == "decomposePar":
            out = "/* mock decomposePar */\nDecomposed mesh.\nEnd\n"
            return RunResult(0, out, ["mock", *args], "mock")
        if cmd == "reconstructPar":
            out = "/* mock reconstructPar */\nReconstructed latest time.\nEnd\n"
            return RunResult(0, out, ["mock", *args], "mock")
        if cmd == "foamToVTK":
            vtk = case_dir / "VTK"
            vtk.mkdir(parents=True, exist_ok=True)
            (vtk / "case.vtk").write_text("# vtk DataFile mock\n", encoding="utf-8")
            return RunResult(0, "/* mock foamToVTK */\n", ["mock", *args], "mock")
        return RunResult(0, f"/* mock ran: {' '.join(args)} */\n", ["mock", *args], "mock")

    def _mock_script(self, case_dir: Path, args: list[str]) -> str:
        # For async mock jobs we re-invoke FoamRunner synchronously via a tiny script.
        return (
            "from pathlib import Path\n"
            "from vcfd.config import Settings, OpenFOAMMode\n"
            "from vcfd.mcp_server.foam_runner import FoamRunner\n"
            f"s = Settings(openfoam_mode=OpenFOAMMode.MOCK, "
            f"cases_root=Path({str(case_dir.parent)!r}))\n"
            f"r = FoamRunner(s).run(Path({str(case_dir)!r}), {args!r})\n"
            "print(r.stdout)\n"
            "raise SystemExit(r.returncode)\n"
        )

    def _mock_solver_result(self, case_dir: Path, args: list[str]) -> RunResult:
        # Write a fake time directory with minimal U/p so post tools can run.
        tdir = case_dir / "1000"
        tdir.mkdir(parents=True, exist_ok=True)
        (tdir / "U").write_text(
            _mock_u_field(),
            encoding="utf-8",
        )
        (tdir / "p").write_text(
            _mock_p_field(),
            encoding="utf-8",
        )
        out = (
            "/* mock solver */\n"
            "Time = 1000\n"
            "smoothSolver:  Solving for Ux, Initial residual = 1e-06, Final residual = 1e-08\n"
            "DICPCG:  Solving for p, Initial residual = 1e-06, Final residual = 1e-08\n"
            "ExecutionTime = 0.1 s\n"
            "End\n"
        )
        return RunResult(0, out, ["mock", *args], "mock")

    def _mock_parallel_script(self, case_dir: Path, solver: str, num_procs: int) -> str:
        return (
            "from pathlib import Path\n"
            "from vcfd.config import Settings, OpenFOAMMode\n"
            "from vcfd.mcp_server.foam_runner import FoamRunner\n"
            f"s = Settings(openfoam_mode=OpenFOAMMode.MOCK, "
            f"cases_root=Path({str(case_dir.parent)!r}))\n"
            f"r = FoamRunner(s).run_parallel_solve("
            f"Path({str(case_dir)!r}), {solver!r}, {num_procs!r})\n"
            "print(r.stdout)\n"
            "raise SystemExit(r.returncode)\n"
        )

    def _mock_mesh_script(self, case_dir: Path, mesher: str = "auto") -> str:
        return (
            "from pathlib import Path\n"
            "from vcfd.config import Settings, OpenFOAMMode\n"
            "from vcfd.mcp_server.foam_runner import FoamRunner\n"
            f"s = Settings(openfoam_mode=OpenFOAMMode.MOCK, "
            f"cases_root=Path({str(case_dir.parent)!r}))\n"
            f"r = FoamRunner(s).run_mesh(Path({str(case_dir)!r}), mesher={mesher!r})\n"
            "print(r.stdout)\n"
            "raise SystemExit(r.returncode)\n"
        )

    def _docker_argv(self, case_dir: Path, args: list[str]) -> list[str]:
        foam_cmd = " ".join(shlex_quote(a) for a in args)
        return self._docker_shell(case_dir, foam_cmd)

    def _docker_shell(self, case_dir: Path, foam_cmd: str) -> list[str]:
        if not shutil.which("docker"):
            raise RuntimeError("docker not found on PATH; install Docker or use mock/native mode.")
        case_dir = case_dir.resolve()
        image = self.settings.resolve_openfoam_image()
        # Mount the case parent so each case is /work/<case_name> inside the container.
        # Curle and probe output stay under the case (postProcessing/) on that mount.
        mount = str(case_dir.parent)
        inner = f"/work/{case_dir.name}"
        # Must cd after sourcing bash.rc — OpenFOAM entry env may start in /root.
        source = (
            "if [ -f /openfoam/bash.rc ]; then . /openfoam/bash.rc; "
            "elif [ -f /usr/lib/openfoam/openfoam2506/etc/bashrc ]; then "
            ". /usr/lib/openfoam/openfoam2506/etc/bashrc; "
            "elif [ -f /opt/vcfd-openfoam/etc/bashrc ]; then "
            ". /opt/vcfd-openfoam/etc/bashrc; fi; "
        )
        gpu = self.settings.openfoam_runtime == OpenFOAMRuntime.GPU
        if gpu:
            # OpenFOAM etc/bashrc returns non-zero when optional prefs.sh is
            # absent. set -e before that source aborts the container.
            shell = f"{source}set -e; cd {shlex_quote(inner)}; {foam_cmd}"
        else:
            shell = f"set -e; {source}cd {shlex_quote(inner)}; {foam_cmd}"
        cmd = ["docker", "run", "--rm"]
        platform = self.settings.openfoam_docker_platform
        if platform:
            cmd.extend(["--platform", platform])
        # --gpus only on an explicit GPU runtime. The voice AMI is CPU.
        # An empty device list still requests every GPU on that runtime.
        if gpu:
            cmd.extend(["--gpus", self.settings.openfoam_gpus or "all"])
            # Ubuntu SYSTEMOPENMPI is not CUDA-aware. PETSc error 76 otherwise.
            petsc_options = os.environ.get("PETSC_OPTIONS") or "-use_gpu_aware_mpi 0"
            cmd.extend(["-e", f"PETSC_OPTIONS={petsc_options}"])
        cmd.extend(["-v", f"{mount}:/work"])
        for extra in self.settings.extra_mounts():
            cmd.extend(["-v", extra])
        cmd.extend([image, "bash", "-lc", shell])
        return cmd

    def _native_argv(self, case_dir: Path, args: list[str]) -> list[str]:
        foam_cmd = " ".join(shlex_quote(a) for a in args)
        return self._native_shell(case_dir, foam_cmd)

    def _native_shell(self, case_dir: Path, foam_cmd: str) -> list[str]:
        bashrc = self.settings.openfoam_bashrc or ""
        if bashrc:
            shell = f"source {shlex_quote(bashrc)} && cd {shlex_quote(str(case_dir))} && {foam_cmd}"
        else:
            shell = f"cd {shlex_quote(str(case_dir))} && {foam_cmd}"
        return ["bash", "-lc", shell]

    def _run_docker(self, case_dir: Path, args: list[str], timeout: int | None) -> RunResult:
        cmd = self._docker_argv(case_dir, args)
        return self._exec(cmd, timeout=timeout, mode="docker")

    def _run_native(self, case_dir: Path, args: list[str], timeout: int | None) -> RunResult:
        cmd = self._native_argv(case_dir, args)
        return self._exec(cmd, timeout=timeout, mode="native")

    def _exec(self, cmd: list[str], *, timeout: int | None, mode: str) -> RunResult:
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            out = (exc.stdout or "") + (exc.stderr or "")
            return RunResult(124, str(out), cmd, mode)
        out = (proc.stdout or "") + (proc.stderr or "")
        return RunResult(proc.returncode, out, cmd, mode)


def shlex_quote(s: str) -> str:
    return "'" + s.replace("'", "'\"'\"'") + "'"


def _solver_from_mpirun(args: list[str]) -> str | None:
    """Return the solver token after `mpirun ... -np N <solver>`."""
    try:
        np_at = args.index("-np")
    except ValueError:
        return None
    solver_at = np_at + 2
    if solver_at >= len(args):
        return None
    return args[solver_at]


def _mock_u_field() -> str:
    return """/*--------------------------------*- C++ -*----------------------------------*\\
| mock U field for tests                                                     |
\\*---------------------------------------------------------------------------*/
FoamFile
{
    version     2.0;
    format      ascii;
    class       volVectorField;
    object      U;
}
// * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * //

dimensions      [0 1 -1 0 0 0 0];

internalField   uniform (1 0 0);

boundaryField
{
    inlet
    {
        type            fixedValue;
        value           uniform (1 0 0);
    }
    outlet
    {
        type            zeroGradient;
    }
    walls
    {
        type            noSlip;
    }
    frontAndBack
    {
        type            empty;
    }
}

// ************************************************************************* //
"""


def _mock_p_field() -> str:
    return """/*--------------------------------*- C++ -*----------------------------------*\\
| mock p field for tests                                                     |
\\*---------------------------------------------------------------------------*/
FoamFile
{
    version     2.0;
    format      ascii;
    class       volScalarField;
    object      p;
}
// * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * //

dimensions      [0 2 -2 0 0 0 0];

internalField   uniform 0;

boundaryField
{
    inlet
    {
        type            zeroGradient;
    }
    outlet
    {
        type            fixedValue;
        value           uniform 0;
    }
    walls
    {
        type            zeroGradient;
    }
    frontAndBack
    {
        type            empty;
    }
}

// ************************************************************************* //
"""
