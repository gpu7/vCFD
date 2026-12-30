"""Slow MCP tools return an operation id; status stays fast."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.mcp_server.jobs import JobRecord, JobState

REPO = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.raw_operation


def _setup(tmp_path: Path, *, mode: OpenFOAMMode = OpenFOAMMode.MOCK) -> Settings:
    repo = tmp_path / "repo"
    cases_root = repo / "cases" / "workspace"
    projects_root = repo / "cases" / "projects"
    (repo / "cases").mkdir(parents=True)
    (repo / ".gitignore").write_text("results/\n", encoding="utf-8")
    projects_root.mkdir(parents=True)
    (projects_root / ".gitignore").write_text("# projects\n", encoding="utf-8")
    (repo / "cases" / "public_demos.json").write_text(
        '{"templates": ["hagen_poiseuille"], "projects": ["demo-project"]}\n',
        encoding="utf-8",
    )
    settings = Settings(
        cases_root=cases_root,
        templates_root=REPO / "cases" / "templates",
        projects_root=projects_root,
        jobs_root=tmp_path / "jobs",
        openfoam_mode=mode,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
        auto_open_paraview=False,
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings


def _case(tmp_path: Path, name: str = "pipe_demo") -> Path:
    _setup(tmp_path)
    created = srv.create_case(
        name=name,
        template="hagen_poiseuille",
        classification="public_demo",
    )
    assert created["success"] is True
    case = tmp_path / "repo" / "cases" / "workspace" / name
    (case / "validation_summary.json").write_text("{}\n", encoding="utf-8")
    (case / "log.simpleFoam").write_text("Time = 1\nEnd\n", encoding="utf-8")
    return case


def _wait(operation_id: str, *, timeout: float = 5.0) -> dict:
    deadline = time.time() + timeout
    status: dict = {}
    while time.time() < deadline:
        status = srv.get_operation_status(operation_id)
        if status["data"]["state"] in {"succeeded", "failed"}:
            return status
        time.sleep(0.02)
    return status


def test_archive_confirm_returns_immediately_and_status_reports_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _case(tmp_path)
    original = srv.write_archive_case_results

    def slow_archive(*args: object, **kwargs: object) -> dict:
        if kwargs.get("confirm"):
            time.sleep(0.4)
        return original(*args, **kwargs)

    monkeypatch.setattr(srv, "write_archive_case_results", slow_archive)
    started = time.monotonic()
    result = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=False,
        confirm=True,
    )
    elapsed = time.monotonic() - started
    assert elapsed < 0.3
    assert result["success"] is True
    assert result["data"]["state"] in {"queued", "running"}
    operation_id = result["data"]["operation_id"]
    assert operation_id
    mid = srv.get_operation_status(operation_id)
    assert mid["data"]["state"] in {"queued", "running", "succeeded"}
    assert "elapsed_sec" in mid["data"]
    done = _wait(operation_id)
    assert done["success"] is True
    assert done["data"]["state"] == "succeeded"
    assert done["data"]["step"] == "done"
    final = done["data"]["result"]
    assert final["success"] is True
    assert final["data"]["destination"].endswith("2026-12-24_voice_run")
    listed = srv.list_operations()
    assert any(item["operation_id"] == operation_id for item in listed["data"]["operations"])


def test_archive_rerequest_reuses_running_operation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _case(tmp_path)
    original = srv.write_archive_case_results

    def slow_archive(*args: object, **kwargs: object) -> dict:
        if kwargs.get("confirm"):
            time.sleep(0.5)
        return original(*args, **kwargs)

    monkeypatch.setattr(srv, "write_archive_case_results", slow_archive)
    first = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=False,
        confirm=True,
    )
    second = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=False,
        confirm=True,
    )
    assert first["data"]["operation_id"] == second["data"]["operation_id"]
    assert second["data"]["reused"] is True
    done = _wait(first["data"]["operation_id"])
    assert done["data"]["state"] == "succeeded"


def test_archive_failure_is_reported_exactly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _case(tmp_path)

    def boom(*_args: object, **kwargs: object) -> dict:
        if kwargs.get("confirm"):
            return {
                "summary": "git push failed with code 1. remote rejected",
                "success": False,
                "data": {},
                "warnings": [],
            }
        return {
            "summary": "preview",
            "success": True,
            "data": {"dry_run": True},
            "warnings": [],
        }

    monkeypatch.setattr(srv, "write_archive_case_results", boom)
    started = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=False,
        confirm=True,
    )
    done = _wait(started["data"]["operation_id"])
    assert done["success"] is False
    assert done["data"]["state"] == "failed"
    assert done["summary"] == "git push failed with code 1. remote rejected"
    assert done["data"]["error"] == "git push failed with code 1. remote rejected"


def test_generate_mesh_returns_operation_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _case(tmp_path, "mesh_case")
    original = srv._generate_mesh_now

    def slow_mesh(*args: object, **kwargs: object) -> dict:
        time.sleep(0.4)
        return original(*args, **kwargs)

    monkeypatch.setattr(srv, "_generate_mesh_now", slow_mesh)
    started = time.monotonic()
    result = srv.generate_mesh(case_name="mesh_case")
    assert time.monotonic() - started < 0.3
    assert result["data"]["operation_id"]
    assert result["data"]["state"] in {"queued", "running"}
    done = _wait(result["data"]["operation_id"])
    assert done["data"]["state"] == "succeeded"
    assert done["data"]["result"]["success"] is True


def test_get_job_status_does_not_block_on_result_pull(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _setup(tmp_path, mode=OpenFOAMMode.DOCKER)
    created = srv.create_case(
        name="gpu_case",
        template="hagen_poiseuille",
        classification="public_demo",
    )
    assert created["success"] is True
    rec = JobRecord(
        job_id="jobpull01",
        case_name="gpu_case",
        command=["true"],
        state=JobState.FINISHED,
        returncode=0,
        meta={
            "backend": "gpu",
            "backend_used": "gpu",
            "solver": "simpleFoam",
            "use_gpu": True,
            "results_pull": "pending",
        },
    )
    srv._j()._records[rec.job_id] = rec
    srv._j()._persist(rec)

    def slow_pull(*_args: object, **_kwargs: object) -> dict:
        time.sleep(0.6)
        case = settings.cases_root / "gpu_case"
        (case / "1000").mkdir(exist_ok=True)
        (case / "1000" / "U").write_text("u\n", encoding="utf-8")
        return {
            "files_pulled": ["1000/U"],
            "file_count": 1,
            "bytes_pulled": 2,
            "latest_time": "1000",
        }

    monkeypatch.setattr(srv, "pull_remote_gpu_results", slow_pull)
    monkeypatch.setattr(srv, "probe_remote_progress", lambda *_a, **_k: {"latest_time": "40"})
    started = time.monotonic()
    status = srv.get_job_status(job_id="jobpull01")
    elapsed = time.monotonic() - started
    assert elapsed < 0.3
    assert status["success"] is True
    assert status["data"]["results_ready"] is False
    pull_id = status["data"]["pull_operation_id"]
    assert pull_id
    again = srv.get_job_status(job_id="jobpull01")
    assert again["data"]["pull_operation_id"] == pull_id
    mid = srv.get_operation_status(pull_id)
    assert mid["data"]["state"] in {"queued", "running"}
    assert mid["data"]["step"]
    done = _wait(pull_id)
    assert done["data"]["state"] == "succeeded"
    assert done["data"]["file_count"] == 1
    assert done["data"]["bytes_pulled"] == 2
    ready = srv.get_job_status(job_id="jobpull01")
    assert ready["data"]["results_ready"] is True
    assert "newest time directory 40" in status["summary"]
    assert "that directory is the iteration" in status["summary"]


def _finished_gpu_job(job_id: str, case_name: str, **meta: object) -> JobRecord:
    payload = {
        "backend": "gpu",
        "backend_used": "gpu",
        "solver": "simpleFoam",
        "use_gpu": True,
        "results_pull": "pending",
        **meta,
    }
    rec = JobRecord(
        job_id=job_id,
        case_name=case_name,
        command=["true"],
        state=JobState.FINISHED,
        returncode=0,
        meta=payload,
    )
    srv._j()._records[rec.job_id] = rec
    srv._j()._persist(rec)
    return rec


def test_client_pull_and_probe_use_the_client_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_client_separation import _settings, _write_clients

    _write_clients(tmp_path)
    settings = _settings(
        tmp_path,
        openfoam_mode=OpenFOAMMode.DOCKER,
        gpu_host="openfoam-gpu.example.test",
        gpu_ssh_key=str(tmp_path / "shared.pem"),
        gpu_user="ubuntu",
        gpu_remote_dir="/home/ubuntu/vCFD/cases/workspace/remote_mcp",
    )
    (tmp_path / "shared.pem").write_text("shared\n", encoding="utf-8")
    created = srv.create_case(
        name="client_gpu",
        template="hagen_poiseuille",
        classification="private_client",
        client_id="example-client",
    )
    assert created["success"] is True
    client_root = tmp_path / "clients" / "example-client"
    _finished_gpu_job(
        "clientjob1",
        "client_gpu",
        private_client=True,
        client_id="example-client",
        remote_host="gpu.example-client.invalid",
        remote_user="ubuntu",
        remote_ssh_key=str(tmp_path / "example-client.pem"),
        remote_dir="/home/ubuntu/vCFD/cases/workspace/remote_mcp",
        cases_root=str(client_root),
    )
    seen: list[str] = []

    def record_pull(run_settings: Settings, case_name: str, **_kwargs: object) -> dict:
        seen.append(str(run_settings.gpu_host))
        assert run_settings.gpu_host == "gpu.example-client.invalid"
        assert run_settings.gpu_ssh_key == str(tmp_path / "example-client.pem")
        assert Path(run_settings.cases_root) == client_root
        assert case_name == "client_gpu"
        return {"files_pulled": ["1000/U"], "file_count": 1, "bytes_pulled": 2}

    def record_probe(run_settings: Settings, *_args: object, **_kwargs: object) -> dict:
        seen.append(str(run_settings.gpu_host))
        assert run_settings.gpu_host == "gpu.example-client.invalid"
        return {"latest_time": "20", "iteration": "20"}

    monkeypatch.setattr(srv, "pull_remote_gpu_results", record_pull)
    monkeypatch.setattr(srv, "probe_remote_progress", record_probe)
    status = srv.get_job_status(job_id="clientjob1")
    assert status["success"] is True
    pull_id = status["data"]["pull_operation_id"]
    done = _wait(pull_id)
    assert done["data"]["state"] == "succeeded"
    assert seen
    assert "openfoam-gpu.example.test" not in seen
    assert settings.gpu_host == "openfoam-gpu.example.test"

    missing = _finished_gpu_job(
        "clientjob2",
        "client_gpu",
        private_client=True,
        client_id="example-client",
    )
    refused = srv.get_job_status(job_id=missing.job_id)
    assert refused["data"]["results_ready"] is False
    assert "shared GPU host" in refused["data"]["pull_error"]
    assert "openfoam-gpu.example.test" not in seen


def test_resolve_same_case_pulls_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _setup(tmp_path, mode=OpenFOAMMode.DOCKER)
    created = srv.create_case(
        name="gpu_case",
        template="hagen_poiseuille",
        classification="public_demo",
    )
    assert created["success"] is True
    pulls = {"count": 0}

    def fake_pull(*_args: object, **_kwargs: object) -> dict:
        pulls["count"] += 1
        return {"files_pulled": ["1000/U"], "file_count": 1, "bytes_pulled": 2}

    monkeypatch.setattr(srv, "pull_remote_gpu_results", fake_pull)
    monkeypatch.setattr(srv, "probe_remote_progress", lambda *_a, **_k: None)
    _finished_gpu_job("solveone", "gpu_case")
    first = srv.get_job_status(job_id="solveone")
    _wait(first["data"]["pull_operation_id"])
    assert pulls["count"] == 1
    assert srv.get_job_status(job_id="solveone")["data"]["results_ready"] is True

    case = settings.cases_root / "gpu_case"
    (case / ".vcfd_results_pulled").write_text("solveone\n", encoding="utf-8")
    _finished_gpu_job("solvetwo", "gpu_case")
    second = srv.get_job_status(job_id="solvetwo")
    assert second["data"]["results_ready"] is False
    _wait(second["data"]["pull_operation_id"])
    assert pulls["count"] == 2
    assert (case / ".vcfd_results_pulled").read_text(encoding="utf-8").strip() == "solvetwo"
    listed = srv.get_job_status(case_name="gpu_case")
    assert any(item["job_id"] == "solvetwo" for item in listed["data"]["jobs"])


def test_archive_confirm_does_not_wait_on_ls_remote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _case(tmp_path)

    def slow_preview(*_args: object, **_kwargs: object) -> dict:
        time.sleep(1.0)
        return {"summary": "preview", "success": True, "data": {}, "warnings": []}

    monkeypatch.setattr(srv, "write_archive_case_results", slow_preview)
    started = time.monotonic()
    result = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
    )
    assert time.monotonic() - started < 0.3
    assert result["data"]["operation_id"]
    assert result["data"]["state"] in {"queued", "running"}


def test_archive_status_includes_commit_push_and_pr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_archive_results import (
        _clone_with_bare_remote,
        _settings_for_clone,
        _stub_gh_runner,
        _write_case,
    )

    _remote, clone = _clone_with_bare_remote(tmp_path)
    _settings_obj, cases_root = _settings_for_clone(tmp_path, clone)
    case = _write_case(cases_root)
    monkeypatch.setattr("vcfd.archive.default_run", _stub_gh_runner)
    monkeypatch.setattr("vcfd.archive.shutil.which", lambda _name: "/usr/bin/gh")
    started = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
    )
    assert started["data"]["operation_id"]
    done = _wait(started["data"]["operation_id"], timeout=20)
    assert done["success"] is True, done["summary"]
    assert done["data"]["state"] == "succeeded"
    assert done["data"]["commit_sha"]
    assert done["data"]["pushed"] is True
    assert done["data"]["pr_url"] == "https://github.com/gpu7/vCFD/pull/99"
    assert done["data"]["pr_number"] == 99
