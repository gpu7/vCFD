"""Project copies, controlDict solvers, and planar analytical comparison."""

import json
import math
import time
from pathlib import Path

from vcfd.analytics.poiseuille import (
    PlanarChannelParams,
    mean_velocity_from_kinematic_drop,
    planar_axial_velocity,
    planar_centerline_velocity,
)
from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.mcp_server.case_spec import read_case_spec, read_control_dict_application

REPO = Path(__file__).resolve().parents[1]
PROJECTS = REPO / "cases" / "projects"
_CODED_BC_MARKERS = (
    "codedFixedValue",
    "codedMixed",
    "codedFixedGradient",
    "#codeStream",
    "dynamicCode",
    "groovyBC",
)
_SKIP_SCAN_SUFFIXES = {".md", ".json", ".yaml", ".yml", ".csv", ".svg", ".png", ".txt"}


def _setup(tmp_path: Path, projects_root: Path | None = None) -> Settings:
    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=REPO / "cases" / "templates",
        projects_root=projects_root or PROJECTS,
        jobs_root=tmp_path / "jobs",
        openfoam_mode=OpenFOAMMode.MOCK,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
        auto_open_paraview=False,
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings


def _wait(job_id: str) -> dict:
    status = srv.get_job_status(job_id=job_id)
    for _ in range(50):
        status = srv.get_job_status(job_id=job_id)
        if status["data"].get("state") in {"finished", "failed", "stopped"}:
            break
        time.sleep(0.05)
    return status


def test_committed_projects_have_no_coded_boundary_conditions() -> None:
    offenders: list[str] = []
    for path in PROJECTS.rglob("*"):
        if not path.is_file():
            continue
        if "results" in path.relative_to(PROJECTS).parts:
            continue
        if path.name == ".gitignore" or path.suffix.lower() in _SKIP_SCAN_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for marker in _CODED_BC_MARKERS:
            if marker in text:
                offenders.append(f"{path.relative_to(REPO)}: {marker}")
    assert offenders == []


def test_committed_project_metadata():
    case0 = read_case_spec(PROJECTS / "laminar-pipe-flow-case0")
    case1 = read_case_spec(PROJECTS / "laminar-pipe-flow-case1")
    case2 = read_case_spec(PROJECTS / "laminar-pipe-flow-case2")
    assert case0.geometry == "planar_channel"
    assert case0.cells == (100, 10, 1)
    assert case0.y_m == (-0.5, 0.5)
    assert case0.height_m == 1.0
    assert case0.nu == 0.01
    assert case0.u_in_m_s == 1.0
    assert case1.u_in_present is True
    assert case1.u_in_m_s is None
    assert case1.p_in == 1.53103
    assert case1.p_out == 0.0
    assert case2.u_in_m_s == 1.0
    pipe3d = read_case_spec(PROJECTS / "laminar-pipe-flow-case2-3d")
    assert pipe3d.geometry == "circular_pipe_3d"
    assert pipe3d.radius_m == 0.5
    assert pipe3d.diameter_m == 1.0
    assert pipe3d.length_m == 10.0
    assert pipe3d.nu == 0.01
    assert pipe3d.u_in_m_s == 1.0
    assert read_control_dict_application(PROJECTS / "laminar-pipe-flow-case0") == "icoFoam"
    assert read_control_dict_application(PROJECTS / "laminar-pipe-flow-case1") == "icoFoam"
    assert read_control_dict_application(PROJECTS / "laminar-pipe-flow-case2") == "simpleFoam"


def test_list_projects(tmp_path: Path):
    _setup(tmp_path)
    listed = srv.list_projects()
    assert listed["success"] is True
    by_name = {item["name"]: item for item in listed["data"]["projects"]}
    assert by_name["laminar-pipe-flow-case0"]["geometry"] == "planar_channel"
    assert by_name["laminar-pipe-flow-case0"]["application"] == "icoFoam"
    assert by_name["laminar-pipe-flow-case1"]["application"] == "icoFoam"
    assert by_name["laminar-pipe-flow-case2"]["application"] == "simpleFoam"
    assert by_name["laminar-pipe-flow-case2-3d"]["geometry"] == "circular_pipe_3d"
    assert by_name["laminar-pipe-flow-case2-3d"]["application"] == "simpleFoam"
    smoke = by_name["laminar-pipe-flow-case2-3d-gpu"]
    assert smoke["geometry"] == "circular_pipe_3d"
    assert smoke["application"] == "simpleFoam"
    smoke_spec = read_case_spec(PROJECTS / "laminar-pipe-flow-case2-3d-gpu")
    assert smoke_spec.geometry == "circular_pipe_3d"
    assert smoke_spec.radius_m == 0.5
    control = (PROJECTS / "laminar-pipe-flow-case2-3d-gpu" / "system" / "controlDict").read_text()
    assert "endTime         20;" in control
    assert "application     simpleFoam;" in control


def test_create_case_from_project_keeps_dictionaries(tmp_path: Path):
    _setup(tmp_path)
    created = srv.create_case(
        name="run0",
        project="laminar-pipe-flow-case0",
        classification="public_demo",
    )
    assert created["success"] is True
    assert "icoFoam" in created["summary"]
    assert any("mock" in warning.lower() for warning in created["warnings"])
    case = tmp_path / "workspace" / "run0"
    source = PROJECTS / "laminar-pipe-flow-case0"
    assert (case / "system" / "blockMeshDict").read_bytes() == (
        source / "system" / "blockMeshDict"
    ).read_bytes()
    assert (case / "system" / "controlDict").read_bytes() == (
        source / "system" / "controlDict"
    ).read_bytes()
    assert (case / "0" / "U").read_bytes() == (source / "0" / "U").read_bytes()
    assert (case / "system" / "modifyMeshDict").is_file()
    meta = json.loads((case / "vcfd.json").read_text(encoding="utf-8"))
    assert meta["project"] == "laminar-pipe-flow-case0"
    assert meta["solver"] == "icoFoam"
    assert meta["parameters"] == {}
    assert meta["physics"]["geometry"] == "planar_channel"
    assert "template" not in meta

    described = srv.describe_case(case_name="run0")
    assert "Project: laminar-pipe-flow-case0" in described["summary"]
    assert "icoFoam" in described["summary"]

    again = srv.create_case(
        name="run0",
        project="laminar-pipe-flow-case0",
        classification="public_demo",
    )
    assert again["success"] is False
    missing = srv.create_case(
        name="missing",
        project="no-such-project",
        classification="public_demo",
    )
    assert missing["success"] is False
    assert "not found" in missing["summary"].lower()


def test_project_ignores_template_and_refuses_pipe_rewrite(tmp_path: Path):
    _setup(tmp_path)
    created = srv.create_case(
        name="mix",
        template="cylinder_aeroacoustic",
        project="laminar-pipe-flow-case2", classification="public_demo")
    assert created["success"] is True
    assert created["data"]["solver"] == "simpleFoam"
    assert any("not used" in warning for warning in created["warnings"])
    block = tmp_path / "workspace" / "mix" / "system" / "blockMeshDict"
    original = block.read_bytes()
    assert b"ymin -0.5" in original
    refused = srv.set_pipe_parameters(case_name="mix", radius=0.02)
    assert refused["success"] is False
    assert "planar" in refused["summary"].lower()
    assert block.read_bytes() == original


def test_solver_comes_from_control_dict(tmp_path: Path):
    _setup(tmp_path)
    assert srv.create_case(
        name="run0",
        project="laminar-pipe-flow-case0",
        classification="public_demo",
    )["success"]
    assert srv.create_case(
        name="run2",
        project="laminar-pipe-flow-case2",
        classification="public_demo",
    )["success"]

    ico = srv.start_solver(case_name="run0")
    assert ico["success"] is True
    assert ico["data"]["meta"]["solver"] == "icoFoam"
    assert "icoFoam" in ico["data"]["command"][2]
    assert _wait(ico["job_id"])["data"]["state"] == "finished"
    assert (tmp_path / "workspace" / "run0" / "1000" / "U").is_file()

    steady = srv.start_solver(case_name="run2")
    assert steady["data"]["meta"]["solver"] == "simpleFoam"

    override = srv.start_solver(case_name="run2", solver="icoFoam")
    assert override["success"] is True
    assert override["data"]["meta"]["solver"] == "icoFoam"

    rejected = srv.start_solver(case_name="run2", solver="rm -rf")
    assert rejected["success"] is False
    assert "not an allowed solver" in rejected["summary"]

    control = tmp_path / "workspace" / "run0" / "system" / "controlDict"
    control.write_text(control.read_text(encoding="utf-8").replace("icoFoam", "rm -rf"))
    illegal = srv.start_solver(case_name="run0")
    assert illegal["success"] is False
    assert "not an allowed solver" in illegal["summary"]


def test_illegal_application_is_not_copied(tmp_path: Path):
    projects = tmp_path / "projects"
    bad = projects / "bad-app" / "system"
    bad.mkdir(parents=True)
    (bad / "controlDict").write_text("application rm -rf;\n", encoding="utf-8")
    (projects / "bad-app" / "case.yaml").write_text(
        "geometry: planar_channel\n",
        encoding="utf-8",
    )
    (tmp_path / "public_demos.json").write_text(
        '{"templates": [], "projects": ["bad-app"]}\n',
        encoding="utf-8",
    )
    _setup(tmp_path, projects)
    created = srv.create_case(name="bad", project="bad-app", classification="public_demo")
    assert created["success"] is False
    assert "not an allowed solver" in created["summary"]
    assert not (tmp_path / "workspace" / "bad").exists()


def test_planar_sample_window_and_case1_drop(tmp_path: Path):
    _setup(tmp_path)
    _write_channel(tmp_path / "workspace" / "chan", pressure_driven=False)
    compared = srv.compare_to_analytical(case_name="chan", brief=False)
    assert compared["success"] is True
    assert compared["data"]["geometry"] == "planar_channel"
    assert compared["data"]["validating"] is False
    assert compared["data"]["max_rel_error"] < 1e-9
    assert math.isclose(compared["data"]["delta_p_analytical_pa"], 1.2)
    assert math.isclose(compared["data"]["delta_p_sampled_pa"], 1.2)
    assert compared["data"]["sample_x_min"] == 8.0
    assert compared["data"]["sample_x_max"] == 9.0
    stored = json.loads(
        (tmp_path / "workspace" / "chan" / "validation.json").read_text(encoding="utf-8")
    )
    assert stored == compared
    assert stored["data"]["geometry"] == "planar_channel"
    assert any("density 1" in warning for warning in compared["warnings"])

    upstream = srv.compare_to_analytical(
        case_name="chan",
        sample_x_min=0.0,
        sample_x_max=2.0,
        brief=False,
    )
    assert upstream["success"] is True
    assert math.isclose(upstream["data"]["max_rel_error"], 0.75)
    one_side = srv.compare_to_analytical(case_name="chan", sample_x_min=1.0)
    assert one_side["success"] is False

    _write_channel(tmp_path / "workspace" / "driven", pressure_driven=True)
    driven = srv.compare_to_analytical(case_name="driven", brief=False)
    assert driven["success"] is True
    assert driven["data"]["pressure_driven"] is True
    mean = mean_velocity_from_kinematic_drop(
        height=1.0,
        length=10.0,
        nu=0.01,
        delta_p_kinematic=1.53103,
    )
    assert math.isclose(driven["data"]["u_mean"], mean)
    assert math.isclose(driven["data"]["u_mean"], 1.2758583333333333)
    assert math.isclose(driven["data"]["delta_p_analytical_pa"], 1.53103)
    assert driven["data"]["max_rel_error"] < 1e-9
    assert "imposed pressure drop" in driven["summary"]


def test_planar_yaml_window_and_unreadable_field(tmp_path: Path):
    _setup(tmp_path)
    case = _write_channel(tmp_path / "workspace" / "yaml-window", pressure_driven=False)
    yaml_path = case / "case.yaml"
    yaml_path.write_text(
        yaml_path.read_text(encoding="utf-8") + "analytic:\n  sample_x_m: [0, 2]\n",
        encoding="utf-8",
    )
    compared = srv.compare_to_analytical(case_name="yaml-window", brief=False)
    assert compared["success"] is True
    assert compared["data"]["sample_x_min"] == 0.0
    assert compared["data"]["sample_x_max"] == 2.0
    assert compared["data"]["max_rel_error"] > 0.5

    (case / "20" / "U").write_text("internalField banana;\n", encoding="utf-8")
    failed = srv.compare_to_analytical(case_name="yaml-window")
    assert failed["success"] is False
    assert "Could not read solved fields" in failed["summary"]

    pipe = tmp_path / "workspace" / "axisym"
    pipe.mkdir()
    (pipe / "case.yaml").write_text("geometry: axisymmetric_pipe\n", encoding="utf-8")
    (pipe / "vcfd.json").write_text("{}\n", encoding="utf-8")
    refused = srv.compare_to_analytical(case_name="axisym")
    assert refused["success"] is False
    assert "missing pipe parameters" in refused["summary"]


def test_case2_mock_pipeline(tmp_path: Path):
    _setup(tmp_path)
    assert srv.create_case(
        name="run2",
        project="laminar-pipe-flow-case2",
        classification="public_demo",
    )["success"]
    meshed = srv.generate_mesh(case_name="run2")
    assert meshed["success"] is True
    block = tmp_path / "workspace" / "run2" / "system" / "blockMeshDict"
    assert b"(100 10 1)" in block.read_bytes()
    assert (tmp_path / "workspace" / "run2" / "system" / "modifyMeshDict").is_file()

    started = srv.start_solver(case_name="run2")
    assert started["success"] is True
    assert _wait(started["job_id"])["data"]["state"] == "finished"

    summary = srv.summarize_results(case_name="run2")
    assert summary["success"] is True
    assert "run2" in summary["summary"]

    compared = srv.compare_to_analytical(case_name="run2", brief=False)
    assert compared["success"] is True
    assert compared["data"]["geometry"] == "planar_channel"
    assert compared["data"]["validating"] is False
    assert "non-validating" in compared["summary"]
    assert math.isclose(compared["data"]["u_mean"], 1.0)
    assert math.isclose(compared["data"]["delta_p_analytical_pa"], 1.2)
    assert compared["data"]["delta_p_sampled_pa"] == 0.0
    assert compared["data"]["max_rel_error"] > 0.0

    exported = srv.export_for_paraview(
        case_name="run2",
        upload_s3=False,
        open_paraview=False,
    )
    assert exported["success"] is True
    assert exported["data"]["paraview_opened"] is False
    assert exported["data"].get("zip_path")


def _write_channel(case: Path, *, pressure_driven: bool) -> Path:
    """20 x 2 x 1 channel. Developed U sits at x = 8–9 m; upstream U is 0."""
    nx, ny = 20, 2
    mean = 1.0
    imposed = 1.2
    if pressure_driven:
        imposed = 1.53103
        mean = mean_velocity_from_kinematic_drop(
            height=1.0,
            length=10.0,
            nu=0.01,
            delta_p_kinematic=imposed,
        )
    params = PlanarChannelParams(
        height=1.0,
        length=10.0,
        kinematic_viscosity=0.01,
        density=1.0,
        mean_velocity=mean,
    )
    developed = planar_axial_velocity(params, 0.25)
    assert math.isclose(developed, 0.75 * planar_centerline_velocity(params))
    velocities: list[tuple[float, float, float]] = []
    pressures: list[float] = []
    for _j in range(ny):
        for i in range(nx):
            x = (i + 0.5) * 0.5
            speed = developed if i >= 16 else 0.0
            velocities.append((speed, 0.0, 0.0))
            pressures.append(imposed * (1.0 - x / 10.0))
    (case / "20").mkdir(parents=True)
    _write_vectors(case / "20" / "U", velocities)
    _write_scalars(case / "20" / "p", pressures)
    inlet = "null" if pressure_driven else "1.0"
    analytic = ""
    if pressure_driven:
        analytic = "analytic:\n  p_in: 1.53103\n  p_out: 0\n"
    (case / "case.yaml").write_text(
        "geometry: planar_channel\n"
        "dimensions:\n"
        "  x_m: [0, 10]\n"
        "  y_m: [-0.5, 0.5]\n"
        "  height_m: 1.0\n"
        "  length_m: 10\n"
        "mesh:\n"
        "  cells: [20, 2, 1]\n"
        "nu: 0.01\n"
        f"U_in_m_s: {inlet}\n"
        f"{analytic}",
        encoding="utf-8",
    )
    return case


def _write_vectors(path: Path, values: list[tuple[float, float, float]]) -> None:
    body = "\n".join(f"({x} {y} {z})" for x, y, z in values)
    path.write_text(
        "FoamFile\n{\n    version 2.0;\n    format ascii;\n"
        "    class volVectorField;\n    object U;\n}\n"
        f"internalField nonuniform List<vector>\n{len(values)}\n(\n{body}\n)\n;\n",
        encoding="utf-8",
    )


def _write_scalars(path: Path, values: list[float]) -> None:
    body = "\n".join(str(value) for value in values)
    path.write_text(
        "FoamFile\n{\n    version 2.0;\n    format ascii;\n"
        "    class volScalarField;\n    object p;\n}\n"
        f"internalField nonuniform List<scalar>\n{len(values)}\n(\n{body}\n)\n;\n",
        encoding="utf-8",
    )
