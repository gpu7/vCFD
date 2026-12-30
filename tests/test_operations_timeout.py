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
