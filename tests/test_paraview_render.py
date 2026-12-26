"""ParaView preset registration, deliverables script, and mock PNG bundle."""

from __future__ import annotations

import ast
import json
import os
import subprocess
from pathlib import Path

import pytest

from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.paraview_render import (
    ALLOWED_PRESETS,
    DELIVERABLE_PNGS,
    IMAGE_HEIGHT,
    IMAGE_WIDTH,
    build_pvbatch_command,
    cli_main,
    inspect_case_fields,
    paraview_capture,
    render_deliverables_script,
    validate_preset,
)
from vcfd.visualize import placeholder_png_bytes

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "paraview_render.py"


def _setup(
    tmp_path: Path,
    *,
    mode: OpenFOAMMode = OpenFOAMMode.MOCK,
    pvbatch_cmd: str | None = None,
) -> tuple[Settings, Path]:
    repo = tmp_path / "repo"
    cases_root = repo / "cases" / "workspace"
    projects_root = repo / "cases" / "projects"
    (repo / "cases").mkdir(parents=True)
    projects_root.mkdir(parents=True)
    settings = Settings(
        cases_root=cases_root,
        templates_root=REPO / "cases" / "templates",
        projects_root=projects_root,
        jobs_root=tmp_path / "jobs",
        openfoam_mode=mode,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
        auto_open_paraview=False,
        pvbatch_cmd=pvbatch_cmd,
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings, cases_root


def _case(
    cases_root: Path,
    name: str = "pipe_demo",
    *,
    with_u: bool = True,
    with_p: bool = True,
) -> Path:
    case = cases_root / name
    (case / "constant").mkdir(parents=True)
    (case / "system").mkdir()
    zero = case / "0"
    zero.mkdir()
    if with_u:
        (zero / "U").write_text("U\n", encoding="utf-8")
    if with_p:
        (zero / "p").write_text("p\n", encoding="utf-8")
    return case


def test_preset_registration_and_validation() -> None:
    assert "deliverables" in ALLOWED_PRESETS
    assert "slice" in ALLOWED_PRESETS
    assert validate_preset("deliverables") == "deliverables"
    with pytest.raises(ValueError, match="Invalid preset"):
        validate_preset("streamlines")
    with pytest.raises(ValueError, match="Invalid preset"):
        validate_preset("")


def test_deliverables_script_parses_and_names_pngs(tmp_path: Path) -> None:
    foam = tmp_path / "pipe_demo" / "pipe_demo.foam"
    output = tmp_path / "pipe_demo" / "renders"
    source = render_deliverables_script(
        foam_path=foam,
        output_dir=output,
        time_step="latest",
        has_u=True,
        has_p=True,
    )
    ast.parse(source)
    compile(source, "<deliverables>", "exec")
    assert "from paraview.simple import *" in source
    assert "velocity_slice.png" in source
    assert "pressure_slice.png" in source
    assert "mesh_overview.png" in source
    assert "Surface With Edges" in source
    assert "Viridis (matplotlib)" in source
    assert "Cool to Warm" in source
    assert f"IMAGE_RESOLUTION = {[IMAGE_WIDTH, IMAGE_HEIGHT]!r}" in source
    assert "view.Background = [1.0, 1.0, 1.0]" in source
    assert "Velocity magnitude" in source
    assert "Mesh overview" in source
    assert "is_2d" in source
    assert repr(str(foam)) in source


def test_deliverables_script_records_missing_fields(tmp_path: Path) -> None:
    source = render_deliverables_script(
        foam_path=tmp_path / "case.foam",
        output_dir=tmp_path / "renders",
        time_step="100",
        has_u=False,
        has_p=False,
    )
    ast.parse(source)
    assert "HAS_U = False" in source
    assert "HAS_P = False" in source
    assert "field U is unavailable" in source
    assert "field p is unavailable" in source


def test_command_construction() -> None:
    command = build_pvbatch_command("/opt/pvbatch", Path("/tmp/case/renders/deliverables.py"))
    assert command == ["/opt/pvbatch", "/tmp/case/renders/deliverables.py"]


def test_mock_deliverables_writes_three_pngs(tmp_path: Path) -> None:
    settings, cases_root = _setup(tmp_path)
    case = _case(cases_root)
    result = srv.paraview_capture(case_dir=str(case), preset="deliverables")
    assert result["success"] is True
    assert result["data"]["mock"] is True
    assert result["data"]["preset"] == "deliverables"
    png_paths = [Path(path) for path in result["data"]["png_paths"]]
    assert [path.name for path in png_paths] == list(DELIVERABLE_PNGS)
    for path in png_paths:
        assert path.is_file()
        assert path.parent == case / "renders"
        assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    script = Path(result["data"]["script_path"])
    ast.parse(script.read_text(encoding="utf-8"))
    assert result["data"]["command"][0].endswith("pvbatch") or result["data"]["command"][0] == (
        "pvbatch"
    )
    assert result["data"]["image_resolution"] == [1920, 1080]


def test_visualize_case_preset_deliverables(tmp_path: Path) -> None:
    _settings, cases_root = _setup(tmp_path)
    case = _case(cases_root, "via_visualize")
    result = srv.visualize_case(case_dir=str(case), preset="deliverables")
    assert result["success"] is True
    assert result["data"]["preset"] == "deliverables"
    assert (case / "renders" / "mesh_overview.png").is_file()
    bad = srv.visualize_case(case_dir=str(case), preset="volume")
    assert bad["success"] is False
    assert "Invalid preset" in bad["summary"]


def test_missing_fields_skip_slice_pngs(tmp_path: Path) -> None:
    settings, cases_root = _setup(tmp_path)
    case = _case(cases_root, "mesh_only", with_u=False, with_p=False)
    fields = inspect_case_fields(case)
    assert fields == {"U": False, "p": False}
    result = paraview_capture(settings, case_dir=str(case), preset="deliverables")
    assert result["success"] is True
    names = [Path(path).name for path in result["data"]["png_paths"]]
    assert names == ["mesh_overview.png"]
    assert any("Field U is unavailable" in item for item in result["warnings"])
    assert any("Field p is unavailable" in item for item in result["warnings"])
    assert not (case / "renders" / "velocity_slice.png").exists()
    assert not (case / "renders" / "pressure_slice.png").exists()


def test_custom_output_dir_and_jail(tmp_path: Path) -> None:
    settings, cases_root = _setup(tmp_path)
    case = _case(cases_root)
    custom = case / "client_pngs"
    result = paraview_capture(
        settings,
        case_dir=str(case),
        preset="deliverables",
        output_dir=str(custom),
    )
    assert result["success"] is True
    assert Path(result["data"]["output_dir"]) == custom.resolve()
    escaped = paraview_capture(
        settings,
        case_dir=str(case),
        preset="deliverables",
        output_dir=str(tmp_path / "outside"),
        jail_output=True,
    )
    assert escaped["success"] is False
    assert "escapes" in escaped["summary"]


def test_dry_run_reports_paths_without_pngs(tmp_path: Path) -> None:
    settings, cases_root = _setup(tmp_path)
    case = _case(cases_root, "dry_pipe")
    result = paraview_capture(
        settings,
        case_dir=str(case),
        preset="deliverables",
        dry_run=True,
    )
    assert result["success"] is True
    assert result["data"]["dry_run"] is True
    assert Path(result["data"]["script_path"]).is_file()
    assert not (case / "renders" / "velocity_slice.png").exists()
    planned = [Path(path).name for path in result["data"]["png_paths"]]
    assert planned == list(DELIVERABLE_PNGS)


def test_path_jail_and_unknown_preset(tmp_path: Path) -> None:
    _settings, cases_root = _setup(tmp_path)
    _case(cases_root)
    outside = tmp_path / "outside_case"
    outside.mkdir()
    escaped = srv.paraview_capture(case_dir=str(outside), preset="deliverables")
    assert escaped["success"] is False
    unknown = srv.paraview_capture(case_dir="pipe_demo", preset="glyphs")
    assert unknown["success"] is False
    assert "Invalid preset" in unknown["summary"]


class _FakeRun:
    def __init__(self, returncode: int = 0) -> None:
        self.returncode = returncode
        self.stdout = "VCFD_WROTE\n"
        self.stderr = ""


def test_non_mock_uses_exact_pvbatch_argv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    batch_bin = tmp_path / "bin" / "pvbatch"
    batch_bin.parent.mkdir()
    batch_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    batch_bin.chmod(0o755)
    settings, cases_root = _setup(
        tmp_path,
        mode=OpenFOAMMode.NATIVE,
        pvbatch_cmd=str(batch_bin),
    )
    case = _case(cases_root, "live_pipe")
    run_calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        del kwargs
        run_calls.append(list(command))
        renders = case / "renders"
        renders.mkdir(exist_ok=True)
        for name in DELIVERABLE_PNGS:
            (renders / name).write_bytes(placeholder_png_bytes())
        return _FakeRun()

    monkeypatch.setattr("vcfd.paraview_render.subprocess.run", fake_run)
    result = paraview_capture(settings, case_dir=str(case), preset="deliverables")
    assert result["success"] is True
    script = Path(result["data"]["script_path"])
    assert run_calls == [[str(batch_bin.resolve()), str(script)]]
    assert result["data"]["command"] == run_calls[0]
    assert [Path(path).name for path in result["data"]["png_paths"]] == list(DELIVERABLE_PNGS)


def test_cli_dry_run_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings, cases_root = _setup(tmp_path)
    case = _case(cases_root, "cli_pipe")
    monkeypatch.setenv("VCFD_OPENFOAM_MODE", "mock")
    monkeypatch.setenv("VCFD_CASES_ROOT", str(cases_root))
    monkeypatch.setenv("VCFD_PROJECTS_ROOT", str(settings.projects_root))
    code = cli_main([str(case), "--preset", "deliverables", "--dry-run", "--json", "--mock"])
    assert code == 0
    # cli_main prints JSON; re-run capture through the helper for path checks.
    result = paraview_capture(settings, case_dir=str(case), preset="deliverables", dry_run=True)
    assert result["success"] is True


def test_cli_script_help() -> None:
    proc = subprocess.run(
        ["uv", "run", "python", str(SCRIPT), "--help"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "deliverables" in proc.stdout
    assert "--preset" in proc.stdout


def test_cli_mock_json_writes_bundle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _settings, cases_root = _setup(tmp_path)
    case = _case(cases_root, "cli_mock")
    env = {
        **os.environ,
        "VCFD_OPENFOAM_MODE": "mock",
    }
    proc = subprocess.run(
        [
            "uv",
            "run",
            "python",
            str(SCRIPT),
            str(case),
            "--preset",
            "deliverables",
            "--mock",
            "--json",
        ],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["success"] is True
    assert len(payload["data"]["png_paths"]) == 3
    assert (case / "renders" / "mesh_overview.png").is_file()
