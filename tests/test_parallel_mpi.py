"""Local parallel MPI dispatch for start_solver."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.mcp_server.foam_runner import FoamRunner
from vcfd.mcp_server.parallel import (
    parallel_commands_run,
    read_number_of_subdomains,
    write_decompose_par_dict,
)

REPO = Path(__file__).resolve().parents[1]
CPU_IMAGE = "opencfd/openfoam-default:2506"
PARALLEL_SHELL_4 = (
    "decomposePar -force && "
    "mpirun --allow-run-as-root --use-hwthread-cpus -np 4 simpleFoam -parallel && "
    "reconstructPar -latestTime"
)


def _setup(tmp_path: Path, *, mode: OpenFOAMMode = OpenFOAMMode.MOCK) -> Settings:
    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=REPO / "cases" / "templates",
        jobs_root=tmp_path / "jobs",
        openfoam_mode=mode,
        openfoam_docker_image=CPU_IMAGE,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
        auto_open_paraview=False,
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings


def _case(tmp_path: Path, name: str = "pipe_mpi") -> Path:
    _setup(tmp_path)
    created = srv.create_case(name=name, template="hagen_poiseuille", classification="public_demo")
    assert created["success"] is True
    return tmp_path / "workspace" / name


def _wait_job(job_id: str) -> dict:
    status = {}
    for _ in range(50):
        status = srv.get_job_status(job_id=job_id)
        if status["data"].get("state") in {"finished", "failed", "stopped"}:
            return status
        time.sleep(0.05)
    return status


def _docker_which(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "vcfd.mcp_server.foam_runner.shutil.which",
        lambda _name: "/usr/bin/docker",
    )


def test_num_procs_one_keeps_serial_command_and_skips_decompose_dict(tmp_path: Path) -> None:
    case = _case(tmp_path, "serial_pipe")
    serial_cmd = srv._r().build_command(case, ["simpleFoam"])
    started = srv.start_solver(case_name="serial_pipe", num_procs=1)
    assert started["success"] is True
    assert started["data"]["command"] == serial_cmd
    assert started["data"]["meta"]["action"] == "solve"
    assert started["data"]["meta"]["solver"] == "simpleFoam"
    assert started["data"]["meta"]["timeout_sec"] == 60
    assert started["data"]["meta"]["backend_used"] == "local"
    assert "parallel" not in started["data"]
    assert "num_procs" not in started["data"]["meta"]
    assert not (case / "system" / "decomposeParDict").exists()
    assert "mpirun" not in " ".join(started["data"]["command"])
    assert "Started simpleFoam for case 'serial_pipe'" in started["summary"]


@pytest.mark.parametrize("bad", [0, -1, 100, 4.0, "4", True, None])
def test_invalid_num_procs_returns_clear_error(tmp_path: Path, bad: object) -> None:
    _case(tmp_path, "bad_np")
    result = srv.start_solver(case_name="bad_np", num_procs=bad)  # type: ignore[arg-type]
    assert result["success"] is False
    assert "num_procs must be an integer from 1 to 64" in result["summary"]
    assert not (tmp_path / "workspace" / "bad_np" / "system" / "decomposeParDict").exists()


def test_decompose_par_dict_generated_and_updated(tmp_path: Path) -> None:
    case = tmp_path / "case"
    (case / "system").mkdir(parents=True)
    path = write_decompose_par_dict(case, 4)
    text = path.read_text(encoding="utf-8")
    assert "FoamFile" in text
    assert "object      decomposeParDict;" in text
    assert "method          scotch;" in text
    assert read_number_of_subdomains(text) == 4
    original = text
    same = write_decompose_par_dict(case, 4)
    assert same.read_text(encoding="utf-8") == original
    updated = write_decompose_par_dict(case, 8)
    updated_text = updated.read_text(encoding="utf-8")
    assert read_number_of_subdomains(updated_text) == 8
    assert "method          scotch;" in updated_text
    leftover = case / "system" / "controlDict"
    leftover.write_text("keep-me\n", encoding="utf-8")
    write_decompose_par_dict(case, 2)
    assert leftover.read_text(encoding="utf-8") == "keep-me\n"


def test_docker_parallel_command_sequence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docker_which(monkeypatch)
    settings = Settings(
        openfoam_mode=OpenFOAMMode.DOCKER,
        openfoam_docker_image=CPU_IMAGE,
    )
    case = tmp_path / "pipe"
    case.mkdir()
    argv = FoamRunner(settings).build_solver_command(case, "simpleFoam", num_procs=4)
    serial = FoamRunner(settings).build_command(case, ["simpleFoam"])
    assert argv != serial
    assert CPU_IMAGE in argv
    shell = argv[-1]
    assert PARALLEL_SHELL_4 in shell
    decomp = shell.index("decomposePar -force")
    mpi = shell.index("mpirun --allow-run-as-root --use-hwthread-cpus -np 4 simpleFoam -parallel")
    recon = shell.index("reconstructPar -latestTime")
    assert decomp < mpi < recon
    serial_shell = serial[-1]
    assert "simpleFoam" in serial_shell
    assert "mpirun" not in serial_shell
    assert "decomposePar" not in serial_shell


def test_native_parallel_command_sequence(tmp_path: Path) -> None:
    settings = Settings(openfoam_mode=OpenFOAMMode.NATIVE)
    case = tmp_path / "pipe"
    case.mkdir()
    argv = FoamRunner(settings).build_solver_command(case, "icoFoam", num_procs=2)
    serial = FoamRunner(settings).build_command(case, ["icoFoam"])
    assert argv[0] == "bash"
    shell = argv[-1]
    expected = (
        "decomposePar -force && "
        "mpirun --allow-run-as-root --use-hwthread-cpus -np 2 icoFoam -parallel && "
        "reconstructPar -latestTime"
    )
    assert expected in shell
    assert shell.index("decomposePar -force") < shell.index("mpirun")
    assert shell.index("mpirun") < shell.index("reconstructPar -latestTime")
    assert "mpirun" not in serial[-1]
    assert serial[-1].endswith("icoFoam") or "icoFoam" in serial[-1]


def test_start_solver_docker_uses_parallel_shell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docker_which(monkeypatch)
    settings = _setup(tmp_path, mode=OpenFOAMMode.DOCKER)
    created = srv.create_case(
        name="dock_mpi",
        template="hagen_poiseuille",
        classification="public_demo",
    )
    assert created["success"] is True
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
    started = srv.start_solver(case_name="dock_mpi", num_procs=4)
    assert started["success"] is True
    command = captured["command"]
    assert isinstance(command, list)
    expected = (
        "decomposePar -force && "
        "mpirun --allow-run-as-root --use-hwthread-cpus -np 4 simpleFoam -parallel && "
        "reconstructPar -latestTime"
    )
    assert expected in command[-1]
    meta = captured["meta"]
    assert isinstance(meta, dict)
    assert meta["parallel"] is True
    assert meta["num_procs"] == 4
    assert meta["commands_run"] == parallel_commands_run("simpleFoam", 4)
    dict_path = settings.cases_root / "dock_mpi" / "system" / "decomposeParDict"
    assert read_number_of_subdomains(dict_path.read_text(encoding="utf-8")) == 4


def test_mock_parallel_start_solver_and_job_status(tmp_path: Path) -> None:
    case = _case(tmp_path, "mock_mpi")
    started = srv.start_solver(case_name="mock_mpi", num_procs=4)
    assert started["success"] is True
    assert started["data"]["parallel"] is True
    assert started["data"]["num_procs"] == 4
    assert started["data"]["commands_run"] == parallel_commands_run("simpleFoam", 4)
    assert started["data"]["meta"]["parallel"] is True
    assert started["data"]["meta"]["num_procs"] == 4
    dict_path = case / "system" / "decomposeParDict"
    assert dict_path.is_file()
    assert read_number_of_subdomains(dict_path.read_text(encoding="utf-8")) == 4
    status = _wait_job(started["job_id"])
    assert status["success"] is True
    assert status["data"]["state"] == "finished"
    assert status["data"]["meta"]["parallel"] is True
    assert status["data"]["meta"]["num_procs"] == 4
    assert (case / "1000" / "U").is_file()
    logs = srv.get_logs(job_id=started["job_id"], lines=40)
    assert logs["success"] is True
    tail = logs["data"]["log_tail"]
    assert "decomposePar -force" in tail
    assert "mpirun --allow-run-as-root --use-hwthread-cpus -np 4 simpleFoam -parallel" in tail
    assert "reconstructPar -latestTime" in tail
    summary = srv.summarize_results(case_name="mock_mpi")
    assert summary["success"] is True
    assert summary["data"]["latest_time"] == "1000"


def test_mock_parallel_updates_decompose_dict_when_ranks_change(tmp_path: Path) -> None:
    case = _case(tmp_path, "ranks_mpi")
    first = srv.start_solver(case_name="ranks_mpi", num_procs=4)
    assert first["success"] is True
    _wait_job(first["job_id"])
    path = case / "system" / "decomposeParDict"
    assert read_number_of_subdomains(path.read_text(encoding="utf-8")) == 4
    second = srv.start_solver(case_name="ranks_mpi", num_procs=8)
    assert second["success"] is True
    assert read_number_of_subdomains(path.read_text(encoding="utf-8")) == 8
    _wait_job(second["job_id"])
