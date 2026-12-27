"""Remote GPU/MPI start_solver backend. No AWS, SSH, or Docker in CI."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.mcp_server.remote_gpu import (
    HOST_UNREACHABLE,
    CommandResult,
    build_plan,
    docker_ssh_argv,
    execute_remote_gpu_run,
    rsync_pull_argv,
    rsync_push_argv,
    ssh_preflight_argv,
    target_from_settings,
)

REPO = Path(__file__).resolve().parents[1]
CUDA_IMAGE = "vcfd-openfoam-cuda:v2506"
CPU_IMAGE = "opencfd/openfoam-default:2506"


def _setup(
    tmp_path: Path,
    *,
    mode: OpenFOAMMode = OpenFOAMMode.MOCK,
    gpu_host: str | None = None,
    gpu_ssh_key: str | None = None,
) -> Settings:
    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=REPO / "cases" / "templates",
        jobs_root=tmp_path / "jobs",
        openfoam_mode=mode,
        openfoam_docker_image=CPU_IMAGE,
        gpu_host=gpu_host,
        gpu_user="ubuntu",
        gpu_ssh_key=gpu_ssh_key,
        gpu_remote_dir="/home/ubuntu/vCFD/cases/workspace/remote_mcp",
        gpu_docker_image=CUDA_IMAGE,
        gpu_cpu_docker_image=CPU_IMAGE,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
        auto_open_paraview=False,
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings


def _case(tmp_path: Path, name: str = "gpu_pipe", **kwargs: object) -> Path:
    _setup(tmp_path, **kwargs)  # type: ignore[arg-type]
    created = srv.create_case(name=name, template="hagen_poiseuille", classification="public_demo")
    assert created["success"] is True
    return tmp_path / "workspace" / name


def _wait_job(job_id: str) -> dict:
    status: dict = {}
    for _ in range(50):
        status = srv.get_job_status(job_id=job_id)
        if status["data"].get("state") in {"finished", "failed", "stopped"}:
            return status
        time.sleep(0.05)
    return status


def _key(tmp_path: Path) -> Path:
    path = tmp_path / "openfoam-gpu.pem"
    path.write_text("not-a-real-key\n", encoding="utf-8")
    path.chmod(0o600)
    return path


class FakeRunner:
    def __init__(self, *, preflight_code: int = 0) -> None:
        self.calls: list[list[str]] = []
        self.preflight_code = preflight_code

    def __call__(self, argv: list[str] | tuple[str, ...], timeout: int | None) -> CommandResult:
        del timeout
        recorded = list(argv)
        self.calls.append(recorded)
        if recorded[:1] == ["ssh"] and recorded[-1] == "true":
            return CommandResult(self.preflight_code, "", recorded)
        if recorded[:1] == ["ssh"] and "ls -1" in recorded[-1]:
            return CommandResult(0, "0\n1000\n", recorded)
        return CommandResult(0, "ok\n", recorded)


def test_backend_local_keeps_serial_start_solver(tmp_path: Path) -> None:
    case = _case(tmp_path, "local_pipe")
    serial_cmd = srv._r().build_command(case, ["simpleFoam"])
    started = srv.start_solver(case_name="local_pipe")
    assert started["success"] is True
    assert started["data"]["command"] == serial_cmd
    assert started["data"]["meta"]["action"] == "solve"
    assert started["data"]["meta"]["solver"] == "simpleFoam"
    assert started["data"]["meta"]["timeout_sec"] == 60
    assert started["data"]["backend_requested"] == "auto"
    assert started["data"]["backend_used"] == "local"
    assert started["data"]["fallback_reason"] == "openfoam-gpu not configured"
    assert "Started simpleFoam for case 'local_pipe'" in started["summary"]
    explicit = srv.start_solver(case_name="local_pipe", backend="local")
    assert explicit["success"] is True
    assert explicit["data"]["command"] == serial_cmd
    assert explicit["data"]["backend_requested"] == "local"
    assert explicit["data"]["backend_used"] == "local"
    assert "fallback_reason" not in explicit["data"]


def test_gpu_confirm_false_returns_preview_and_does_not_execute(tmp_path: Path) -> None:
    case = _case(tmp_path, "preview_pipe", gpu_host="gpu.example.test")
    preview = srv.start_solver(case_name="preview_pipe", backend="gpu", confirm=False)
    assert preview["success"] is True
    assert preview.get("job_id") in {None, ""}
    assert preview["data"]["executed"] is False
    assert preview["data"]["confirm_required"] is True
    assert preview["data"]["host"] == "gpu.example.test"
    assert preview["data"]["docker_image"] == CUDA_IMAGE
    assert preview["data"]["solver"] == "simpleFoam"
    assert preview["data"]["num_procs"] == 1
    assert preview["data"]["use_gpu"] is True
    assert "confirm=true" in preview["summary"]
    assert "Nothing was executed" in preview["summary"]
    assert not (case / "system" / "decomposeParDict").exists()
    assert "petscFoam" not in (case / "system" / "controlDict").read_text(encoding="utf-8")
    jobs = srv.get_job_status(case_name="preview_pipe")
    assert jobs["data"]["jobs"] == []


def test_missing_gpu_host_or_key_errors_in_non_mock_mode(tmp_path: Path) -> None:
    _case(tmp_path, "need_host", mode=OpenFOAMMode.DOCKER)
    missing_host = srv.start_solver(case_name="need_host", backend="gpu", confirm=True)
    assert missing_host["success"] is False
    assert "VCFD_GPU_HOST" in missing_host["summary"]
    assert "VCFD_GPU_SSH_KEY" in missing_host["summary"]

    key = _key(tmp_path)
    _setup(
        tmp_path,
        mode=OpenFOAMMode.DOCKER,
        gpu_host="gpu.example.test",
        gpu_ssh_key=None,
    )
    missing_key = srv.start_solver(case_name="need_host", backend="gpu", confirm=True)
    assert missing_key["success"] is False
    assert "VCFD_GPU_SSH_KEY" in missing_key["summary"]

    _setup(
        tmp_path,
        mode=OpenFOAMMode.DOCKER,
        gpu_host=None,
        gpu_ssh_key=str(key),
    )
    missing_host_only = srv.start_solver(case_name="need_host", backend="gpu", confirm=True)
    assert missing_host_only["success"] is False
    assert "VCFD_GPU_HOST" in missing_host_only["summary"]


def test_invalid_solver_and_path_traversal_are_rejected(tmp_path: Path) -> None:
    _case(tmp_path, "safe_pipe")
    bad_solver = srv.start_solver(
        case_name="safe_pipe",
        solver="rm -rf",
        backend="gpu",
        confirm=True,
    )
    assert bad_solver["success"] is False
    assert "not an allowed solver name" in bad_solver["summary"]

    traversal = srv.start_solver(
        case_name="../etc",
        backend="gpu",
        confirm=True,
    )
    assert traversal["success"] is False
    assert "Invalid case name" in traversal["summary"] or "escapes" in traversal["summary"]

    escaped = srv.start_solver(
        case_name="safe_pipe/../../etc",
        backend="gpu",
        confirm=False,
    )
    assert escaped["success"] is False


def test_mocked_remote_command_sequence_serial_and_parallel(tmp_path: Path) -> None:
    key = _key(tmp_path)
    settings = _setup(
        tmp_path,
        mode=OpenFOAMMode.DOCKER,
        gpu_host="gpu.example.test",
        gpu_ssh_key=str(key),
    )
    created = srv.create_case(
        name="remote_seq",
        template="hagen_poiseuille",
        classification="public_demo",
    )
    assert created["success"] is True
    case = settings.cases_root / "remote_seq"
    (case / "system" / "controlDict.gpu").write_text(
        (REPO / "cases/projects/laminar-pipe-flow-case2-3d-gpu/system/controlDict.gpu").read_text(
            encoding="utf-8"
        ),
        encoding="utf-8",
    )
    (case / "system" / "fvSolution.gpu").write_text(
        (REPO / "cases/projects/laminar-pipe-flow-case2-3d-gpu/system/fvSolution.gpu").read_text(
            encoding="utf-8"
        ),
        encoding="utf-8",
    )

    serial = FakeRunner()
    result = execute_remote_gpu_run(
        settings,
        "remote_seq",
        "simpleFoam",
        num_procs=1,
        use_gpu=True,
        timeout_sec=60,
        run=serial,
    )
    joined = [" ".join(call) for call in serial.calls]
    assert any(call[:1] == ["ssh"] and call[-1] == "true" for call in serial.calls)
    preflight = next(call for call in serial.calls if call[-1] == "true")
    assert preflight[0] == "ssh"
    assert "-i" in preflight
    assert "BatchMode=yes" in preflight
    assert "ConnectTimeout=10" in preflight
    assert any(
        (call[:1] == ["rsync"] and call[-1].endswith("remote_seq/"))
        or (call[:1] == ["bash"] and "tar -C" in call[-1] and "remote_seq" in call[-1])
        for call in serial.calls
    )
    docker_serial = next(text for text in joined if "docker" in text and "run" in text)
    assert "--gpus" in docker_serial
    assert "all" in docker_serial
    assert CUDA_IMAGE in docker_serial
    assert "simpleFoam" in docker_serial
    assert "mpirun" not in docker_serial
    rsync_pulls = [
        call
        for call in serial.calls
        if call[:1] == ["rsync"] and str(case.resolve()) in call[-1]
    ]
    tar_pulls = [
        call
        for call in serial.calls
        if call[:1] == ["bash"] and "tar -C" in call[-1] and str(case.resolve()) in call[-1]
        and "xzf" in call[-1]
    ]
    assert rsync_pulls or tar_pulls
    if rsync_pulls:
        assert rsync_pulls[0][-2].endswith("remote_seq/")
    assert result["docker_image"] == CUDA_IMAGE
    assert result["remote_host"] == "gpu.example.test"

    target = target_from_settings(settings, "remote_seq", use_gpu=True)
    assert ssh_preflight_argv(target)[-1] == "true"
    assert rsync_push_argv(case, target)[0] == "rsync"
    docker_argv = docker_ssh_argv(target, "simpleFoam", 1)
    assert "--gpus" in docker_argv[-1]
    assert CUDA_IMAGE in docker_argv[-1]

    parallel = FakeRunner()
    execute_remote_gpu_run(
        settings,
        "remote_seq",
        "simpleFoam",
        num_procs=4,
        use_gpu=True,
        timeout_sec=60,
        run=parallel,
    )
    docker_parallel = next(
        " ".join(call) for call in parallel.calls if "docker" in " ".join(call)
    )
    assert "--gpus" in docker_parallel
    assert CUDA_IMAGE in docker_parallel
    assert "decomposePar -force" in docker_parallel
    assert "mpirun --allow-run-as-root --use-hwthread-cpus -np 4 simpleFoam -parallel" in (
        docker_parallel
    )
    assert "reconstructPar -latestTime" in docker_parallel
    assert docker_parallel.index("decomposePar -force") < docker_parallel.index("mpirun")
    assert docker_parallel.index("mpirun") < docker_parallel.index("reconstructPar -latestTime")
    assert rsync_pull_argv(case, target)[0] == "rsync"


def test_ssh_preflight_failure_returns_clear_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = _key(tmp_path)
    _setup(
        tmp_path,
        mode=OpenFOAMMode.DOCKER,
        gpu_host="gpu.example.test",
        gpu_ssh_key=str(key),
    )
    created = srv.create_case(
        name="ssh_fail",
        template="hagen_poiseuille",
        classification="public_demo",
    )
    assert created["success"] is True

    def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError(HOST_UNREACHABLE)

    monkeypatch.setattr(srv, "preflight_ssh", boom)
    failed = srv.start_solver(case_name="ssh_fail", backend="gpu", confirm=True)
    assert failed["success"] is False
    assert "openfoam-gpu is running" in failed["summary"]
    assert "update-aws-sg-my-ip.sh" in failed["summary"]
    assert "does not start or stop EC2" in failed["summary"]

    settings = srv._s()
    runner = FakeRunner(preflight_code=255)
    with pytest.raises(RuntimeError, match="openfoam-gpu is running"):
        execute_remote_gpu_run(
            settings,
            "ssh_fail",
            "simpleFoam",
            run=runner,
        )
    assert runner.calls
    assert runner.calls[0][-1] == "true"
    assert all(call[:1] != ["rsync"] for call in runner.calls)
    assert all("tar -C" not in " ".join(call) for call in runner.calls)


def test_mock_gpu_start_solver_and_job_status(tmp_path: Path) -> None:
    case = _case(tmp_path, "mock_gpu", gpu_host="gpu.example.test")
    refused = srv.start_solver(
        case_name="mock_gpu",
        backend="gpu",
        confirm=False,
        num_procs=4,
    )
    assert refused["data"]["executed"] is False
    started = srv.start_solver(
        case_name="mock_gpu",
        backend="gpu",
        confirm=True,
        num_procs=4,
    )
    assert started["success"] is True
    assert started["job_id"]
    assert started["data"]["backend"] == "gpu"
    assert started["data"]["remote_host"] == "gpu.example.test"
    assert started["data"]["docker_image"] == CUDA_IMAGE
    assert started["data"]["num_procs"] == 4
    assert started["data"]["use_gpu"] is True
    assert started["data"]["meta"]["backend"] == "gpu"
    assert started["data"]["meta"]["remote_host"] == "gpu.example.test"
    assert started["data"]["meta"]["docker_image"] == CUDA_IMAGE
    assert started["data"]["meta"]["commands_run"]
    assert (case / "system" / "decomposeParDict").is_file()
    control = (case / "system" / "controlDict").read_text(encoding="utf-8")
    solution = (case / "system" / "fvSolution").read_text(encoding="utf-8")
    assert "petscFoam" in control
    assert "aijcusparse" in solution
    status = _wait_job(started["job_id"])
    assert status["success"] is True
    assert status["data"]["state"] == "finished"
    assert status["data"]["meta"]["backend"] == "gpu"
    assert status["data"]["meta"]["commands_run"]
    assert (case / "1000" / "U").is_file()
    assert (case / "1000" / "p").is_file()
    logs = srv.get_logs(job_id=started["job_id"], lines=40)
    assert logs["success"] is True
    assert "backend=gpu" in logs["data"]["log_tail"]
    summary = srv.summarize_results(case_name="mock_gpu")
    assert summary["success"] is True
    assert summary["data"]["latest_time"] == "1000"


def test_gpu_plan_rejects_shell_chars_in_remote_dir(tmp_path: Path) -> None:
    settings = _setup(tmp_path, gpu_host="gpu.example.test")
    created = srv.create_case(
        name="jail_pipe",
        template="hagen_poiseuille",
        classification="public_demo",
    )
    assert created["success"] is True
    settings.gpu_remote_dir = "/tmp/remote; rm -rf /"
    with pytest.raises(ValueError, match="VCFD_GPU_REMOTE_DIR"):
        build_plan(
            settings,
            "jail_pipe",
            "simpleFoam",
            num_procs=1,
            use_gpu=True,
        )
