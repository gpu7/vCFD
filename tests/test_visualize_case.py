"""visualize_case path jail, script generation, mock runs, and mocked ParaView."""

from __future__ import annotations

import ast
import itertools
from pathlib import Path

import pytest

from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.visualize import (
    APPLICATIONS_ROOT,
    discover_paraview_binary,
    mac_paraview_binaries,
    placeholder_png_bytes,
    render_paraview_script,
)

REPO = Path(__file__).resolve().parents[1]
FILTER_COMBOS = (
    ["slice"],
    ["streamlines"],
    ["glyph"],
    ["plot_over_line"],
    ["slice", "streamlines", "glyph", "plot_over_line"],
)


def _setup(
    tmp_path: Path,
    *,
    mode: OpenFOAMMode = OpenFOAMMode.MOCK,
    paraview_cmd: str | None = None,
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
        paraview_cmd=paraview_cmd,
        pvbatch_cmd=pvbatch_cmd,
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings, cases_root


def _case(cases_root: Path, name: str = "pipe_demo") -> Path:
    case = cases_root / name
    case.mkdir(parents=True)
    (case / "constant").mkdir()
    (case / "system").mkdir()
    return case


def test_path_jail_and_invalid_parameters_are_rejected(tmp_path: Path) -> None:
    _settings, cases_root = _setup(tmp_path)
    case = _case(cases_root)
    traversal = srv.visualize_case(case_dir=str(cases_root / ".." / ".." / "etc"))
    assert traversal["success"] is False
    outside = tmp_path / "outside_case"
    outside.mkdir()
    escaped = srv.visualize_case(case_dir=str(outside))
    assert escaped["success"] is False
    missing = srv.visualize_case(case_dir="no_such_case")
    assert missing["success"] is False

    bad_field = srv.visualize_case(case_dir=str(case), field="U;rm")
    assert bad_field["success"] is False
    bad_component = srv.visualize_case(case_dir=str(case), component="W")
    assert bad_component["success"] is False
    bad_filters = srv.visualize_case(case_dir=str(case), filters=["clip"])
    assert bad_filters["success"] is False
    bad_mode = srv.visualize_case(case_dir=str(case), mode="interactive")
    assert bad_mode["success"] is False
    bad_camera = srv.visualize_case(case_dir=str(case), camera="perspective")
    assert bad_camera["success"] is False
    bad_axis = srv.visualize_case(case_dir=str(case), slice_axis="w")
    assert bad_axis["success"] is False
    bad_name = srv.visualize_case(case_dir=str(case), output_name="../escape")
    assert bad_name["success"] is False
    bad_time = srv.visualize_case(case_dir=str(case), time_step="soon")
    assert bad_time["success"] is False


@pytest.mark.parametrize("filters", FILTER_COMBOS)
@pytest.mark.parametrize("mode", ["gui", "batch"])
def test_generated_script_parses_for_filter_combos(
    tmp_path: Path, filters: list[str], mode: str
) -> None:
    foam = tmp_path / "pipe_demo" / "pipe_demo.foam"
    png = tmp_path / "pipe_demo" / "figures" / "view.png"
    csv = tmp_path / "pipe_demo" / "figures" / "view_profile.csv"
    source = render_paraview_script(
        foam_path=foam,
        png_path=png,
        csv_path=csv,
        field="U",
        component="Magnitude",
        filters=filters,
        mode=mode,
        camera="isometric",
        slice_axis="z",
        time_step="latest",
    )
    tree = ast.parse(source)
    assert tree is not None
    assert "GetBounds()" in source
    assert "from paraview.simple import *" in source
    assert repr(str(foam)) in source
    assert "OpenFOAMReader" in source
    if "slice" in filters:
        assert "Slice(" in source
    if "streamlines" in filters:
        assert "StreamTracer(" in source
    if "glyph" in filters:
        assert "Glyph(" in source
    if "plot_over_line" in filters:
        assert "PlotOverLine(" in source
        if mode == "batch":
            assert "SaveData(" in source
    if mode == "batch":
        assert "SaveScreenshot(" in source
        assert "ImageResolution=[1600, 900]" in source
    else:
        assert "SaveScreenshot(" not in source
        assert "Render()" in source


def test_generated_script_embeds_literals_without_injection(tmp_path: Path) -> None:
    nasty = tmp_path / "case with 'quotes'" / "pipe.foam"
    source = render_paraview_script(
        foam_path=nasty,
        png_path=tmp_path / "out.png",
        csv_path=tmp_path / "out.csv",
        field="U",
        component="X",
        filters=["slice"],
        mode="batch",
        camera="xy",
        slice_axis="x",
        time_step="12.5",
    )
    ast.parse(source)
    assert repr(str(nasty)) in source
    assert "FOAM_PATH = " + repr(str(nasty)) in source
    compile(source, "<paraview-view>", "exec")


def test_mock_gui_and_batch_end_to_end(tmp_path: Path) -> None:
    _settings, cases_root = _setup(tmp_path)
    case = _case(cases_root, "pipe_demo")

    gui = srv.visualize_case(case_dir=str(case), mode="gui")
    assert gui["success"] is True
    assert gui["data"]["mock"] is True
    assert set(gui) >= {"summary", "success", "data", "warnings"}
    foam = case / "pipe_demo.foam"
    assert foam.is_file()
    script = Path(gui["data"]["script_path"])
    assert script.is_file()
    ast.parse(script.read_text(encoding="utf-8"))
    assert gui["data"]["command"][1].startswith("--script=")
    assert gui["data"]["png_path"] is None
    assert not (case / "figures" / "view_U_slice.png").exists()

    batch = srv.visualize_case(
        case_dir="pipe_demo",
        mode="batch",
        filters=["slice", "plot_over_line"],
        field="p",
        component="Magnitude",
        camera="xz",
        slice_axis="y",
        time_step="100",
        output_name="pipe_batch",
    )
    assert batch["success"] is True
    assert batch["data"]["mock"] is True
    png = Path(batch["data"]["png_path"])
    csv = Path(batch["data"]["csv_path"])
    assert png.is_file()
    assert png.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert csv.is_file()
    assert "arc_length,p" in csv.read_text(encoding="utf-8")
    assert Path(batch["data"]["script_path"]).name == "pipe_batch.py"
    ast.parse(Path(batch["data"]["script_path"]).read_text(encoding="utf-8"))
    assert batch["data"]["command"][0].endswith("pvbatch") or batch["data"]["command"][
        0
    ] == "pvbatch"


class _FakeProc:
    def __init__(self, pid: int = 4242) -> None:
        self.pid = pid


class _FakeRun:
    def __init__(self, returncode: int = 0, stdout: str = "ok\n", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_non_mock_gui_and_batch_use_exact_argv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gui_bin = tmp_path / "bin" / "paraview"
    batch_bin = tmp_path / "bin" / "pvbatch"
    gui_bin.parent.mkdir()
    gui_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    batch_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    gui_bin.chmod(0o755)
    batch_bin.chmod(0o755)
    _settings, cases_root = _setup(
        tmp_path,
        mode=OpenFOAMMode.NATIVE,
        paraview_cmd=str(gui_bin),
        pvbatch_cmd=str(batch_bin),
    )
    case = _case(cases_root, "live_pipe")
    popen_calls: list[list[str]] = []
    run_calls: list[list[str]] = []

    def fake_popen(command, **kwargs):
        del kwargs
        popen_calls.append(list(command))
        return _FakeProc()

    def fake_run(command, **kwargs):
        del kwargs
        run_calls.append(list(command))
        figures = case / "figures"
        (figures / "view_U_slice.png").write_bytes(placeholder_png_bytes())
        return _FakeRun()

    monkeypatch.setattr("vcfd.visualize.subprocess.Popen", fake_popen)
    monkeypatch.setattr("vcfd.visualize.subprocess.run", fake_run)

    gui = srv.visualize_case(case_dir=str(case), mode="gui")
    assert gui["success"] is True
    assert gui["data"]["mock"] is False
    assert gui["data"]["pid"] == 4242
    script = Path(gui["data"]["script_path"])
    assert popen_calls == [[str(gui_bin.resolve()), f"--script={script}"]]
    assert gui["data"]["command"] == popen_calls[0]
    assert gui["data"]["foam_path"] == str(case / "live_pipe.foam")

    batch = srv.visualize_case(case_dir=str(case), mode="batch")
    assert batch["success"] is True
    batch_script = Path(batch["data"]["script_path"])
    assert run_calls == [[str(batch_bin.resolve()), str(batch_script)]]
    assert batch["data"]["png_path"] == str(case / "figures" / "view_U_slice.png")


def test_binary_discovery_fallback_and_missing_binary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    apps = tmp_path / "Applications"
    older = apps / "ParaView-5.13.0.app" / "Contents" / "MacOS"
    newer = apps / "ParaView-6.2.0.app" / "Contents" / "MacOS"
    plain = apps / "ParaView.app" / "Contents" / "MacOS"
    for folder in (older, newer, plain):
        folder.mkdir(parents=True)
        for name in ("paraview", "pvbatch"):
            binary = folder / name
            binary.write_text("#!/bin/sh\n", encoding="utf-8")
            binary.chmod(0o755)

    monkeypatch.setattr("vcfd.visualize.shutil.which", lambda _name: None)
    found = discover_paraview_binary("paraview", applications_root=apps)
    assert found == str(newer / "paraview")
    found_batch = discover_paraview_binary("pvbatch", applications_root=apps)
    assert found_batch == str(newer / "pvbatch")

    monkeypatch.setattr(
        "vcfd.visualize.shutil.which",
        lambda name: "/usr/bin/paraview" if name == "paraview" else None,
    )
    assert discover_paraview_binary("paraview", applications_root=apps) == "/usr/bin/paraview"

    empty_apps = tmp_path / "empty-apps"
    empty_apps.mkdir()
    monkeypatch.setattr("vcfd.visualize.shutil.which", lambda _name: None)
    monkeypatch.setattr("vcfd.visualize.APPLICATIONS_ROOT", empty_apps)
    _settings, cases_root = _setup(tmp_path, mode=OpenFOAMMode.NATIVE)
    case = _case(cases_root, "missing_pv")
    missing = srv.visualize_case(case_dir=str(case), mode="gui")
    assert missing["success"] is False
    assert "paraview was not found" in missing["summary"]
    assert Path(missing["data"]["script_path"]).is_file()
    assert "VCFD_PARAVIEW_CMD" in missing["summary"]

    missing_batch = srv.visualize_case(case_dir=str(case), mode="batch")
    assert missing_batch["success"] is False
    assert "pvbatch was not found" in missing_batch["summary"]
    assert Path(missing_batch["data"]["script_path"]).is_file()
    assert "VCFD_PVBATCH_CMD" in missing_batch["summary"]


def _write_executable(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(0o755)


def test_mac_pvbatch_discovered_under_contents_bin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    apps = tmp_path / "Applications"
    older_gui = apps / "ParaView-5.13.0.app" / "Contents" / "MacOS" / "paraview"
    older_batch = apps / "ParaView-5.13.0.app" / "Contents" / "bin" / "pvbatch"
    newer_gui = apps / "ParaView-6.2.0.app" / "Contents" / "MacOS" / "paraview"
    newer_batch = apps / "ParaView-6.2.0.app" / "Contents" / "bin" / "pvbatch"
    plain_gui = apps / "ParaView.app" / "Contents" / "MacOS" / "paraview"
    plain_batch = apps / "ParaView.app" / "Contents" / "bin" / "pvbatch"
    for path in (older_gui, older_batch, newer_gui, newer_batch, plain_gui, plain_batch):
        _write_executable(path)

    monkeypatch.setattr("vcfd.visualize.shutil.which", lambda _name: None)
    assert discover_paraview_binary("paraview", applications_root=apps) == str(newer_gui)
    assert discover_paraview_binary("pvbatch", applications_root=apps) == str(newer_batch)
    batch_hits = mac_paraview_binaries("pvbatch", applications_root=apps)
    assert batch_hits == [newer_batch, older_batch, plain_batch]
    gui_hits = mac_paraview_binaries("paraview", applications_root=apps)
    assert gui_hits == [newer_gui, older_gui, plain_gui]

    only_plain = tmp_path / "plain-apps"
    plain_only_gui = only_plain / "ParaView.app" / "Contents" / "MacOS" / "paraview"
    plain_only_batch = only_plain / "ParaView.app" / "Contents" / "bin" / "pvbatch"
    _write_executable(plain_only_gui)
    _write_executable(plain_only_batch)
    assert discover_paraview_binary("paraview", applications_root=only_plain) == str(
        plain_only_gui
    )
    assert discover_paraview_binary("pvbatch", applications_root=only_plain) == str(
        plain_only_batch
    )


def test_placeholder_png_is_valid_signature() -> None:
    data = placeholder_png_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    assert b"IHDR" in data
    assert b"IEND" in data


def test_all_filter_subsets_parse() -> None:
    names = ["slice", "streamlines", "glyph", "plot_over_line"]
    foam = Path("/tmp/case/case.foam")
    for count in range(1, 5):
        for combo in itertools.combinations(names, count):
            source = render_paraview_script(
                foam_path=foam,
                png_path=Path("/tmp/case/figures/view.png"),
                csv_path=Path("/tmp/case/figures/view_profile.csv"),
                field="wallShearStress",
                component="Magnitude",
                filters=list(combo),
                mode="batch",
                camera="auto",
                slice_axis="z",
                time_step="latest",
            )
            ast.parse(source)


def test_applications_root_default_is_mac_path() -> None:
    assert APPLICATIONS_ROOT == Path("/Applications")
