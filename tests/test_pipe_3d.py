"""3D circular pipe project: O-grid inputs and Hagen–Poiseuille compare."""

import json
import math
import random
from pathlib import Path

from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.mcp_server.field_sample import sample_pipe_3d
from vcfd.mcp_server.polymesh import read_cell_centres_and_volumes

REPO = Path(__file__).resolve().parents[1]
PROJECTS = REPO / "cases" / "projects"
PIPE3D = PROJECTS / "laminar-pipe-flow-case2-3d"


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
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings


def test_ogrid_blockmesh_is_a_full_pipe():
    text = (PIPE3D / "system" / "blockMeshDict").read_text(encoding="utf-8")
    assert text.count("hex (") == 5
    assert text.count("(10 10 100)") == 5
    assert "scale 1;" in text
    assert "type wall;" in text
    lowered = text.lower()
    assert "wedge" not in lowered
    assert "empty" not in lowered
    assert "symmetry" not in lowered
    walls = (PIPE3D / "0" / "U").read_text(encoding="utf-8")
    assert "noSlip" in walls
    assert "uniform (1 0 0)" in walls
    pressure = (PIPE3D / "0" / "p").read_text(encoding="utf-8")
    assert "[0 2 -2 0 0 0 0]" in pressure


def test_polymesh_cube_and_shared_face(tmp_path: Path):
    poly = tmp_path / "cube"
    _write_hex(poly, origin=(0.0, 0.0, 0.0), size=(1.0, 1.0, 1.0))
    centres, volumes = read_cell_centres_and_volumes(poly)
    assert len(centres) == 1
    assert math.isclose(volumes[0], 1.0, rel_tol=0.0, abs_tol=1e-12)
    assert all(math.isclose(value, 0.5, abs_tol=1e-12) for value in centres[0])

    shared = tmp_path / "two"
    _write_two_hexes_along_x(shared)
    centres, volumes = read_cell_centres_and_volumes(shared)
    assert len(centres) == 2
    assert math.isclose(volumes[0], 1.0, abs_tol=1e-12)
    assert math.isclose(volumes[1], 1.0, abs_tol=1e-12)
    assert math.isclose(centres[0][0], 0.5, abs_tol=1e-12)
    assert math.isclose(centres[1][0], 1.5, abs_tol=1e-12)


def test_project_copy_compares_without_pipe_parameters(tmp_path: Path):
    _setup(tmp_path)
    created = srv.create_case(
        name="pipe3d",
        project="laminar-pipe-flow-case2-3d",
        description="3D circular pipe", classification="public_demo")
    assert created["success"] is True
    case = tmp_path / "workspace" / "pipe3d"
    meta = json.loads((case / "vcfd.json").read_text(encoding="utf-8"))
    assert meta["parameters"] == {}
    assert meta["physics"]["geometry"] == "circular_pipe_3d"
    assert "template" not in meta
    _write_shuffled_hagen_field(case / "1000")

    compared = srv.compare_to_analytical(case_name="pipe3d", brief=False)
    assert compared["success"] is True
    data = compared["data"]
    assert data["geometry"] == "circular_pipe_3d"
    assert data["radius_m"] == 0.5
    assert data["diameter_m"] == 1.0
    assert data["re"] == 100.0
    assert data["u_bulk"] == 1.0
    assert data["u_centerline_analytical"] == 2.0
    assert data["max_rel_error"] < 1e-9
    assert data["u_max_rel_error"] < 1e-9
    assert data["mean_abs_error"] < 1e-9
    assert math.isclose(data["delta_p_analytical_pa"], 3.2)
    assert math.isclose(data["delta_p_sampled_pa"], 3.2, abs_tol=1e-9)
    assert math.isclose(data["dpdx_analytical_kinematic"], -0.32)
    assert math.isclose(data["dpdx_sampled_kinematic"], -0.32, abs_tol=1e-9)
    assert data["sample_x_min"] == 8.0
    assert data["sample_x_max"] == 9.0
    assert data["cell_centres_source"] == "C"
    assert data["pressure_average_weighted"] is False
    assert data["validating"] is False
    assert data["n_cells"] > data["n_cells_window"]
    assert "2 x mean" in compared["summary"]
    assert "non-validating" in compared["summary"]
    stored = json.loads((case / "validation.json").read_text(encoding="utf-8"))
    assert stored["data"]["points"]
    assert "points" not in data
    assert data["points_omitted"] == len(stored["data"]["points"])
    assert data["radial_bins"] == stored["data"]["radial_bins"]
    assert stored["data"]["validation_path"] in data["points_note"]
    assert "points_omitted" not in stored["data"]
    stored_scalars = {
        key: value for key, value in stored["data"].items() if key != "points"
    }
    client_scalars = {
        key: value
        for key, value in data.items()
        if key not in {"points_omitted", "points_note"}
    }
    assert stored_scalars == client_scalars
    assert stored["summary"] == compared["summary"]
    assert stored["success"] == compared["success"]
    assert compared["warnings"] == [*stored["warnings"], data["points_note"]]
    assert stored["data"]["geometry"] == "circular_pipe_3d"
    assert str(case / "validation.json") == data["validation_path"]

    upstream = srv.compare_to_analytical(
        case_name="pipe3d",
        sample_x_min=0.5,
        sample_x_max=1.6,
        brief=False,
    )
    assert upstream["success"] is True
    assert upstream["data"]["max_rel_error"] > 0.5
    one_side = srv.compare_to_analytical(case_name="pipe3d", sample_x_min=8.0)
    assert one_side["success"] is False
    assert (case / "validation.json").is_file()


def test_compare_brief_keeps_errors_and_stores_points(tmp_path: Path):
    _setup(tmp_path)
    assert srv.create_case(
        name="pipe3d",
        project="laminar-pipe-flow-case2-3d",
        classification="public_demo",
    )["success"]
    case = tmp_path / "workspace" / "pipe3d"
    _write_shuffled_hagen_field(case / "1000")
    compared = srv.compare_to_analytical(case_name="pipe3d")
    assert compared["success"] is True
    allowed = {
        "geometry",
        "time",
        "validating",
        "u_max_rel_error",
        "u_max_numerical",
        "u_centerline_analytical",
        "delta_p_rel_error",
        "delta_p_sampled_pa",
        "delta_p_analytical_pa",
        "sample_x_min",
        "sample_x_max",
        "reference",
        "dpdx_rel_error",
        "dpdx_sampled_pa_per_m",
        "dpdx_analytical_pa_per_m",
        "u_max_axis",
        "u_max_axis_x",
        "inlet_phi",
        "outlet_phi",
        "mass_balance_rel_error",
    }
    assert set(compared["data"]) <= allowed
    assert compared["data"]["time"] == "1000"
    assert compared["data"]["u_max_rel_error"] < 1e-9
    assert math.isclose(compared["data"]["delta_p_rel_error"], 0.0, abs_tol=1e-9)
    assert "points" not in compared["data"]
    assert "radial_bins" not in compared["data"]
    stored = json.loads((case / "validation.json").read_text(encoding="utf-8"))
    assert stored["data"]["points"]
    assert stored["data"]["radial_bins"]
    assert "per-cell" not in " ".join(compared["warnings"]).lower()


def test_circular_pipe_3d_response_omits_thousands_of_points(tmp_path: Path):
    _setup(tmp_path)
    assert srv.create_case(
        name="pipe3d",
        project="laminar-pipe-flow-case2-3d",
        classification="public_demo",
    )["success"]
    case = tmp_path / "workspace" / "pipe3d"
    n_window = 4000
    _write_dense_hagen_field(case / "1000", n_window=n_window)

    compared = srv.compare_to_analytical(case_name="pipe3d", brief=False)
    assert compared["success"] is True
    data = compared["data"]
    assert "points" not in data
    assert data["points_omitted"] == n_window
    assert len(data["radial_bins"]) == 10
    assert data["n_cells_window"] == n_window
    assert data["n_cells"] == n_window + 1
    assert compared["summary"]
    payload = json.dumps(compared).encode("utf-8")
    assert len(payload) < 20_000

    stored = json.loads((case / "validation.json").read_text(encoding="utf-8"))
    assert len(stored["data"]["points"]) == n_window
    assert stored["data"]["radial_bins"] == data["radial_bins"]
    assert "points_omitted" not in stored["data"]
    assert stored["data"]["validation_path"] in data["points_note"]
    assert stored["summary"] == compared["summary"]
    assert (case / "validation.json").stat().st_size > len(payload)
    summary_path = case / "validation_summary.json"
    assert summary_path.is_file()
    assert summary_path.stat().st_size < 20_000
    compact = json.loads(summary_path.read_text(encoding="utf-8"))
    assert compact["case"] == "pipe3d"
    assert compact["time"] == "1000"
    assert compact["geometry"] == "circular_pipe_3d"
    assert compact["reference"] == "window"
    assert compact["n_points"] == n_window
    assert compact["analytical_inputs"]["diameter_m"] == 1.0
    assert compact["analytical_inputs"]["radius_m"] == 0.5
    assert compact["analytical_inputs"]["length_m"] == 10
    assert compact["analytical_inputs"]["nu"] == 0.01
    assert compact["analytical_inputs"]["u_bulk"] == 1.0
    assert compact["analytical_inputs"]["re"] == 100.0
    assert compact["u_max"]["analytical"] == 2.0
    assert compact["u_max"]["sample_x_min"] == 8.0
    assert compact["u_max"]["sample_x_max"] == 9.0
    assert compact["profile_errors"]["rel_error_normalization"] == "centerline_velocity"
    assert compact["profile_errors"]["max_rel_error"] < 1e-9
    assert 1 <= len(compact["radial_profile"]) <= 50
    assert "points" not in compact
    assert stored["data"]["points"]
    for key in (
        "geometry",
        "re",
        "u_bulk",
        "u_centerline_analytical",
        "u_max_numerical",
        "u_max_rel_error",
        "max_abs_error",
        "mean_abs_error",
        "max_rel_error",
        "delta_p_sampled_pa",
        "delta_p_analytical_pa",
        "delta_p_rel_error",
        "dpdx_sampled_kinematic",
        "dpdx_analytical_kinematic",
        "sample_x_min",
        "sample_x_max",
        "n_cells",
        "n_cells_window",
        "cell_centres_source",
        "pressure_average_weighted",
        "density",
        "validating",
        "openfoam_mode",
        "laminar_ok",
        "validation_path",
    ):
        assert data[key] == stored["data"][key]


def test_yaml_window_and_missing_fields(tmp_path: Path):
    _setup(tmp_path)
    assert srv.create_case(
        name="pipe3d",
        project="laminar-pipe-flow-case2-3d",
        classification="public_demo",
    )["success"]
    case = tmp_path / "workspace" / "pipe3d"
    _write_shuffled_hagen_field(case / "1000")
    yaml_path = case / "case.yaml"
    yaml_path.write_text(
        yaml_path.read_text(encoding="utf-8") + "analytic:\n  sample_x_m: [0.5, 1.6]\n",
        encoding="utf-8",
    )
    windowed = srv.compare_to_analytical(case_name="pipe3d", brief=False)
    assert windowed["success"] is True
    assert windowed["data"]["sample_x_min"] == 0.5
    assert windowed["data"]["max_rel_error"] > 0.5

    centres = case / "1000" / "C"
    centres.unlink()
    missing = srv.compare_to_analytical(case_name="pipe3d")
    assert missing["success"] is False
    assert "Cell centres" in missing["summary"]
    stored = json.loads((case / "validation.json").read_text(encoding="utf-8"))
    assert stored["success"] is False

    _write_shuffled_hagen_field(case / "1000")
    (case / "1000" / "U").write_text("internalField banana;\n", encoding="utf-8")
    unreadable = srv.compare_to_analytical(case_name="pipe3d")
    assert unreadable["success"] is False
    assert "Could not read solved fields" in unreadable["summary"]

    (case / "1000" / "U").unlink()
    absent = srv.compare_to_analytical(case_name="pipe3d")
    assert absent["success"] is False
    assert "Velocity field U is missing" in absent["summary"]


def test_set_pipe_parameters_refuses_ogrid(tmp_path: Path):
    _setup(tmp_path)
    assert srv.create_case(
        name="pipe3d",
        project="laminar-pipe-flow-case2-3d",
        classification="public_demo",
    )["success"]
    block = tmp_path / "workspace" / "pipe3d" / "system" / "blockMeshDict"
    original = block.read_bytes()
    refused = srv.set_pipe_parameters(case_name="pipe3d", radius=0.02)
    assert refused["success"] is False
    assert "3d circular pipe" in refused["summary"].lower()
    assert block.read_bytes() == original


def test_unknown_geometry_fails(tmp_path: Path):
    _setup(tmp_path)
    case = tmp_path / "workspace" / "odd"
    case.mkdir()
    (case / "case.yaml").write_text("geometry: horseshoe\n", encoding="utf-8")
    (case / "vcfd.json").write_text("{}\n", encoding="utf-8")
    refused = srv.compare_to_analytical(case_name="odd")
    assert refused["success"] is False
    assert "not supported" in refused["summary"]
    assert "horseshoe" in refused["summary"]


def test_vcfd_json_geometry_dispatches(tmp_path: Path):
    _setup(tmp_path)
    case = tmp_path / "workspace" / "jsonpipe"
    case.mkdir()
    (case / "case.yaml").write_text(
        "dimensions:\n"
        "  radius_m: 0.5\n"
        "  length_m: 10\n"
        "nu: 0.01\n"
        "U_in_m_s: 1.0\n",
        encoding="utf-8",
    )
    (case / "vcfd.json").write_text(
        json.dumps({"parameters": {}, "physics": {"geometry": "circular_pipe_3d"}}),
        encoding="utf-8",
    )
    _write_shuffled_hagen_field(case / "1000")
    compared = srv.compare_to_analytical(case_name="jsonpipe")
    assert compared["success"] is True
    assert compared["data"]["geometry"] == "circular_pipe_3d"
    assert compared["data"]["u_max_rel_error"] < 1e-9


def test_volume_weighted_station_pressure(tmp_path: Path):
    case = tmp_path / "weighted"
    poly = case / "constant" / "polyMesh"
    points: list[tuple[float, float, float]] = []
    faces: list[list[int]] = []
    owner: list[int] = []
    _add_hex(points, faces, owner, origin=(8.0, -0.02, -0.02), size=(0.2, 0.04, 0.04), cell=0)
    _add_hex(points, faces, owner, origin=(8.0, 0.04, -0.02), size=(0.2, 0.10, 0.04), cell=1)
    _add_hex(points, faces, owner, origin=(8.8, -0.02, -0.02), size=(0.2, 0.04, 0.04), cell=2)
    _dump_mesh(poly, points, faces, owner, [])
    time_dir = case / "1000"
    time_dir.mkdir(parents=True)
    _write_vector_field(time_dir / "U", [(1.0, 0.0, 0.0)] * 3, dimensions="[0 1 -1 0 0 0 0]")
    _write_scalar_field(time_dir / "p", [1.0, 5.0, 0.0])
    sample = sample_pipe_3d(
        case,
        radius=0.5,
        sample_x_min=8.0,
        sample_x_max=9.0,
        time_name="1000",
    )
    assert sample["cell_centres_source"] == "polyMesh"
    assert sample["pressure_average_weighted"] is True
    expected = (1.0 * 0.00032 + 5.0 * 0.0008) / 0.00112
    assert math.isclose(sample["p_first"], expected, rel_tol=1e-9)
    assert math.isclose(sample["p_last"], 0.0, abs_tol=1e-12)


def _write_dense_hagen_field(time_dir: Path, *, n_window: int) -> None:
    """Exact Hagen–Poiseuille cells on two stations, plus one cell outside."""
    if n_window < 20 or n_window % 20 != 0:
        raise ValueError("n_window must be a positive multiple of 20.")
    radius = 0.5
    per_bin_per_station = n_window // 20
    rows: list[tuple[tuple[float, float, float], float, float]] = []
    for x_value in (8.2, 8.8):
        for bin_index in range(10):
            radial = (bin_index + 0.5) * (radius / 10.0)
            speed = axial_velocity_at(radial, radius)
            pressure = 0.32 * (10.0 - x_value)
            centre = (x_value, radial, 0.0)
            rows.extend((centre, speed, pressure) for _ in range(per_bin_per_station))
    rows.append(((1.0, 0.0, 0.0), 0.0, 99.0))
    time_dir.mkdir(parents=True, exist_ok=True)
    _write_vector_field(
        time_dir / "C",
        [row[0] for row in rows],
        dimensions="[0 1 0 0 0 0 0]",
    )
    _write_vector_field(
        time_dir / "U",
        [(row[1], 0.0, 0.0) for row in rows],
        dimensions="[0 1 -1 0 0 0 0]",
    )
    _write_scalar_field(time_dir / "p", [row[2] for row in rows])


def _write_shuffled_hagen_field(time_dir: Path) -> None:
    """Exact Hagen–Poiseuille samples, plus two cells outside the default window."""
    radius = 0.5
    rows: list[tuple[tuple[float, float, float], float, float]] = []
    for x_value in (8.2, 8.8):
        for radial, y_value, z_value in (
            (0.0, 0.0, 0.0),
            (0.1, 0.1, 0.0),
            (0.25, 0.0, 0.25),
            (0.4, -0.4, 0.0),
        ):
            speed = axial_velocity_at(radial, radius)
            rows.append(((x_value, y_value, z_value), speed, 0.32 * (10.0 - x_value)))
    rows.append(((1.0, 0.0, 0.0), 0.0, 99.0))
    rows.append(((1.5, 0.0, 0.0), 0.0, 99.0))
    order = list(range(len(rows)))
    random.Random(1).shuffle(order)
    rows = [rows[index] for index in order]
    time_dir.mkdir(parents=True, exist_ok=True)
    _write_vector_field(
        time_dir / "C",
        [row[0] for row in rows],
        dimensions="[0 1 0 0 0 0 0]",
    )
    _write_vector_field(
        time_dir / "U",
        [(row[1], 0.0, 0.0) for row in rows],
        dimensions="[0 1 -1 0 0 0 0]",
    )
    _write_scalar_field(time_dir / "p", [row[2] for row in rows])


def axial_velocity_at(radial: float, radius: float) -> float:
    return 2.0 * (1.0 - (radial / radius) ** 2)


def _write_vector_field(
    path: Path,
    values: list[tuple[float, float, float]],
    *,
    dimensions: str,
) -> None:
    body = "\n".join(f"({x} {y} {z})" for x, y, z in values)
    path.write_text(
        _foam("volVectorField", path.name)
        + f"dimensions      {dimensions};\n\n"
        + f"internalField   nonuniform List<vector>\n{len(values)}\n(\n{body}\n)\n;\n",
        encoding="utf-8",
    )


def _write_scalar_field(path: Path, values: list[float]) -> None:
    body = "\n".join(str(value) for value in values)
    path.write_text(
        _foam("volScalarField", path.name)
        + "dimensions      [0 2 -2 0 0 0 0];\n\n"
        + f"internalField   nonuniform List<scalar>\n{len(values)}\n(\n{body}\n)\n;\n",
        encoding="utf-8",
    )


def _foam(class_name: str, obj: str) -> str:
    return (
        "FoamFile\n{\n    version     2.0;\n    format      ascii;\n"
        f"    class       {class_name};\n    object      {obj};\n}}\n\n"
    )


def _write_hex(
    poly: Path,
    *,
    origin: tuple[float, float, float],
    size: tuple[float, float, float],
) -> None:
    points: list[tuple[float, float, float]] = []
    faces: list[list[int]] = []
    owner: list[int] = []
    _add_hex(points, faces, owner, origin=origin, size=size, cell=0)
    _dump_mesh(poly, points, faces, owner, [])


def _add_hex(
    points: list[tuple[float, float, float]],
    faces: list[list[int]],
    owner: list[int],
    *,
    origin: tuple[float, float, float],
    size: tuple[float, float, float],
    cell: int,
) -> None:
    x0, y0, z0 = origin
    dx, dy, dz = size
    corners = [
        (x0, y0, z0),
        (x0 + dx, y0, z0),
        (x0 + dx, y0 + dy, z0),
        (x0, y0 + dy, z0),
        (x0, y0, z0 + dz),
        (x0 + dx, y0, z0 + dz),
        (x0 + dx, y0 + dy, z0 + dz),
        (x0, y0 + dy, z0 + dz),
    ]
    local = [
        (0, 3, 2, 1),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (3, 7, 6, 2),
        (0, 4, 7, 3),
        (1, 2, 6, 5),
    ]
    base = len(points)
    points.extend(corners)
    for face in local:
        faces.append([base + index for index in face])
        owner.append(cell)


def _write_two_hexes_along_x(poly: Path) -> None:
    points = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (1.0, 1.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
        (1.0, 0.0, 1.0),
        (1.0, 1.0, 1.0),
        (0.0, 1.0, 1.0),
        (2.0, 0.0, 0.0),
        (2.0, 1.0, 0.0),
        (2.0, 0.0, 1.0),
        (2.0, 1.0, 1.0),
    ]
    # Internal face first, normal from cell 0 into cell 1.
    faces = [
        [1, 2, 6, 5],
        [0, 3, 2, 1],
        [4, 5, 6, 7],
        [0, 1, 5, 4],
        [3, 7, 6, 2],
        [0, 4, 7, 3],
        [1, 2, 9, 8],
        [5, 10, 11, 6],
        [1, 8, 10, 5],
        [2, 6, 11, 9],
        [8, 9, 11, 10],
    ]
    owner = [0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1]
    neighbour = [1]
    _dump_mesh(poly, points, faces, owner, neighbour)


def _dump_mesh(
    poly: Path,
    points: list[tuple[float, float, float]],
    faces: list[list[int]],
    owner: list[int],
    neighbour: list[int],
) -> None:
    poly.mkdir(parents=True, exist_ok=True)
    point_body = "\n".join(f"({x} {y} {z})" for x, y, z in points)
    (poly / "points").write_text(
        _foam("vectorField", "points") + f"{len(points)}\n(\n{point_body}\n)\n",
        encoding="utf-8",
    )
    face_body = "\n".join(
        f"{len(face)}(" + " ".join(str(index) for index in face) + ")" for face in faces
    )
    (poly / "faces").write_text(
        _foam("faceList", "faces") + f"{len(faces)}\n(\n{face_body}\n)\n",
        encoding="utf-8",
    )
    (poly / "owner").write_text(
        _foam("labelList", "owner")
        + f"{len(owner)}\n(\n" + "\n".join(str(label) for label in owner) + "\n)\n",
        encoding="utf-8",
    )
    neighbour_body = "\n".join(str(label) for label in neighbour)
    (poly / "neighbour").write_text(
        _foam("labelList", "neighbour") + f"{len(neighbour)}\n(\n{neighbour_body}\n)\n",
        encoding="utf-8",
    )


