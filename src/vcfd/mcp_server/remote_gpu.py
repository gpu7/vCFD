"""Remote GPU/MPI solver execution on an already-running openfoam-gpu host.

This module SSHs to a host configured by VCFD_GPU_* settings. It never
launches, starts, stops, or modifies EC2 instances or other AWS resources.
"""

from __future__ import annotations

import re
import shlex
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vcfd.campaign.constants import OPENFOAM_SOURCE, PETSC_OPTIONS_DEFAULT
from vcfd.case_access import resolve_working_case
from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server.case_spec import SOLVER_NAME_RE
from vcfd.mcp_server.foam_runner import _mock_p_field, _mock_u_field
from vcfd.mcp_server.parallel import (
    parallel_commands_run,
    parallel_solve_shell,
    validate_num_procs,
    write_decompose_par_dict,
)
from vcfd.mcp_server.paths import validate_case_name

BACKENDS = ("auto", "local", "gpu")
AUTO_PROBE_CONNECT_TIMEOUT = 3
FALLBACK_UNCONFIGURED = "openfoam-gpu not configured"
FALLBACK_UNREACHABLE = "openfoam-gpu unreachable; fell back to local CPU"
HOST_UNREACHABLE = (
    "Could not reach the remote GPU host over SSH. "
    "Verify that openfoam-gpu is running, and run ./update-aws-sg-my-ip.sh "
    "if your IP address changed. This tool does not start or stop EC2 instances."
)
MISSING_GPU_CONFIG = (
    "Remote GPU execution requires VCFD_GPU_HOST and VCFD_GPU_SSH_KEY. "
    "Set them to the already-running openfoam-gpu host and its SSH key. "
    "This tool does not start or stop EC2 instances."
)

_HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,252}$")
_USER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9._-]{0,31}$")
_REMOTE_DIR_RE = re.compile(r"^/[A-Za-z0-9._/-]{1,255}$")
_IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,255}$")
_KEY_PATH_RE = re.compile(r"^[A-Za-z0-9._~+/-]+$")
_SOLVER_ALLOW_RE = re.compile(r"^[A-Za-z0-9_]+$")
_LIBS_RE = re.compile(r"^libs\s+", re.MULTILINE)
_APPLICATION_RE = re.compile(r"^(application\s+\S+;)", re.MULTILINE)
_TIME_DIR_RE = re.compile(r"^[0-9]+(\.[0-9]+)?$")

PETSC_CUDA_SOLVERS = """solvers
{
    p
    {
        solver          petsc;
        preconditioner  petsc;
        tolerance       1e-6;
        relTol          0;
        petsc
        {
            options
            {
                ksp_type        cg;
                pc_type         gamg;
                mat_type        aijcusparse;
            }
        }
    }

    U
    {
        solver          petsc;
        preconditioner  petsc;
        tolerance       1e-8;
        relTol          0;
        petsc
        {
            options
            {
                ksp_type        bicg;
                pc_type         jacobi;
                mat_type        aijcusparse;
            }
        }
    }
}
"""

PIMPLE_PETSC_CUDA_SOLVERS = """solvers
{
    p
    {
        solver          petsc;
        preconditioner  petsc;
        tolerance       1e-6;
        relTol          0.01;
        petsc
        {
            options
            {
                ksp_type        cg;
                pc_type         gamg;
                mat_type        aijcusparse;
            }
        }
    }

    pFinal
    {
        $p;
        relTol          0;
    }

    U
    {
        solver          petsc;
        preconditioner  petsc;
        tolerance       1e-8;
        relTol          0.1;
        petsc
        {
            options
            {
                ksp_type        bicg;
                pc_type         jacobi;
                mat_type        aijcusparse;
            }
        }
    }

    UFinal
    {
        $U;
        relTol          0;
    }
}
"""

CommandFn = Callable[[Sequence[str], int | None], "CommandResult"]


@dataclass
class CommandResult:
    returncode: int
    stdout: str
    argv: list[str]


@dataclass
class RemoteGpuTarget:
    host: str
    user: str
    ssh_key: Path
    remote_dir: str
    docker_image: str
    use_gpu: bool
    remote_case_dir: str


@dataclass
class RemoteGpuPlan:
    case_name: str
    case_dir: Path
    solver: str
    num_procs: int
    use_gpu: bool
    docker_image: str
    host: str | None
    user: str
    remote_dir: str
    commands_run: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def validate_backend(backend: object) -> str:
    if not isinstance(backend, str) or backend not in BACKENDS:
        raise ValueError("backend must be 'auto', 'gpu', or 'local'.")
    return backend


def validate_solver_token(solver: str) -> str:
    if not isinstance(solver, str) or not _SOLVER_ALLOW_RE.fullmatch(solver):
        raise ValueError(f"solver '{solver}' is not an allowed solver name.")
    if not SOLVER_NAME_RE.fullmatch(solver):
        raise ValueError(f"solver '{solver}' is not an allowed solver name.")
    return solver


def validate_gpu_host(host: str | None) -> str:
    if not host or not _HOST_RE.fullmatch(host):
        raise ValueError(
            "VCFD_GPU_HOST is missing or invalid. Use a hostname or IP with no spaces."
        )
    return host


def validate_gpu_user(user: str) -> str:
    if not user or not _USER_RE.fullmatch(user):
        raise ValueError("VCFD_GPU_USER is invalid.")
    return user


def validate_remote_dir(remote_dir: str) -> str:
    if not remote_dir or not _REMOTE_DIR_RE.fullmatch(remote_dir):
        raise ValueError(
            "VCFD_GPU_REMOTE_DIR must be an absolute POSIX path with no spaces "
            "or shell characters."
        )
    parts = Path(remote_dir).parts
    if ".." in parts or remote_dir.endswith("/"):
        raise ValueError("VCFD_GPU_REMOTE_DIR must not contain '..' or a trailing slash.")
    return remote_dir


def validate_docker_image(image: str) -> str:
    if not image or not _IMAGE_RE.fullmatch(image):
        raise ValueError("GPU Docker image name is invalid.")
    return image


def expand_ssh_key(raw: str | None) -> Path:
    if not raw or not str(raw).strip():
        raise ValueError(MISSING_GPU_CONFIG)
    text = str(raw).strip()
    if not _KEY_PATH_RE.fullmatch(text):
        raise ValueError("VCFD_GPU_SSH_KEY path contains invalid characters.")
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = path.resolve()
    return path


def remote_case_path(remote_dir: str, case_name: str) -> str:
    name = validate_case_name(case_name)
    root = validate_remote_dir(remote_dir)
    remote = f"{root}/{name}"
    if ".." in remote.split("/"):
        raise ValueError("Remote case path escapes VCFD_GPU_REMOTE_DIR.")
    return remote


def docker_image_for(settings: Settings, *, use_gpu: bool) -> str:
    image = settings.gpu_docker_image if use_gpu else settings.gpu_cpu_docker_image
    return validate_docker_image(image)


def require_gpu_connection(settings: Settings) -> tuple[str, Path]:
    if not settings.gpu_host or not settings.gpu_ssh_key:
        raise ValueError(MISSING_GPU_CONFIG)
    host = validate_gpu_host(settings.gpu_host)
    key = expand_ssh_key(settings.gpu_ssh_key)
    if not key.is_file():
        raise ValueError(
            f"VCFD_GPU_SSH_KEY '{key}' was not found. "
            "Point it at the openfoam-gpu private key. This tool does not start EC2."
        )
    return host, key


def ssh_base_argv(key: Path, *, connect_timeout: int = 10) -> list[str]:
    return [
        "ssh",
        "-i",
        str(key),
        "-o",
        "BatchMode=yes",
        "-o",
        f"ConnectTimeout={int(connect_timeout)}",
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "StrictHostKeyChecking=accept-new",
    ]


def ssh_preflight_argv(target: RemoteGpuTarget) -> list[str]:
    return [
        *ssh_base_argv(target.ssh_key),
        f"{target.user}@{target.host}",
        "true",
    ]


def rsync_ssh_transport(key: Path) -> str:
    return " ".join(shlex.quote(part) for part in ssh_base_argv(key))


def rsync_push_argv(case_dir: Path, target: RemoteGpuTarget) -> list[str]:
    return [
        "rsync",
        "-az",
        "-e",
        rsync_ssh_transport(target.ssh_key),
        f"{case_dir.resolve()}/",
        f"{target.user}@{target.host}:{target.remote_case_dir}/",
    ]


def rsync_pull_argv(case_dir: Path, target: RemoteGpuTarget) -> list[str]:
    return [
        "rsync",
        "-az",
        "-e",
        rsync_ssh_transport(target.ssh_key),
        "--exclude",
        "processor*",
        f"{target.user}@{target.host}:{target.remote_case_dir}/",
        f"{case_dir.resolve()}/",
    ]


def mkdir_remote_argv(target: RemoteGpuTarget) -> list[str]:
    remote = shlex.quote(target.remote_case_dir)
    return [
        *ssh_base_argv(target.ssh_key),
        f"{target.user}@{target.host}",
        f"mkdir -p {remote}",
    ]


def solver_shell(solver: str, num_procs: int) -> str:
    name = validate_solver_token(solver)
    ranks = validate_num_procs(num_procs)
    if ranks == 1:
        return name
    return parallel_solve_shell(name, ranks)


def solver_commands_run(solver: str, num_procs: int) -> list[str]:
    name = validate_solver_token(solver)
    ranks = validate_num_procs(num_procs)
    if ranks == 1:
        return [name]
    return parallel_commands_run(name, ranks)


def docker_remote_shell(target: RemoteGpuTarget, solver: str, num_procs: int) -> str:
    image = validate_docker_image(target.docker_image)
    inner = solver_shell(solver, num_procs)
    mount = f"{target.remote_case_dir}:/case"
    argv = ["docker", "run", "--rm"]
    if target.use_gpu:
        argv.extend(["--gpus", "all", "-e", f"PETSC_OPTIONS={PETSC_OPTIONS_DEFAULT}"])
    argv.extend(["-v", mount, image, "bash", "-lc"])
    container_shell = f"{OPENFOAM_SOURCE}cd /case; {inner}"
    argv.append(container_shell)
    return " ".join(shlex.quote(part) for part in argv)


def docker_ssh_argv(target: RemoteGpuTarget, solver: str, num_procs: int) -> list[str]:
    return [
        *ssh_base_argv(target.ssh_key),
        f"{target.user}@{target.host}",
        docker_remote_shell(target, solver, num_procs),
    ]


def default_run(argv: Sequence[str], timeout: int | None) -> CommandResult:
    try:
        proc = subprocess.run(
            list(argv),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        return CommandResult(127, str(exc), list(argv))
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or "") + (exc.stderr or "")
        return CommandResult(124, str(out), list(argv))
    out = (proc.stdout or "") + (proc.stderr or "")
    return CommandResult(proc.returncode, out, list(argv))


def gpu_backend_configured(settings: Settings) -> bool:
    """True when host and key are both set. Does not contact the host or AWS."""
    host = (settings.gpu_host or "").strip()
    key = (settings.gpu_ssh_key or "").strip()
    return bool(host and key)


def ssh_reachability_argv(
    settings: Settings,
    *,
    connect_timeout: int = AUTO_PROBE_CONNECT_TIMEOUT,
) -> list[str]:
    host, key = require_gpu_connection(settings)
    user = validate_gpu_user(settings.gpu_user)
    return [
        *ssh_base_argv(key, connect_timeout=connect_timeout),
        f"{user}@{host}",
        "true",
    ]


def probe_gpu_reachable(
    settings: Settings,
    *,
    run: CommandFn = default_run,
    connect_timeout: int = AUTO_PROBE_CONNECT_TIMEOUT,
) -> bool:
    """Fast SSH check against an already-running openfoam-gpu host. No AWS calls."""
    try:
        argv = ssh_reachability_argv(settings, connect_timeout=connect_timeout)
    except ValueError:
        return False
    result = run(argv, int(connect_timeout) + 2)
    return result.returncode == 0


def resolve_solver_backend(
    settings: Settings,
    requested: str,
    *,
    run: CommandFn = default_run,
) -> tuple[str, str | None]:
    """Map auto/gpu/local to the backend that will run.

    Explicit gpu and local are returned unchanged. auto prefers a configured
    openfoam-gpu host, probes SSH in non-mock mode, and otherwise falls back
    to local CPU. This never launches or starts EC2.
    """
    name = validate_backend(requested)
    if name != "auto":
        return name, None
    if not gpu_backend_configured(settings):
        return "local", FALLBACK_UNCONFIGURED
    if is_mock_mode(settings):
        return "gpu", None
    if probe_gpu_reachable(settings, run=run):
        return "gpu", None
    return "local", FALLBACK_UNREACHABLE


def _jailed_system_file(case_dir: Path, name: str) -> Path:
    case_root = case_dir.resolve()
    system = (case_root / "system").resolve()
    if not system.is_relative_to(case_root):
        raise ValueError("system directory escapes the case directory.")
    path = system / name
    if path.exists() or path.is_symlink():
        resolved = path.resolve()
        if not resolved.is_relative_to(case_root):
            raise ValueError(f"{name} path escapes the case directory.")
        return resolved
    return path


def _replace_solvers_block(text: str, solvers_block: str = PETSC_CUDA_SOLVERS) -> str:
    start = text.find("solvers")
    if start < 0:
        return solvers_block + "\n" + text
    brace = text.find("{", start)
    if brace < 0:
        return solvers_block + "\n" + text
    depth = 0
    for index in range(brace, len(text)):
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[:start] + solvers_block.rstrip() + text[index + 1 :]
    raise ValueError("fvSolution solvers block is truncated.")


def _cuda_solvers_for(solution_text: str) -> str:
    """PETSc CUDA solvers. pimpleFoam also needs pFinal and UFinal."""
    if re.search(r"^PIMPLE\b", solution_text, re.MULTILINE):
        return PIMPLE_PETSC_CUDA_SOLVERS
    return PETSC_CUDA_SOLVERS


def apply_gpu_dictionaries(case_dir: Path) -> list[str]:
    """Install the proven petsc4Foam CUDA dictionaries on the local case.

    When controlDict.gpu and fvSolution.gpu exist, copy them over the CPU
    files, matching the campaign harness. Otherwise write libs (petscFoam);
    and the same PETSc CUDA solvers the GPU projects use.
    """
    warnings: list[str] = []
    gpu_control = _jailed_system_file(case_dir, "controlDict.gpu")
    gpu_solution = _jailed_system_file(case_dir, "fvSolution.gpu")
    control = _jailed_system_file(case_dir, "controlDict")
    solution = _jailed_system_file(case_dir, "fvSolution")
    if gpu_control.is_file() and gpu_solution.is_file():
        control.write_text(gpu_control.read_text(encoding="utf-8"), encoding="utf-8")
        solution.write_text(gpu_solution.read_text(encoding="utf-8"), encoding="utf-8")
        return warnings
    if not control.is_file() or not solution.is_file():
        raise ValueError("GPU run needs system/controlDict and system/fvSolution.")
    control_text = control.read_text(encoding="utf-8")
    if "petscFoam" not in control_text:
        if _LIBS_RE.search(control_text):
            control_text = _LIBS_RE.sub(
                "libs            (petscFoam);\nlibs            ",
                control_text,
                count=1,
            )
        elif _APPLICATION_RE.search(control_text):
            control_text = _APPLICATION_RE.sub(
                r"\1\n\nlibs            (petscFoam);",
                control_text,
                count=1,
            )
        else:
            control_text = "libs            (petscFoam);\n" + control_text
        control.write_text(control_text, encoding="utf-8")
    solution_text = solution.read_text(encoding="utf-8")
    if "petsc" not in solution_text.lower() or "aijcusparse" not in solution_text:
        solution.write_text(
            _replace_solvers_block(solution_text, _cuda_solvers_for(solution_text)),
            encoding="utf-8",
        )
        warnings.append(
            "Installed petsc4Foam CUDA fvSolution because controlDict.gpu and "
            "fvSolution.gpu were not both present."
        )
    return warnings


def build_plan(
    settings: Settings,
    case_name: str,
    solver: str,
    *,
    num_procs: int,
    use_gpu: bool,
) -> RemoteGpuPlan:
    case_dir = resolve_working_case(settings, case_name, must_exist=True)
    name = validate_solver_token(solver)
    ranks = validate_num_procs(num_procs)
    image = docker_image_for(settings, use_gpu=use_gpu)
    remote_dir = validate_remote_dir(settings.gpu_remote_dir)
    user = validate_gpu_user(settings.gpu_user)
    host = settings.gpu_host
    if host:
        host = validate_gpu_host(host)
    commands = [
        "ssh-preflight",
        "rsync-push",
        *solver_commands_run(name, ranks),
        "rsync-pull",
    ]
    return RemoteGpuPlan(
        case_name=case_name,
        case_dir=case_dir,
        solver=name,
        num_procs=ranks,
        use_gpu=use_gpu,
        docker_image=image,
        host=host,
        user=user,
        remote_dir=remote_dir,
        commands_run=commands,
    )


def preview_data(
    plan: RemoteGpuPlan,
    *,
    backend_requested: str = "gpu",
) -> dict[str, Any]:
    return {
        "backend": "gpu",
        "backend_requested": backend_requested,
        "backend_used": "gpu",
        "confirm_required": True,
        "executed": False,
        "host": plan.host,
        "user": plan.user,
        "remote_dir": plan.remote_dir,
        "docker_image": plan.docker_image,
        "solver": plan.solver,
        "num_procs": plan.num_procs,
        "use_gpu": plan.use_gpu,
        "commands_run": plan.commands_run,
    }


def preview_summary(plan: RemoteGpuPlan) -> str:
    host = plan.host or "(VCFD_GPU_HOST unset)"
    gpu = "GPU" if plan.use_gpu else "CPU"
    ranks = (
        f"{plan.num_procs} MPI ranks"
        if plan.num_procs > 1
        else "serial"
    )
    return (
        f"Remote {gpu} preview for case '{plan.case_name}': host {host}, "
        f"image {plan.docker_image}, solver {plan.solver}, {ranks}, "
        f"use_gpu={str(plan.use_gpu).lower()}. Nothing was executed. "
        "Call start_solver again with backend='gpu' and confirm=true to run "
        "on the already-running openfoam-gpu host. This does not start EC2."
    )


def target_from_settings(
    settings: Settings,
    case_name: str,
    *,
    use_gpu: bool,
) -> RemoteGpuTarget:
    host, key = require_gpu_connection(settings)
    user = validate_gpu_user(settings.gpu_user)
    remote_dir = validate_remote_dir(settings.gpu_remote_dir)
    image = docker_image_for(settings, use_gpu=use_gpu)
    return RemoteGpuTarget(
        host=host,
        user=user,
        ssh_key=key,
        remote_dir=remote_dir,
        docker_image=image,
        use_gpu=use_gpu,
        remote_case_dir=remote_case_path(remote_dir, case_name),
    )


def _raise_if_failed(result: CommandResult, action: str) -> None:
    if result.returncode == 0:
        return
    detail = (result.stdout or "").strip()
    suffix = f" {detail}" if detail else ""
    raise RuntimeError(f"{action} failed with code {result.returncode}.{suffix}")


def preflight_ssh(
    target: RemoteGpuTarget,
    *,
    run: CommandFn = default_run,
) -> CommandResult:
    result = run(ssh_preflight_argv(target), 15)
    if result.returncode != 0:
        raise RuntimeError(HOST_UNREACHABLE)
    return result


def _latest_local_time(case_dir: Path) -> str | None:
    times: list[tuple[float, str]] = []
    for child in case_dir.iterdir():
        if child.is_dir() and _TIME_DIR_RE.fullmatch(child.name) and child.name != "0":
            times.append((float(child.name), child.name))
    if not times:
        return None
    times.sort()
    return times[-1][1]


PULL_MARKER = ".vcfd_results_pulled"
REMOTE_PROGRESS_TIMEOUT_SEC = 4


def remote_progress_argv(target: RemoteGpuTarget, solver: str) -> list[str]:
    """Short SSH command that lists remote time directories and a log tail."""
    name = validate_solver_token(solver)
    remote = shlex.quote(target.remote_case_dir)
    log_name = shlex.quote(f"log.{name}")
    script = (
        f"cd {remote} && ls -1 && "
        f"(tail -n 20 {log_name} 2>/dev/null || true)"
    )
    return [
        *ssh_base_argv(target.ssh_key, connect_timeout=3),
        f"{target.user}@{target.host}",
        script,
    ]


def parse_remote_progress(output: str) -> dict[str, Any]:
    """Extract the newest time directory and last Time=/iteration line."""
    times: list[tuple[float, str]] = []
    last_time_line = None
    last_iteration = None
    for raw in output.splitlines():
        line = raw.strip()
        if _TIME_DIR_RE.fullmatch(line) and line != "0":
            times.append((float(line), line))
        if line.startswith("Time = "):
            last_time_line = line
        if line.startswith("Iteration:") or line.lower().startswith("iteration"):
            last_iteration = line
    times.sort()
    latest = times[-1][1] if times else None
    return {
        "latest_time": latest,
        "iteration": latest,
        "iteration_source": "newest time directory" if latest else None,
        "time_line": last_time_line,
        "iteration_line": last_iteration,
    }


def probe_remote_progress(
    settings: Settings,
    case_name: str,
    solver: str,
    *,
    use_gpu: bool = True,
    run: CommandFn = default_run,
) -> dict[str, Any] | None:
    """Best-effort remote progress. Returns None when the probe cannot finish quickly."""
    if is_mock_mode(settings):
        return None
    try:
        target = target_from_settings(settings, case_name, use_gpu=use_gpu)
    except (ValueError, FileNotFoundError):
        return None
    result = run(remote_progress_argv(target, solver), REMOTE_PROGRESS_TIMEOUT_SEC)
    if result.returncode != 0:
        return None
    parsed = parse_remote_progress(result.stdout)
    parsed["remote_host"] = target.host
    return parsed


def case_pull_marker(case_dir: Path) -> Path:
    return case_dir / PULL_MARKER


def summarize_pulled_case(case_dir: Path) -> dict[str, Any]:
    files: list[str] = []
    total = 0
    root = case_dir.resolve()
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if rel == PULL_MARKER or rel.startswith("processor"):
            continue
        files.append(rel)
        try:
            total += path.stat().st_size
        except OSError:
            continue
    files.sort()
    return {
        "files_pulled": files[:40],
        "file_count": len(files),
        "bytes_pulled": total,
        "latest_time": _latest_local_time(case_dir),
    }


def write_pull_marker(case_dir: Path, job_id: str) -> None:
    case_pull_marker(case_dir).write_text(f"{job_id}\n", encoding="utf-8")


def pull_marker_matches(case_dir: Path, job_id: str) -> bool:
    marker = case_pull_marker(case_dir)
    if not marker.is_file():
        return False
    try:
        recorded = marker.read_text(encoding="utf-8").strip()
    except OSError:
        return False
    return recorded == job_id


def clear_pull_marker(case_dir: Path) -> None:
    marker = case_pull_marker(case_dir)
    try:
        marker.unlink(missing_ok=True)
    except OSError:
        return


def pull_remote_gpu_results(
    settings: Settings,
    case_name: str,
    *,
    use_gpu: bool = True,
    run: CommandFn = default_run,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Pull a finished remote case back to the local workspace. No AWS calls."""
    plan = build_plan(
        settings,
        case_name,
        "simpleFoam",
        num_procs=1,
        use_gpu=use_gpu,
    )
    target = target_from_settings(settings, case_name, use_gpu=use_gpu)
    if progress:
        progress("connecting")
    preflight_ssh(target, run=run)
    if progress:
        progress("pulling results")
    if shutil.which("rsync"):
        pulled = run(rsync_pull_argv(plan.case_dir, target), 600)
        _raise_if_failed(pulled, "Result pull-back")
    else:
        _tar_pull(plan.case_dir, target, run)
    summary = summarize_pulled_case(plan.case_dir)
    if progress:
        progress("done")
    return summary


def execute_remote_gpu_run(
    settings: Settings,
    case_name: str,
    solver: str,
    *,
    num_procs: int = 1,
    use_gpu: bool = True,
    timeout_sec: int | None = None,
    run: CommandFn = default_run,
    pull: bool = True,
) -> dict[str, Any]:
    """Sync, solve on the remote host, and optionally pull results back. No AWS calls."""
    plan = build_plan(
        settings,
        case_name,
        solver,
        num_procs=num_procs,
        use_gpu=use_gpu,
    )
    target = target_from_settings(settings, case_name, use_gpu=use_gpu)
    recorded: list[list[str]] = []

    def _run(argv: Sequence[str], timeout: int | None) -> CommandResult:
        recorded.append(list(argv))
        print("==>", " ".join(shlex.quote(part) for part in argv), flush=True)
        result = run(argv, timeout)
        if result.stdout:
            print(result.stdout, end="" if result.stdout.endswith("\n") else "\n", flush=True)
        return result

    preflight_ssh(target, run=_run)
    mkdir = _run(mkdir_remote_argv(target), 30)
    _raise_if_failed(mkdir, "Remote mkdir")
    if shutil.which("rsync"):
        pushed = _run(rsync_push_argv(plan.case_dir, target), 600)
        _raise_if_failed(pushed, "Case sync to remote host")
    else:
        _tar_push(plan.case_dir, target, _run)
    docker = _run(docker_ssh_argv(target, plan.solver, plan.num_procs), timeout_sec)
    _raise_if_failed(docker, "Remote Docker solver")
    if pull:
        if shutil.which("rsync"):
            pulled = _run(rsync_pull_argv(plan.case_dir, target), 600)
            _raise_if_failed(pulled, "Result pull-back")
        else:
            _tar_pull(plan.case_dir, target, _run)
    latest = _latest_local_time(plan.case_dir)
    log_name = f"log.{plan.solver}"
    log_path = plan.case_dir / log_name
    if docker.stdout and not log_path.is_file():
        log_path.write_text(docker.stdout, encoding="utf-8")
    return {
        "backend": "gpu",
        "remote_host": target.host,
        "docker_image": target.docker_image,
        "commands_run": plan.commands_run,
        "argv": recorded,
        "latest_time": latest,
        "use_gpu": use_gpu,
        "num_procs": plan.num_procs,
        "solver": plan.solver,
        "pulled": pull,
    }


def _tar_push(case_dir: Path, target: RemoteGpuTarget, run: CommandFn) -> None:
    remote = shlex.quote(target.remote_case_dir)
    ssh = " ".join(shlex.quote(part) for part in ssh_base_argv(target.ssh_key))
    dest = f"{target.user}@{target.host}"
    local = shlex.quote(str(case_dir.resolve()))
    script = (
        f"tar -C {local} -czf - . | {ssh} {shlex.quote(dest)} "
        f"{shlex.quote(f'mkdir -p {remote} && tar -C {remote} -xzf -')}"
    )
    result = run(["bash", "-lc", script], 600)
    _raise_if_failed(result, "Case sync to remote host")


def _tar_pull(case_dir: Path, target: RemoteGpuTarget, run: CommandFn) -> None:
    remote = shlex.quote(target.remote_case_dir)
    ssh = " ".join(shlex.quote(part) for part in ssh_base_argv(target.ssh_key))
    dest = f"{target.user}@{target.host}"
    local = shlex.quote(str(case_dir.resolve()))
    script = (
        f"{ssh} {shlex.quote(dest)} {shlex.quote(f'tar -C {remote} -czf - .')} "
        f"| tar -C {local} -xzf -"
    )
    result = run(["bash", "-lc", script], 600)
    _raise_if_failed(result, "Result pull-back")


def write_mock_gpu_solution(case_dir: Path, solver: str) -> None:
    del solver
    tdir = case_dir / "1000"
    tdir.mkdir(parents=True, exist_ok=True)
    (tdir / "U").write_text(_mock_u_field(), encoding="utf-8")
    (tdir / "p").write_text(_mock_p_field(), encoding="utf-8")


def mock_gpu_script(
    case_dir: Path,
    solver: str,
    *,
    num_procs: int,
    use_gpu: bool,
    host: str,
    docker_image: str,
    commands_run: list[str],
) -> str:
    return (
        "from pathlib import Path\n"
        "from vcfd.mcp_server.remote_gpu import write_mock_gpu_solution\n"
        f"print('backend=gpu')\n"
        f"print('remote_host=' + {host!r})\n"
        f"print('docker_image=' + {docker_image!r})\n"
        f"print('use_gpu=' + {str(use_gpu)!r})\n"
        f"print('num_procs=' + {str(num_procs)!r})\n"
        f"print('commands_run=' + {repr(commands_run)!r})\n"
        f"write_mock_gpu_solution(Path({str(case_dir)!r}), {solver!r})\n"
        "print('/* mock remote GPU solver */')\n"
        "print('Time = 1000')\n"
        "print('End')\n"
    )


def real_gpu_command(
    settings: Settings,
    *,
    case_name: str,
    solver: str,
    num_procs: int,
    use_gpu: bool,
    timeout_sec: int,
) -> list[str]:
    """Argv for the background job. Values come from the live server settings."""
    host, key = require_gpu_connection(settings)
    image = docker_image_for(settings, use_gpu=use_gpu)
    cmd = [
        sys.executable,
        "-m",
        "vcfd.mcp_server.remote_gpu",
        "--case-name",
        case_name,
        "--solver",
        solver,
        "--num-procs",
        str(num_procs),
        "--timeout-sec",
        str(timeout_sec),
        "--cases-root",
        str(settings.cases_root),
        "--host",
        host,
        "--user",
        validate_gpu_user(settings.gpu_user),
        "--ssh-key",
        str(key),
        "--remote-dir",
        validate_remote_dir(settings.gpu_remote_dir),
        "--docker-image",
        image,
        "--cpu-docker-image",
        validate_docker_image(settings.gpu_cpu_docker_image),
    ]
    if use_gpu:
        cmd.append("--use-gpu")
    else:
        cmd.append("--no-use-gpu")
    # The voice host pulls results from get_job_status so that poll stays fast.
    cmd.append("--skip-pull")
    return cmd


def prepare_local_case_for_gpu(
    case_dir: Path,
    *,
    num_procs: int,
    use_gpu: bool,
) -> list[str]:
    warnings: list[str] = []
    if use_gpu:
        warnings.extend(apply_gpu_dictionaries(case_dir))
    if num_procs > 1:
        write_decompose_par_dict(case_dir, num_procs)
    return warnings


def job_meta_for_plan(
    plan: RemoteGpuPlan,
    timeout_sec: int,
    *,
    backend_requested: str = "gpu",
) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "action": "solve",
        "solver": plan.solver,
        "timeout_sec": timeout_sec,
        "backend": "gpu",
        "backend_requested": backend_requested,
        "backend_used": "gpu",
        "remote_host": plan.host,
        "docker_image": plan.docker_image,
        "commands_run": plan.commands_run,
        "use_gpu": plan.use_gpu,
        "num_procs": plan.num_procs,
        "results_pull": "pending",
    }
    if plan.num_procs > 1:
        meta["parallel"] = True
    return meta


def is_mock_mode(settings: Settings) -> bool:
    return settings.openfoam_mode == OpenFOAMMode.MOCK


def _install_stop_handler() -> None:
    def _stop(signum: int, _frame: object) -> None:
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)


def main(argv: list[str] | None = None) -> int:
    """CLI used as the background job command for a real remote GPU solve."""
    import argparse

    from vcfd.config import get_settings

    parser = argparse.ArgumentParser(prog="vcfd-remote-gpu")
    parser.add_argument("--case-name", required=True)
    parser.add_argument("--solver", required=True)
    parser.add_argument("--num-procs", type=int, default=1)
    parser.add_argument("--use-gpu", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--timeout-sec", type=int, default=3600)
    parser.add_argument("--cases-root", default=None)
    parser.add_argument("--host", default=None)
    parser.add_argument("--user", default=None)
    parser.add_argument("--ssh-key", default=None)
    parser.add_argument("--remote-dir", default=None)
    parser.add_argument("--docker-image", default=None)
    parser.add_argument("--cpu-docker-image", default=None)
    parser.add_argument("--skip-pull", action="store_true")
    args = parser.parse_args(argv)
    _install_stop_handler()
    settings = get_settings()
    updates: dict[str, Any] = {}
    if args.cases_root:
        updates["cases_root"] = Path(args.cases_root)
    if args.host:
        updates["gpu_host"] = args.host
    if args.user:
        updates["gpu_user"] = args.user
    if args.ssh_key:
        updates["gpu_ssh_key"] = args.ssh_key
    if args.remote_dir:
        updates["gpu_remote_dir"] = args.remote_dir
    if args.docker_image:
        updates["gpu_docker_image"] = args.docker_image
    if args.cpu_docker_image:
        updates["gpu_cpu_docker_image"] = args.cpu_docker_image
    if updates:
        settings = settings.model_copy(update=updates)
        settings.ensure_dirs()
    try:
        execute_remote_gpu_run(
            settings,
            args.case_name,
            args.solver,
            num_procs=args.num_procs,
            use_gpu=args.use_gpu,
            timeout_sec=args.timeout_sec,
            pull=not args.skip_pull,
        )
    except (RuntimeError, ValueError, FileNotFoundError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
