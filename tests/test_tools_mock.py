"""End-to-end MCP tool flow in mock OpenFOAM mode."""

import json
import subprocess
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

    r = srv.create_case(name="pipe_demo", template="hagen_poiseuille", classification="public_demo")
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
    assert r["data"]["latest_time"] == "1000"
    assert r["data"]["max_residual"] == 1e-6
    assert "status" not in r["data"]
    full = srv.summarize_results(case_name="pipe_demo", brief=False)
    assert "status" in full["data"]

    r = srv.compare_to_analytical(case_name="pipe_demo")
    assert r["success"] is True
    assert "re" not in r["data"]
    assert "points" not in r["data"]
    assert "sample" not in r["data"]
    # Mock U is a uniform placeholder. The comparison must say so, and the
    # profile error must stay large so a zero-error stand-in cannot slip through.
    assert r["data"]["validating"] is False
    assert "non-validating" in r["summary"]
    assert r["data"]["u_max_rel_error"] > 1.0
    # Uniform mock pressure is 0 Pa, so the drop error is the full analytical Δp.
    assert r["data"]["delta_p_sampled_pa"] == 0.0
    assert r["data"]["delta_p_analytical_pa"] > 0.0
    assert r["data"]["delta_p_rel_error"] == 1.0
    assert "Field sampling fallback" not in " ".join(r["warnings"])
    stored = json.loads(
        (tmp_path / "workspace" / "pipe_demo" / "validation.json").read_text(encoding="utf-8")
    )
    assert stored["data"]["openfoam_mode"] == "mock"
    assert "re" in stored["data"]
    assert stored["data"]["points"]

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


_DEFAULT_PARAVIEW = [
    "ParaView",
    "ParaView-6.2.0",
    "/Applications/ParaView-6.2.0.app",
    "/Applications/ParaView.app",
]
_PARAVIEW_GUI = "/Applications/ParaView-6.2.0.app/Contents/MacOS/paraview"


def _no_paraview_gui(monkeypatch) -> None:
    """Keep open -a tests from starting the real ParaView GUI."""
    monkeypatch.setattr(srv, "_paraview_gui_executable", lambda: None)


def test_export_open_paraview_on_request(tmp_path: Path, monkeypatch):
    _setup(tmp_path)
    _no_paraview_gui(monkeypatch)
    monkeypatch.delenv("PARAVIEW_APP", raising=False)
    calls: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        calls.append(list(cmd))
        return _Proc(0)

    monkeypatch.setattr(srv.subprocess, "run", fake_run)
    assert srv.create_case(
        name="pipe_pv",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    foam = str(tmp_path / "workspace" / "pipe_pv" / "pipe_pv.foam")

    quiet = srv.export_for_paraview(case_name="pipe_pv", upload_s3=False)
    assert quiet["success"] is True
    assert quiet["data"]["paraview_opened"] is False
    assert quiet["data"]["paraview_tried"] == []
    assert quiet["data"]["paraview_target"] is None
    assert Path(foam).is_file()
    assert calls == []

    opened = srv.export_for_paraview(case_name="pipe_pv", upload_s3=False, open_paraview=True)
    assert opened["success"] is True
    assert opened["data"]["paraview_opened"] is True
    assert opened["data"]["paraview_tried"] == ["ParaView"]
    assert opened["data"]["paraview_target"] == foam
    assert f"Opened ParaView on {foam}." in opened["summary"]
    assert calls == [["open", "-a", "ParaView", foam]]


def test_export_open_paraview_from_env(tmp_path: Path, monkeypatch):
    settings = _setup(tmp_path)
    settings.auto_open_paraview = True
    _no_paraview_gui(monkeypatch)
    monkeypatch.delenv("PARAVIEW_APP", raising=False)
    calls: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        calls.append(list(cmd))
        return _Proc(0)

    monkeypatch.setattr(srv.subprocess, "run", fake_run)
    assert srv.create_case(
        name="pipe_env",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    foam = str(tmp_path / "workspace" / "pipe_env" / "pipe_env.foam")

    opened = srv.export_for_paraview(case_name="pipe_env", upload_s3=False, open_paraview=False)
    assert opened["success"] is True
    assert opened["data"]["paraview_opened"] is True
    assert opened["data"]["paraview_tried"] == ["ParaView"]
    assert opened["data"]["paraview_target"] == foam
    assert f"Opened ParaView on {foam}." in opened["summary"]
    assert calls == [["open", "-a", "ParaView", foam]]


def test_export_open_paraview_falls_back_to_versioned_app(tmp_path: Path, monkeypatch):
    _setup(tmp_path)
    _no_paraview_gui(monkeypatch)
    monkeypatch.delenv("PARAVIEW_APP", raising=False)
    calls: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        calls.append(list(cmd))
        if cmd[2] == "ParaView":
            return _Proc(1, stderr="Unable to find application named ParaView")
        return _Proc(0)

    monkeypatch.setattr(srv.subprocess, "run", fake_run)
    assert srv.create_case(
        name="pipe_fb",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    foam = str(tmp_path / "workspace" / "pipe_fb" / "pipe_fb.foam")

    opened = srv.export_for_paraview(case_name="pipe_fb", upload_s3=False, open_paraview=True)
    assert opened["success"] is True
    assert opened["data"]["paraview_opened"] is True
    assert opened["data"]["paraview_tried"] == ["ParaView", "ParaView-6.2.0"]
    assert opened["data"]["paraview_target"] == foam
    assert f"Opened ParaView on {foam}." in opened["summary"]
    assert calls == [
        ["open", "-a", "ParaView", foam],
        ["open", "-a", "ParaView-6.2.0", foam],
    ]


def test_export_open_paraview_uses_paraview_app_env(tmp_path: Path, monkeypatch):
    _setup(tmp_path)
    _no_paraview_gui(monkeypatch)
    monkeypatch.setenv("PARAVIEW_APP", "/Applications/ParaView-6.2.0.app")
    calls: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        calls.append(list(cmd))
        return _Proc(0)

    monkeypatch.setattr(srv.subprocess, "run", fake_run)
    assert srv.create_case(
        name="pipe_app",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    foam = str(tmp_path / "workspace" / "pipe_app" / "pipe_app.foam")

    opened = srv.export_for_paraview(case_name="pipe_app", upload_s3=False, open_paraview=True)
    assert opened["success"] is True
    assert opened["data"]["paraview_tried"] == ["/Applications/ParaView-6.2.0.app"]
    assert opened["data"]["paraview_target"] == foam
    assert calls == [["open", "-a", "/Applications/ParaView-6.2.0.app", foam]]


def test_export_open_paraview_failure_keeps_export(tmp_path: Path, monkeypatch):
    _setup(tmp_path)
    _no_paraview_gui(monkeypatch)
    monkeypatch.delenv("PARAVIEW_APP", raising=False)
    calls: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        calls.append(list(cmd))
        return _Proc(1, stderr="Unable to find application named ParaView")

    monkeypatch.setattr(srv.subprocess, "run", fake_run)
    assert srv.create_case(
        name="pipe_miss",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    result = srv.export_for_paraview(case_name="pipe_miss", upload_s3=False, open_paraview=True)
    foam = str(tmp_path / "workspace" / "pipe_miss" / "pipe_miss.foam")
    assert result["success"] is True
    assert result["data"]["paraview_opened"] is False
    assert result["data"]["paraview_target"] == foam
    assert result["data"]["paraview_tried"] == _DEFAULT_PARAVIEW
    assert [call[2] for call in calls] == _DEFAULT_PARAVIEW
    assert [call[3] for call in calls] == [foam] * len(_DEFAULT_PARAVIEW)
    assert "Opened ParaView" not in result["summary"]
    assert any("not launched" in warning for warning in result["warnings"])


def test_export_open_paraview_falls_back_to_vtk_file(tmp_path: Path, monkeypatch):
    _setup(tmp_path)
    _no_paraview_gui(monkeypatch)
    monkeypatch.delenv("PARAVIEW_APP", raising=False)
    real_touch = Path.touch

    def fake_touch(self, *args, **kwargs):
        if self.suffix == ".foam":
            raise OSError("read-only")
        return real_touch(self, *args, **kwargs)

    calls: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        calls.append(list(cmd))
        return _Proc(0)

    monkeypatch.setattr(srv.subprocess, "run", fake_run)
    assert srv.create_case(
        name="pipe_vtk",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    monkeypatch.setattr(Path, "touch", fake_touch)
    vtk_file = str(tmp_path / "workspace" / "pipe_vtk" / "VTK" / "case.vtk")

    opened = srv.export_for_paraview(case_name="pipe_vtk", upload_s3=False, open_paraview=True)
    assert opened["success"] is True
    assert opened["data"]["paraview_opened"] is True
    assert opened["data"]["paraview_target"] == vtk_file
    assert f"Opened ParaView on {vtk_file}." in opened["summary"]
    assert ".foam" not in opened["summary"]
    assert any("could not be created" in warning for warning in opened["warnings"])
    assert calls == [["open", "-a", "ParaView", vtk_file]]


class _StillRunning:
    def wait(self, timeout=None):
        raise subprocess.TimeoutExpired(cmd="paraview", timeout=timeout or 0.4)


def test_export_open_paraview_show_mesh_command(tmp_path: Path, monkeypatch):
    """Expected GUI launch: MacOS paraview --script=scripts/show_mesh.py."""
    _setup(tmp_path)
    monkeypatch.delenv("PARAVIEW_APP", raising=False)
    monkeypatch.setattr(srv, "_paraview_gui_executable", lambda: Path(_PARAVIEW_GUI))
    seen: dict[str, object] = {}

    def fake_popen(cmd, **kwargs):
        seen["cmd"] = list(cmd)
        seen["env"] = kwargs.get("env")
        seen["start_new_session"] = kwargs.get("start_new_session")
        return _StillRunning()

    def fail_run(*_args, **_kwargs):
        raise AssertionError("open -a should not run when the mesh script stays up")

    monkeypatch.setattr(srv.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(srv.subprocess, "run", fail_run)
    assert srv.create_case(
        name="pipe_mesh",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    foam = str(tmp_path / "workspace" / "pipe_mesh" / "pipe_mesh.foam")
    script = str(REPO / "scripts" / "show_mesh.py")
    expected = [_PARAVIEW_GUI, f"--script={script}"]

    opened = srv.export_for_paraview(case_name="pipe_mesh", upload_s3=False, open_paraview=True)
    assert opened["success"] is True
    assert opened["data"]["paraview_opened"] is True
    assert opened["data"]["paraview_target"] == foam
    assert opened["data"]["paraview_command"] == expected
    assert seen["cmd"] == expected
    env = seen["env"]
    assert isinstance(env, dict)
    assert env["VCFD_PARAVIEW_FOAM"] == foam
    assert seen["start_new_session"] is True
    assert f"Opened ParaView on {foam} in wireframe, solid color." in opened["summary"]


def test_export_open_paraview_script_failure_uses_open(tmp_path: Path, monkeypatch):
    _setup(tmp_path)
    monkeypatch.delenv("PARAVIEW_APP", raising=False)
    monkeypatch.setattr(srv, "_paraview_gui_executable", lambda: Path(_PARAVIEW_GUI))
    calls: list[list[str]] = []

    def fake_popen(_cmd, **_kwargs):
        raise OSError("spawn failed")

    def fake_run(cmd, **_kwargs):
        calls.append(list(cmd))
        return _Proc(0)

    monkeypatch.setattr(srv.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(srv.subprocess, "run", fake_run)
    assert srv.create_case(
        name="pipe_fall",
        template="hagen_poiseuille",
        classification="public_demo",
    )["success"]
    foam = str(tmp_path / "workspace" / "pipe_fall" / "pipe_fall.foam")

    opened = srv.export_for_paraview(case_name="pipe_fall", upload_s3=False, open_paraview=True)
    assert opened["success"] is True
    assert opened["data"]["paraview_command"] == ["open", "-a", "ParaView", foam]
    assert f"Opened ParaView on {foam}." in opened["summary"]
    assert "wireframe" not in opened["summary"]
    assert calls == [["open", "-a", "ParaView", foam]]
    assert any("did not start" in warning for warning in opened["warnings"])
