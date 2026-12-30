"""Case Study #1 improvement-campaign projects, comparison, and mass balance."""

from __future__ import annotations

import json
import math
from pathlib import Path

from vcfd.campaign.fields import parse_phi_log
from vcfd.campaign.pipe_mesh import PipeMeshLevel
from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.postprocess import build_run_artifacts

REPO = Path(__file__).resolve().parents[1]
PROJECTS = REPO / "cases" / "projects"
DEMOS = json.loads((REPO / "cases" / "public_demos.json").read_text(encoding="utf-8"))

VARIANTS = {
    "laminar-pipe-flow-case2-3d-r1-tight": {
        "n_side": 10,
        "n_radial": 10,
        "n_axial": 100,
        "cells": 50_000,
        "corrected": False,
        "n_corr": 1,
        "parabolic": False,
    },
    "laminar-pipe-flow-case2-3d-r2-corrected": {
        "n_side": 10,
        "n_radial": 10,
        "n_axial": 100,
        "cells": 50_000,
        "corrected": True,
        "n_corr": 2,
        "parabolic": False,
    },
    "laminar-pipe-flow-case2-3d-r3-coarse": {
        "n_side": 8,
        "n_radial": 8,
        "n_axial": 80,
        "cells": 25_600,
        "corrected": True,
        "n_corr": 2,
        "parabolic": False,
    },
    "laminar-pipe-flow-case2-3d-r4-medium": {
        "n_side": 12,
        "n_radial": 12,
        "n_axial": 120,
        "cells": 86_400,
        "corrected": True,
        "n_corr": 2,
        "parabolic": False,
    },
    "laminar-pipe-flow-case2-3d-r5-fine": {
        "n_side": 18,
        "n_radial": 18,
        "n_axial": 180,
        "cells": 291_600,
        "corrected": True,
        "n_corr": 2,
        "parabolic": False,
    },
    "laminar-pipe-flow-case2-3d-r6-parabolic": {
        "n_side": 12,
        "n_radial": 12,
        "n_axial": 120,
        "cells": 86_400,
        "corrected": True,
        "n_corr": 2,
        "parabolic": True,
    },
}


def _setup(tmp_path: Path) -> Settings:
    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=REPO / "cases" / "templates",
        projects_root=PROJECTS,
        jobs_root=tmp_path / "jobs",
        openfoam_mode=OpenFOAMMode.MOCK,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
        auto_open_paraview=False,
        public_demos_file=REPO / "cases" / "public_demos.json",
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings


def test_variants_are_approved_public_demos() -> None:
    for name in VARIANTS:
        assert name in DEMOS["projects"]
        meta = json.loads((PROJECTS / name / "vcfd.json").read_text(encoding="utf-8"))
        assert meta["classification"] == "public_demo"
        assert meta["approved_public"] is True
        assert (PROJECTS / name / "case.yaml").read_text(encoding="utf-8").startswith(
            f"name: {name}\n"
        )
        text = (PROJECTS / name / "case.yaml").read_text(encoding="utf-8")
        assert "geometry: circular_pipe_3d" in text


def test_variant_dictionaries_match_campaign_plan() -> None:
    source = PROJECTS / "laminar-pipe-flow-case2-3d"
    source_schemes = (source / "system" / "fvSchemes").read_text(encoding="utf-8")
    assert "Gauss linear orthogonal" in source_schemes
    for name, spec in VARIANTS.items():
        root = PROJECTS / name
        block = (root / "system" / "blockMeshDict").read_text(encoding="utf-8")
        schemes = (root / "system" / "fvSchemes").read_text(encoding="utf-8")
        solution = (root / "system" / "fvSolution").read_text(encoding="utf-8")
        gpu_solution = (root / "system" / "fvSolution.gpu").read_text(encoding="utf-8")
        control = (root / "system" / "controlDict").read_text(encoding="utf-8")
        gpu_control = (root / "system" / "controlDict.gpu").read_text(encoding="utf-8")
        velocity = (root / "0" / "U").read_text(encoding="utf-8")
        level = PipeMeshLevel(
            name, spec["n_side"], spec["n_radial"], spec["n_axial"], spec["cells"]
        )
        assert level.cells == spec["cells"]
        hex_token = f"({spec['n_side']} {spec['n_radial']} {spec['n_axial']})"
        core_token = f"({spec['n_side']} {spec['n_side']} {spec['n_axial']})"
        assert block.count(core_token) + block.count(hex_token) >= 5
        assert f"nNonOrthogonalCorrectors {spec['n_corr']};" in solution
        assert f"nNonOrthogonalCorrectors {spec['n_corr']};" in gpu_solution
        assert "tolerance        1e-9;" in solution
        assert "tolerance       1e-10;" in solution
        assert "relTol           0;" in solution
        assert "p               1e-7;" in solution
        assert "U               1e-8;" in solution
        assert "endTime         3000;" in control
        assert "endTime         3000;" in gpu_control
        assert "petscFoam" in gpu_control
        assert "petscFoam" not in control
        for text in (control, gpu_control):
            assert "surfaceRegion" not in text
            assert "functionObjectLibs" not in text
            assert "inletPhi" in text
            assert "outletPhi" in text
            assert "regionType      patch;" in text
            assert "start       (0 0 0);" in text
            assert "end         (10 0 0);" in text
            assert "radial7" in text
            assert "radial8" in text
            assert "radial9" in text
            assert "pPlane7" in text
            assert "pPlane9" in text
            assert "wallShearStress" in text
            assert "basePoint       (7 0 0);" in text
            assert "basePoint       (9 0 0);" in text
        if spec["corrected"]:
            assert "Gauss linear corrected;" in schemes
            assert "default         corrected;" in schemes
        else:
            assert "Gauss linear orthogonal;" in schemes
            assert "default         orthogonal;" in schemes
        assert "div(phi,U)      bounded Gauss linear;" in schemes
        if spec["parabolic"]:
            assert "codedFixedValue" not in velocity
            assert "uniformFixedValue" in velocity
            assert "type            expression;" in velocity
            assert "pos().y()" in velocity
            assert "pos().z()" in velocity
            assert "/0.5" in velocity
            assert "2.0*" in velocity
            assert "dynamicCode" not in velocity
        else:
            assert "uniform (1 0 0)" in velocity
            assert "codedFixedValue" not in velocity


def _parabolic_axial_speed(radius: float, pipe_radius: float = 0.5, umax: float = 2.0) -> float:
    rr = min(radius / pipe_radius, 1.0)
    return umax * (1.0 - rr * rr)


def test_r6_parabolic_inlet_matches_developed_profile() -> None:
    root = PROJECTS / "laminar-pipe-flow-case2-3d-r6-parabolic"
    velocity = (root / "0" / "U").read_text(encoding="utf-8")
    block = (root / "system" / "blockMeshDict").read_text(encoding="utf-8")
    spec = (root / "case.yaml").read_text(encoding="utf-8")
    assert "R = 0.5 m" in block
    assert "arc 4 5 (0 0 0.5)" in block
    assert "(0  0.25    0.25)" in block
    assert "radius_m: 0.5" in spec
    assert "u_max_m_s: 2.0" in spec
    assert "codedFixedValue" not in velocity
    assert "uniformFixedValue" in velocity
    # Axis along +x: only the x component is nonzero, radius from y and z.
    assert "pos().y()" in velocity
    assert "pos().z()" in velocity
    assert "pos().x()" not in velocity
    assert math.isclose(_parabolic_axial_speed(0.0), 2.0)
    assert math.isclose(_parabolic_axial_speed(0.5), 0.0)
    assert math.isclose(_parabolic_axial_speed(0.25), 1.5)
    # Continuous mean of u(r) = 2 (1 - (r/R)^2) over the disk is 1 m/s.
    samples = 2000
    pipe_radius = 0.5
    dr = pipe_radius / samples
    total = 0.0
    for i in range(samples):
        radius = (i + 0.5) * dr
        total += _parabolic_axial_speed(radius) * radius * dr
    mean = 2.0 * total / (pipe_radius * pipe_radius)
    assert math.isclose(mean, 1.0, rel_tol=0.0, abs_tol=1e-6)


def test_list_projects_includes_variants(tmp_path: Path) -> None:
    _setup(tmp_path)
    listed = srv.list_projects()
    names = {item["name"] for item in listed["data"]["projects"]}
    for name in VARIANTS:
        assert name in names


def _write_developed_field(case: Path) -> None:
    time_dir = case / "1000"
    time_dir.mkdir(parents=True, exist_ok=True)
    rows: list[tuple[tuple[float, float, float], float, float]] = []
    radius = 0.5
    for x_value in (7.0, 8.2, 8.8, 9.0):
        for radial, y_value, z_value in (
            (0.0, 0.0, 0.0),
            (0.1, 0.1, 0.0),
            (0.25, 0.0, 0.25),
            (0.4, -0.4, 0.0),
        ):
            speed = 2.0 * (1.0 - (radial / radius) ** 2)
            rows.append(((x_value, y_value, z_value), speed, 0.32 * (10.0 - x_value)))
    _write_vector(time_dir / "C", [row[0] for row in rows], "[0 1 0 0 0 0 0]")
    _write_vector(time_dir / "U", [(row[1], 0.0, 0.0) for row in rows], "[0 1 -1 0 0 0 0]")
    _write_scalar(time_dir / "p", [row[2] for row in rows])
    (case / "case.yaml").write_text(
        (PROJECTS / "laminar-pipe-flow-case2-3d" / "case.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )


def test_developed_gradient_from_cell_bands(tmp_path: Path) -> None:
    _setup(tmp_path)
    created = srv.create_case(
        name="pipe3d-r1-tight",
        project="laminar-pipe-flow-case2-3d-r1-tight",
        classification="public_demo",
    )
    assert created["success"] is True
    case = tmp_path / "workspace" / "pipe3d-r1-tight"
    _write_developed_field(case)
    compared = srv.compare_to_analytical(
        case_name="pipe3d-r1-tight",
        reference="developed_gradient",
        brief=False,
    )
    assert compared["success"] is True
    data = compared["data"]
    assert data["reference"] == "developed_gradient"
    assert data["pressure_source"] == "cell_band"
    assert math.isclose(data["dpdx_analytical_pa_per_m"], -0.32)
    assert math.isclose(data["dpdx_sampled_pa_per_m"], -0.32, abs_tol=1e-9)
    assert data["dpdx_rel_error"] < 1e-9
    assert math.isclose(data["u_max_numerical"], 2.0, abs_tol=1e-9)
    defaulted = srv.compare_to_analytical(case_name="pipe3d-r1-tight", brief=False)
    assert defaulted["success"] is True
    assert defaulted["data"]["reference"] == "window"


def test_developed_gradient_prefers_plane_averages_and_axis_sample(tmp_path: Path) -> None:
    _setup(tmp_path)
    assert srv.create_case(
        name="pipe3d-r4-medium",
        project="laminar-pipe-flow-case2-3d-r4-medium",
        classification="public_demo",
    )["success"]
    case = tmp_path / "workspace" / "pipe3d-r4-medium"
    _write_developed_field(case)
    plane7 = case / "postProcessing" / "pPlane7" / "1000"
    plane9 = case / "postProcessing" / "pPlane9" / "1000"
    axis = case / "postProcessing" / "axisAndRadii" / "1000"
    plane7.mkdir(parents=True)
    plane9.mkdir(parents=True)
    axis.mkdir(parents=True)
    (plane7 / "surfaceFieldValue.dat").write_text(
        "# Time areaAverage(p)\n1000 0.96\n",
        encoding="utf-8",
    )
    (plane9 / "surfaceFieldValue.dat").write_text(
        "# Time areaAverage(p)\n1000 0.32\n",
        encoding="utf-8",
    )
    (axis / "axis_U.xy").write_text(
        "# x Ux Uy Uz\n7 1.99 0 0\n8 2.0 0 0\n9 1.98 0 0\n",
        encoding="utf-8",
    )
    compared = srv.compare_to_analytical(
        case_name="pipe3d-r4-medium",
        reference="developed_gradient",
        brief=False,
    )
    assert compared["success"] is True
    data = compared["data"]
    assert data["pressure_source"] == "postProcessing"
    assert math.isclose(data["p_plane_first"], 0.96)
    assert math.isclose(data["p_plane_last"], 0.32)
    assert math.isclose(data["dpdx_sampled_pa_per_m"], -0.32, abs_tol=1e-12)
    assert math.isclose(data["u_max_axis"], 2.0)
    assert data["u_max_source"] == "axis_sample"


AXIS_P_U_FIXTURE = """\
0 \t3.754059 \t1 \t0 \t0
0.1 \t3.7207053 \t1.0350413 \t-2.4954336e-16 \t-1.8174619e-17
8.9 \t0.36159963 \t1.9822453 \t-4.7181103e-12 \t2.1146963e-13
10 \t6.4210853e-15 \t1.9835694 \t3.8434562e-12 \t3.1552994e-12
"""

RADIAL_P_U_FIXTURE = """\
0.0 \t0.36159963 \t1.9822453 \t-4.7181103e-12 \t2.1146963e-13
0.1 \t0.36000000 \t1.9000000 \t0 \t0
"""


def test_developed_gradient_reads_openfoam_p_then_u_columns(tmp_path: Path) -> None:
    _setup(tmp_path)
    assert srv.create_case(
        name="pipe3d-r1-tight",
        project="laminar-pipe-flow-case2-3d-r1-tight",
        classification="public_demo",
    )["success"]
    case = tmp_path / "workspace" / "pipe3d-r1-tight"
    _write_developed_field(case)
    axis = case / "postProcessing" / "axisAndRadii" / "258"
    axis.mkdir(parents=True)
    (axis / "axis_p_U.xy").write_text(AXIS_P_U_FIXTURE, encoding="utf-8")
    (axis / "radial8_p_U.xy").write_text(RADIAL_P_U_FIXTURE, encoding="utf-8")
    compared = srv.compare_to_analytical(
        case_name="pipe3d-r1-tight",
        reference="developed_gradient",
        brief=False,
    )
    assert compared["success"] is True
    data = compared["data"]
    assert data["u_max_source"] == "axis_sample"
    assert math.isclose(data["u_max_axis"], 1.9822453, abs_tol=1e-9)
    assert math.isclose(data["u_max_numerical"], 1.9822453, abs_tol=1e-9)
    assert math.isclose(data["u_max_axis_x"], 8.9, abs_tol=1e-9)
    assert data["u_max_axis"] < 2.5
    assert not math.isclose(data["u_max_axis"], 3.754059)
    brief = srv.compare_to_analytical(
        case_name="pipe3d-r1-tight",
        reference="developed_gradient",
    )
    assert brief["success"] is True
    assert math.isclose(brief["data"]["u_max_axis"], 1.9822453, abs_tol=1e-9)


def test_compare_and_artifacts_report_inlet_outlet_phi(tmp_path: Path) -> None:
    _setup(tmp_path)
    assert srv.create_case(
        name="pipe3d-r1-tight",
        project="laminar-pipe-flow-case2-3d-r1-tight",
        classification="public_demo",
    )["success"]
    case = tmp_path / "workspace" / "pipe3d-r1-tight"
    _write_developed_field(case)
    inlet = case / "postProcessing" / "inletPhi" / "0"
    outlet = case / "postProcessing" / "outletPhi" / "0"
    inlet.mkdir(parents=True)
    outlet.mkdir(parents=True)
    (inlet / "surfaceFieldValue.dat").write_text(
        "# Region type : patch inlet\n"
        "# Time sum(phi)\n"
        "0 \t-7.85e-01\n"
        "250 \t-7.82172325e-01\n",
        encoding="utf-8",
    )
    (outlet / "surfaceFieldValue.dat").write_text(
        "# Region type : patch outlet\n"
        "# Time sum(phi)\n"
        "0 \t7.85e-01\n"
        "250 \t7.82172325e-01\n",
        encoding="utf-8",
    )
    full = srv.compare_to_analytical(
        case_name="pipe3d-r1-tight",
        reference="developed_gradient",
        brief=False,
    )
    assert full["success"] is True
    assert math.isclose(full["data"]["inlet_phi"], -7.82172325e-01)
    assert math.isclose(full["data"]["outlet_phi"], 7.82172325e-01)
    assert full["data"]["mass_balance_rel_error"] == 0.0
    brief = srv.compare_to_analytical(
        case_name="pipe3d-r1-tight",
        reference="developed_gradient",
    )
    assert brief["success"] is True
    assert math.isclose(brief["data"]["inlet_phi"], -7.82172325e-01)
    assert math.isclose(brief["data"]["outlet_phi"], 7.82172325e-01)
    assert brief["data"]["mass_balance_rel_error"] == 0.0
    assert "mass-balance" in brief["summary"]
    compact = json.loads((case / "validation_summary.json").read_text(encoding="utf-8"))
    assert compact["case"] == "pipe3d-r1-tight"
    assert compact["reference"] == "developed_gradient"
    assert compact["geometry"] == "circular_pipe_3d"
    assert compact["u_max"]["sample_x_min"] == 7.0
    assert compact["u_max"]["sample_x_max"] == 9.0
    assert compact["dpdx"]["planes_m"] == [7.0, 9.0]
    assert math.isclose(compact["mass_balance"]["inlet_phi"], -7.82172325e-01)
    assert math.isclose(compact["mass_balance"]["outlet_phi"], 7.82172325e-01)
    assert compact["mass_balance"]["rel_error"] == 0.0
    assert (case / "validation_summary.json").stat().st_size < 20_000
    (case / "validation_summary.json").unlink()
    backfill = srv.compare_to_analytical(
        case_name="pipe3d-r1-tight",
        reference="developed_gradient",
    )
    assert backfill["success"] is True
    assert (case / "validation_summary.json").is_file()
    build_run_artifacts(case)
    payload = json.loads((case / "analysis" / "mesh_convergence.json").read_text())
    mass = payload["mass_balance"]
    assert math.isclose(mass["inlet_phi"], -7.82172325e-01)
    assert math.isclose(mass["outlet_phi"], 7.82172325e-01)
    assert mass["relative"] == 0.0
    assert mass["source"] == "postProcessing"


def test_parse_phi_log_accepts_pipe_and_campaign_names() -> None:
    pipe = parse_phi_log(
        "surfaceFieldValue inMassFlow write:\n"
        "    sum(inlet) of phi = -0.25\n"
        "surfaceFieldValue outMassFlow write:\n"
        "    sum(outlet) of phi = 0.249\n"
    )
    assert pipe["phi_inlet"] == -0.25
    assert pipe["mass_balance_rel"] is not None
    assert pipe["mass_balance_rel"] < 0.01
    named = parse_phi_log(
        "surfaceFieldValue inletPhi write:\n"
        "    sum(inlet) of phi = -0.10\n"
        "surfaceFieldValue outletPhi write:\n"
        "    sum(outlet) of phi = 0.1001\n"
    )
    assert named["phi_inlet"] == -0.10
    assert named["mass_balance_rel"] is not None
    airway = parse_phi_log(
        "surfaceFieldValue inletPhi write:\n"
        "    sum(inlet) of phi = -0.00011778253\n"
        "surfaceFieldValue outletLeftPhi write:\n"
        "    sum(outletLeft) of phi = 5.873807e-05\n"
        "surfaceFieldValue outletRightPhi write:\n"
        "    sum(outletRight) of phi = 5.9110236e-05\n"
    )
    assert airway["flow_split_left"] is not None
    assert airway["mass_balance_rel"] is not None


def test_build_run_artifacts_reads_inmassflow_log(tmp_path: Path) -> None:
    case = tmp_path / "pipe"
    case.mkdir()
    (case / "log.simpleFoam").write_text(
        "Time = 1\n"
        "surfaceFieldValue inMassFlow write:\n"
        "    sum(inlet) of phi = -0.25\n"
        "surfaceFieldValue outMassFlow write:\n"
        "    sum(outlet) of phi = 0.25\n"
        "End\n",
        encoding="utf-8",
    )
    build_run_artifacts(case)
    payload = json.loads((case / "analysis" / "mesh_convergence.json").read_text())
    mass = payload["mass_balance"]
    assert mass["inlet_phi"] == -0.25
    assert mass["outlet_phi"] == 0.25
    assert mass["relative"] == 0.0


def test_archive_preview_variant_into_parent_project(tmp_path: Path) -> None:
    settings = _setup(tmp_path)
    assert srv.create_case(
        name="pipe3d-r1-tight",
        project="laminar-pipe-flow-case2-3d-r1-tight",
        classification="public_demo",
    )["success"]
    preview = srv.archive_case_results(
        case_dir="pipe3d-r1-tight",
        project_name="laminar-pipe-flow-case2-3d",
        run_label="r1_tight",
        confirm=False,
    )
    assert preview["success"] is True
    dest = preview["data"]["destination"]
    assert dest.startswith("cases/projects/laminar-pipe-flow-case2-3d/results/")
    assert dest.endswith("_r1_tight")
    assert settings.projects_root == PROJECTS


def _write_vector(path: Path, values: list[tuple[float, float, float]], dimensions: str) -> None:
    lines = [
        "FoamFile { version 2.0; format ascii; class volVectorField; object V; }",
        f"dimensions {dimensions};",
        "internalField nonuniform List<vector>",
        str(len(values)),
        "(",
    ]
    lines.extend(f"({x} {y} {z})" for x, y, z in values)
    lines.extend([")", ";"])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_scalar(path: Path, values: list[float]) -> None:
    lines = [
        "FoamFile { version 2.0; format ascii; class volScalarField; object p; }",
        "dimensions [0 2 -2 0 0 0 0];",
        "internalField nonuniform List<scalar>",
        str(len(values)),
        "(",
    ]
    lines.extend(str(value) for value in values)
    lines.extend([")", ";"])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
