"""End-to-end MCP tool flow in mock OpenFOAM mode."""

from pathlib import Path

from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv

REPO = Path(__file__).resolve().parents[1]


def _setup(tmp_path: Path) -> Settings:
    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=REPO / "cases" / "templates",
        jobs_root=tmp_path / "jobs",
        openfoam_mode=OpenFOAMMode.MOCK,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
        auto_open_paraview=False,
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings


def test_full_pipe_pipeline_mock(tmp_path: Path):
    _setup(tmp_path)

    r = srv.create_case(name="pipe_demo", template="hagen_poiseuille")
    assert r["success"] is True

    r = srv.set_pipe_parameters(
        case_name="pipe_demo",
        radius=0.05,
        bulk_velocity=0.1,
        viscosity=0.1,
        density=1000.0,
    )
    assert r["success"] is True
    assert abs(r["data"]["reynolds_number"] - 100.0) < 1e-9

    r = srv.generate_mesh(case_name="pipe_demo", background=False)
    assert r["success"] is True

    r = srv.check_mesh(case_name="pipe_demo")
    assert r["success"] is True

    r = srv.start_solver(case_name="pipe_demo")
    assert r["success"] is True
    job_id = r["job_id"]
    assert job_id

    # Wait briefly for mock job thread
    import time

    for _ in range(50):
        st = srv.get_job_status(job_id=job_id)
        if st["data"].get("state") in {"finished", "failed", "stopped"}:
            break
        time.sleep(0.05)

    st = srv.get_job_status(job_id=job_id)
    assert st["data"]["state"] == "finished"

    r = srv.summarize_results(case_name="pipe_demo")
    assert r["success"] is True

    r = srv.compare_to_analytical(case_name="pipe_demo")
    assert r["success"] is True
    assert "re" in r["data"]
    # Mock U is a uniform placeholder. The comparison must say so, and the
    # profile error must stay large so a zero-error stand-in cannot slip through.
    assert r["data"]["validating"] is False
    assert r["data"]["openfoam_mode"] == "mock"
    assert "non-validating" in r["summary"]
    assert r["data"]["max_rel_error"] > 1.0
    # Uniform mock pressure is 0 Pa, so the drop error is the full analytical Δp.
    assert r["data"]["delta_p_sampled_pa"] == 0.0
    assert r["data"]["delta_p_analytical_pa"] > 0.0
    assert r["data"]["delta_p_rel_error"] == 1.0
    assert "Field sampling fallback" not in " ".join(r["warnings"])

    r = srv.export_for_paraview(case_name="pipe_demo")
    assert r["success"] is True
    assert r["data"].get("zip_path")
    assert r["data"]["paraview_opened"] is False

    r = srv.delete_case(case_name="pipe_demo", confirm=False)
    assert r["success"] is False
    r = srv.delete_case(case_name="pipe_demo", confirm=True)
    assert r["success"] is True


def test_list_empty(tmp_path: Path):
    _setup(tmp_path)
    r = srv.list_cases()
    assert r["success"] is True
    assert r["data"]["cases"] == []


class _Proc:
    def __init__(self, returncode: int, stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = ""
        self.stderr = stderr


def test_export_open_paraview_on_request(tmp_path: Path, monkeypatch):
    _setup(tmp_path)
    calls: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        calls.append(list(cmd))
        return _Proc(0)

    monkeypatch.setattr(srv.subprocess, "run", fake_run)
    assert srv.create_case(name="pipe_pv", template="hagen_poiseuille")["success"]
    vtk_dir = str(tmp_path / "workspace" / "pipe_pv" / "VTK")

    quiet = srv.export_for_paraview(case_name="pipe_pv", upload_s3=False)
    assert quiet["success"] is True
    assert quiet["data"]["paraview_opened"] is False
    assert calls == []

    opened = srv.export_for_paraview(case_name="pipe_pv", upload_s3=False, open_paraview=True)
    assert opened["success"] is True
    assert opened["data"]["paraview_opened"] is True
    assert f"Launched ParaView on {vtk_dir}." in opened["summary"]
    assert calls == [["open", "-a", "ParaView", vtk_dir]]


def test_export_open_paraview_from_env(tmp_path: Path, monkeypatch):
    settings = _setup(tmp_path)
    settings.auto_open_paraview = True
    calls: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        calls.append(list(cmd))
        return _Proc(0)

    monkeypatch.setattr(srv.subprocess, "run", fake_run)
    assert srv.create_case(name="pipe_env", template="hagen_poiseuille")["success"]
    vtk_dir = str(tmp_path / "workspace" / "pipe_env" / "VTK")

    opened = srv.export_for_paraview(case_name="pipe_env", upload_s3=False, open_paraview=False)
    assert opened["success"] is True
    assert opened["data"]["paraview_opened"] is True
    assert calls == [["open", "-a", "ParaView", vtk_dir]]


def test_export_open_paraview_failure_keeps_export(tmp_path: Path, monkeypatch):
    _setup(tmp_path)

    def fake_run(_cmd, **_kwargs):
        return _Proc(1, stderr="Unable to find application named ParaView")

    monkeypatch.setattr(srv.subprocess, "run", fake_run)
    assert srv.create_case(name="pipe_miss", template="hagen_poiseuille")["success"]
    result = srv.export_for_paraview(case_name="pipe_miss", upload_s3=False, open_paraview=True)
    assert result["success"] is True
    assert result["data"]["paraview_opened"] is False
    assert "Launched ParaView" not in result["summary"]
    assert any("not launched" in warning for warning in result["warnings"])
