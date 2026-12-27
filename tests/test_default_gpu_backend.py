"""Default start_solver backend=auto. No AWS, SSH, or Docker in CI."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.mcp_server.remote_gpu import (
    AUTO_PROBE_CONNECT_TIMEOUT,
    FALLBACK_UNCONFIGURED,
    FALLBACK_UNREACHABLE,
    probe_gpu_reachable,
    resolve_solver_backend,
    ssh_reachability_argv,
    validate_backend,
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
    gpu_auto_confirm: bool = True,
    default_solver_backend: str = "auto",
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
        gpu_auto_confirm=gpu_auto_confirm,
        default_solver_backend=default_solver_backend,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
        auto_open_paraview=False,
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings


def _case(tmp_path: Path, name: str, **kwargs: object) -> Path:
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


def _docker_which(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "vcfd.mcp_server.foam_runner.shutil.which",
        lambda _name: "/usr/bin/docker",
    )


def _fake_job_start(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    captured: dict[str, object] = {}

    def fake_start(case_name, command, **kwargs):
        captured["command"] = command
        captured["meta"] = kwargs.get("meta")
        from vcfd.mcp_server.jobs import JobRecord, JobState

        return JobRecord(
            job_id="abc123",
            case_name=case_name,
            command=command,
            state=JobState.RUNNING,
            meta=kwargs.get("meta") or {},
        )

    monkeypatch.setattr(srv._j(), "start", fake_start)
    return captured


def test_validate_backend_accepts_auto_gpu_and_local() -> None:
    assert validate_backend("auto") == "auto"
    assert validate_backend("gpu") == "gpu"
    assert validate_backend("local") == "local"
    with pytest.raises(ValueError, match="auto"):
        validate_backend("cuda")


def test_invalid_default_solver_backend_is_rejected() -> None:
    with pytest.raises(ValidationError, match="VCFD_DEFAULT_SOLVER_BACKEND"):
        Settings(default_solver_backend="cuda")


def test_auto_unconfigured_falls_back_to_local_mock_cpu(tmp_path: Path) -> None:
    case = _case(tmp_path, "auto_local")
    started = srv.start_solver(case_name="auto_local")
    assert started["success"] is True
    assert started["job_id"]
    assert started["data"]["backend_requested"] == "auto"
    assert started["data"]["backend_used"] == "local"
    assert started["data"]["fallback_reason"] == FALLBACK_UNCONFIGURED
    assert started["data"]["meta"]["backend_requested"] == "auto"
    assert started["data"]["meta"]["backend_used"] == "local"
    assert started["data"]["meta"]["fallback_reason"] == FALLBACK_UNCONFIGURED
    assert "backend" not in started["data"] or started["data"].get("backend") != "gpu"
    assert "petscFoam" not in (case / "system" / "controlDict").read_text(encoding="utf-8")
    status = _wait_job(started["job_id"])
    assert status["data"]["state"] == "finished"
    assert status["data"]["meta"]["backend_used"] == "local"
    assert status["data"]["meta"]["fallback_reason"] == FALLBACK_UNCONFIGURED


def test_auto_configured_mock_runs_gpu_without_confirm(tmp_path: Path) -> None:
    key = _key(tmp_path)
    case = _case(
        tmp_path,
        "auto_mock_gpu",
        gpu_host="gpu.example.test",
        gpu_ssh_key=str(key),
    )
    started = srv.start_solver(case_name="auto_mock_gpu")
    assert started["success"] is True
    assert started["job_id"]
    assert started["data"]["backend"] == "gpu"
    assert started["data"]["backend_requested"] == "auto"
    assert started["data"]["backend_used"] == "gpu"
    assert started["data"]["use_gpu"] is True
    assert started["data"]["remote_host"] == "gpu.example.test"
    assert started["data"]["docker_image"] == CUDA_IMAGE
    assert "fallback_reason" not in started["data"]
    assert "petscFoam" in (case / "system" / "controlDict").read_text(encoding="utf-8")
    status = _wait_job(started["job_id"])
    assert status["data"]["state"] == "finished"
    assert status["data"]["meta"]["backend_requested"] == "auto"
    assert status["data"]["meta"]["backend_used"] == "gpu"


def test_auto_confirm_false_returns_preview_when_auto_confirm_disabled(
    tmp_path: Path,
) -> None:
    key = _key(tmp_path)
    case = _case(
        tmp_path,
        "auto_preview",
        gpu_host="gpu.example.test",
        gpu_ssh_key=str(key),
        gpu_auto_confirm=False,
    )
    preview = srv.start_solver(case_name="auto_preview", confirm=False)
    assert preview["success"] is True
    assert preview.get("job_id") in {None, ""}
    assert preview["data"]["executed"] is False
    assert preview["data"]["confirm_required"] is True
    assert preview["data"]["backend_requested"] == "auto"
    assert preview["data"]["backend_used"] == "gpu"
    assert preview["data"]["use_gpu"] is True
    jobs = srv.get_job_status(case_name="auto_preview")
    assert jobs["data"]["jobs"] == []
    assert "petscFoam" not in (case / "system" / "controlDict").read_text(encoding="utf-8")


def test_explicit_gpu_confirm_false_still_returns_preview(tmp_path: Path) -> None:
    key = _key(tmp_path)
    _case(
        tmp_path,
        "explicit_preview",
        gpu_host="gpu.example.test",
        gpu_ssh_key=str(key),
        gpu_auto_confirm=True,
    )
    preview = srv.start_solver(case_name="explicit_preview", backend="gpu", confirm=False)
    assert preview["success"] is True
    assert preview["data"]["executed"] is False
    assert preview["data"]["confirm_required"] is True
    assert preview["data"]["backend_requested"] == "gpu"
    jobs = srv.get_job_status(case_name="explicit_preview")
    assert jobs["data"]["jobs"] == []


def test_auto_reachable_probe_runs_on_openfoam_gpu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = _key(tmp_path)
    _docker_which(monkeypatch)
    settings = _setup(
        tmp_path,
        mode=OpenFOAMMode.DOCKER,
        gpu_host="gpu.example.test",
        gpu_ssh_key=str(key),
    )
    created = srv.create_case(
        name="auto_live_gpu",
        template="hagen_poiseuille",
        classification="public_demo",
    )
    assert created["success"] is True
    probed = {"count": 0}

    def fake_probe(_settings: Settings, **_kwargs: object) -> bool:
        probed["count"] += 1
        return True

    monkeypatch.setattr(
        "vcfd.mcp_server.remote_gpu.probe_gpu_reachable",
        fake_probe,
    )
    monkeypatch.setattr(srv, "preflight_ssh", lambda *_args, **_kwargs: None)
    captured = _fake_job_start(monkeypatch)
    started = srv.start_solver(case_name="auto_live_gpu")
    assert started["success"] is True
    assert probed["count"] == 1
    assert started["data"]["backend_requested"] == "auto"
    assert started["data"]["backend_used"] == "gpu"
    assert started["data"]["use_gpu"] is True
    assert started["data"]["docker_image"] == CUDA_IMAGE
    meta = captured["meta"]
    assert isinstance(meta, dict)
    assert meta["backend_used"] == "gpu"
    assert meta["use_gpu"] is True
    command = captured["command"]
    assert isinstance(command, list)
    assert "vcfd.mcp_server.remote_gpu" in command
    assert "--use-gpu" in command
    case = settings.cases_root / "auto_live_gpu"
    assert "petscFoam" in (case / "system" / "controlDict").read_text(encoding="utf-8")


def test_auto_unreachable_probe_falls_back_to_local_cpu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = _key(tmp_path)
    _docker_which(monkeypatch)
    _setup(
        tmp_path,
        mode=OpenFOAMMode.DOCKER,
        gpu_host="gpu.example.test",
        gpu_ssh_key=str(key),
    )
    created = srv.create_case(
        name="auto_fallback",
        template="hagen_poiseuille",
        classification="public_demo",
    )
    assert created["success"] is True
    monkeypatch.setattr(
        "vcfd.mcp_server.remote_gpu.probe_gpu_reachable",
        lambda *_args, **_kwargs: False,
    )
    captured = _fake_job_start(monkeypatch)
    started = srv.start_solver(case_name="auto_fallback")
    assert started["success"] is True
    assert started["data"]["backend_requested"] == "auto"
    assert started["data"]["backend_used"] == "local"
    assert started["data"]["fallback_reason"] == FALLBACK_UNREACHABLE
    assert FALLBACK_UNREACHABLE in started["summary"]
    meta = captured["meta"]
    assert isinstance(meta, dict)
    assert meta["backend_used"] == "local"
    assert meta["fallback_reason"] == FALLBACK_UNREACHABLE
    command = captured["command"]
    assert isinstance(command, list)
    assert "vcfd.mcp_server.remote_gpu" not in command


def test_explicit_gpu_unreachable_does_not_fall_back(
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
        name="gpu_strict",
        template="hagen_poiseuille",
        classification="public_demo",
    )
    assert created["success"] is True

    def boom(*_args: object, **_kwargs: object) -> None:
        from vcfd.mcp_server.remote_gpu import HOST_UNREACHABLE

        raise RuntimeError(HOST_UNREACHABLE)

    monkeypatch.setattr(srv, "preflight_ssh", boom)
    failed = srv.start_solver(case_name="gpu_strict", backend="gpu", confirm=True)
    assert failed["success"] is False
    assert "openfoam-gpu is running" in failed["summary"]
    assert "does not start or stop EC2" in failed["summary"]
    jobs = srv.get_job_status(case_name="gpu_strict")
    assert jobs["data"]["jobs"] == []


def test_explicit_local_skips_ssh_probe_when_gpu_is_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = _key(tmp_path)
    _case(
        tmp_path,
        "force_local",
        gpu_host="gpu.example.test",
        gpu_ssh_key=str(key),
    )

    def boom(*_args: object, **_kwargs: object) -> bool:
        raise AssertionError("backend=local must not probe openfoam-gpu")

    monkeypatch.setattr("vcfd.mcp_server.remote_gpu.probe_gpu_reachable", boom)
    started = srv.start_solver(case_name="force_local", backend="local")
    assert started["success"] is True
    assert started["data"]["backend_requested"] == "local"
    assert started["data"]["backend_used"] == "local"
    assert "fallback_reason" not in started["data"]
    _wait_job(started["job_id"])


def test_auto_probe_uses_short_connect_timeout(tmp_path: Path) -> None:
    key = _key(tmp_path)
    settings = _setup(
        tmp_path,
        mode=OpenFOAMMode.DOCKER,
        gpu_host="gpu.example.test",
        gpu_ssh_key=str(key),
    )
    argv = ssh_reachability_argv(settings)
    assert argv[0] == "ssh"
    assert f"ConnectTimeout={AUTO_PROBE_CONNECT_TIMEOUT}" in argv
    assert argv[-1] == "true"
    used, reason = resolve_solver_backend(settings, "local")
    assert used == "local"
    assert reason is None

    class OkRunner:
        def __call__(self, argv: list[str] | tuple[str, ...], timeout: int | None):
            from vcfd.mcp_server.remote_gpu import CommandResult

            assert f"ConnectTimeout={AUTO_PROBE_CONNECT_TIMEOUT}" in argv
            assert timeout == AUTO_PROBE_CONNECT_TIMEOUT + 2
            return CommandResult(0, "", list(argv))

    assert probe_gpu_reachable(settings, run=OkRunner()) is True
