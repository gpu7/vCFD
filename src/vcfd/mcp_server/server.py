"""vCFD FastMCP server — OpenFOAM tools for Grok Voice / Grok Build."""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

from fastmcp import FastMCP

from vcfd.aero.adapt import adapt_case, summary_for
from vcfd.aero.adapt import validate_setup as check_aero_setup
from vcfd.analytics.poiseuille import (
    PipeParams,
    compare_pressure_drop,
    compare_velocity_profile,
    pressure_drop,
)
from vcfd.archive import archive_case_results as write_archive_case_results
from vcfd.cad.generate import generate_cad_geometry as write_cad_geometry
from vcfd.cad.gmsh_mesh import DEFAULT_SCALE_FACTOR, generate_gmsh_mesh
from vcfd.cad.params import (
    DEFAULT_ANGULAR_DEFLECTION_DEG,
    DEFAULT_LENGTH_M,
    DEFAULT_LINEAR_DEFLECTION_MM,
    DEFAULT_RADIUS_M,
)
from vcfd.case_access import (
    classify_working_case,
    destination_for_new_case,
    list_working_cases,
    mapping_for_case,
    mapping_for_client,
    repo_root_for,
    resolve_working_case,
    s3_bucket_for_case,
    settings_for_client_run,
)
from vcfd.classification import ClassificationError
from vcfd.client_s3 import apply_client_inputs as write_apply_client_inputs
from vcfd.client_s3 import archive_client_results as write_archive_client_results
from vcfd.client_s3 import fetch_client_inputs as write_fetch_client_inputs
from vcfd.client_s3 import upload_client_inputs as write_upload_client_inputs
from vcfd.clients import ClientConfigError
from vcfd.config import OpenFOAMMode, Settings, clamp_job_timeout, get_settings
from vcfd.gpu_run import stage_case, status_for_run, upload_run
from vcfd.gpu_run import summary_for as gpu_summary
from vcfd.mcp_server import cases as case_ops
from vcfd.mcp_server.case_spec import (
    case_geometry,
    is_circular_pipe_3d,
    is_planar_channel,
    read_case_spec,
    resolve_solver_name,
)
from vcfd.mcp_server.curle import read_curle_observers
from vcfd.mcp_server.field_sample import sample_pipe_results
from vcfd.mcp_server.foam_runner import FoamRunner
from vcfd.mcp_server.gmsh_boundary import set_walls_patch_type_wall
from vcfd.mcp_server.jobs import JobManager
from vcfd.mcp_server.operations import OperationManager, OperationState
from vcfd.mcp_server.parallel import (
    parallel_commands_run,
    validate_num_procs,
    write_decompose_par_dict,
)
from vcfd.mcp_server.pipe3d_compare import compare_circular_pipe_3d
from vcfd.mcp_server.pipe_params import set_pipe_parameters as apply_pipe_params
from vcfd.mcp_server.planar_compare import compare_planar_channel
from vcfd.mcp_server.remote_gpu import (
    build_plan,
    clear_pull_marker,
    is_mock_mode,
    job_meta_for_plan,
    mock_gpu_script,
    prepare_local_case_for_gpu,
    preview_data,
    preview_summary,
    probe_remote_progress,
    pull_marker_matches,
    pull_remote_gpu_results,
    real_gpu_command,
    resolve_solver_backend,
    target_from_settings,
    validate_backend,
    write_pull_marker,
)
from vcfd.mcp_server.responses import fail, ok
from vcfd.mcp_server.snappy import (
    fit_pipe_cad_background,
    fit_pipe_cad_background_from_case,
    has_snappy_hex_mesh,
    mesh_commands,
    resolve_mesher,
)
from vcfd.paraview_render import paraview_capture as write_paraview_capture
from vcfd.paraview_render import validate_preset
from vcfd.postprocess import build_run_artifacts as write_run_artifacts
from vcfd.postprocess import mass_balance_for_case
from vcfd.validation_summary import write_validation_summary
from vcfd.visualize import visualize_case as write_visualize_case

mcp = FastMCP(
    name="vCFD",
    instructions=(
        "vCFD controls OpenFOAM CFD cases. Prefer high-level tools "
        "(create_case with template hagen_poiseuille, set_pipe_parameters, "
        "generate_mesh, start_solver, get_job_status, summarize_results, "
        "compare_to_analytical, export_for_paraview, visualize_case, "
        "paraview_capture, build_run_artifacts, archive_case_results). "
        "Committed projects are listed with list_projects and copied with "
        "create_case(project=the name). "
        "Long runs return job_id; poll with get_job_status. "
        "Slow tools return an operation_id; poll with get_operation_status. "
        "cylinder_aeroacoustic is a coarse 2D circular cylinder with Curle "
        "observers, not FW-H. "
        "For a different speed, size, tandem spacing, observer distance, or "
        "coarse/fine mesh, call create_adapted_case, then validate_setup. "
        "To price a separate GPU worker, call stage_gpu_run. That does not "
        "start an instance and does not change the voice host. Poll with "
        "get_gpu_run_status. "
        "Call describe_openfoam_runtime before claiming a GPU or a different image. "
        "Always confirm before delete_case or clean_case with confirm=true. "
        "archive_case_results defaults to confirm=false and returns a preview. "
        "confirm=true writes a compact results bundle; open_pr=true then opens a PR. "
        "deliverables=true also writes HANDOFF.md and REPORT.pdf. "
        "Client inputs and results use upload_client_inputs, fetch_client_inputs, "
        "apply_client_inputs, and archive_client_results. Those stay on the "
        "client's mapped S3 bucket and never call git or gh. "
        "visualize_case writes a ParaView script under figures/. mode='gui' opens "
        "the interactive window; mode='batch' writes a PNG, and a CSV when "
        "plot_over_line is requested. "
        "paraview_capture preset='deliverables' writes velocity_slice.png, "
        "pressure_slice.png, and mesh_overview.png under renders/. "
        "start_solver defaults to backend='auto': Nvidia GPU on an already-running "
        "openfoam-gpu host when that host is configured and reachable, otherwise "
        "local CPU. Explicit backend='gpu' still needs confirm=true. It never "
        "starts EC2. "
        "For a 3D CAD pipe, create_case with template pipe_cad_3d, then "
        "generate_cad_geometry. That writes FCStd, STEP, and meter-scaled "
        "inlet/outlet/walls STLs. generate_mesh then runs blockMesh, "
        "surfaceFeatureExtract, and snappyHexMesh. Pass mesher='gmsh' to "
        "mesh the STEP file with Gmsh and gmshToFoam instead."
    ),
)

_settings: Settings | None = None
_jobs: JobManager | None = None
_ops: OperationManager | None = None
_runner: FoamRunner | None = None
_auth_middleware_installed = False


def _init(settings: Settings | None = None) -> Settings:
    global _settings, _jobs, _ops, _runner, _auth_middleware_installed
    _settings = settings or get_settings()
    _settings.ensure_dirs()
    _jobs = JobManager(_settings.jobs_root, max_concurrent=_settings.max_concurrent_jobs)
    _ops = OperationManager(_settings.jobs_root.parent / "operations")
    _runner = FoamRunner(_settings)
    if not _auth_middleware_installed and _settings.auth_token:
        from vcfd.mcp_server.auth import BearerTokenMiddleware

        mcp.add_middleware(BearerTokenMiddleware(_settings.auth_token))
        _auth_middleware_installed = True
    return _settings


def _existing_case(case_name: str) -> Path:
    return resolve_working_case(_s(), case_name, must_exist=True)


MOCK_PUBLIC_WARNING = (
    "OpenFOAM mode is mock, so this public demo used placeholder mesh or "
    "solver output. Set VCFD_OPENFOAM_MODE to docker or native for a real run."
)


def _mock_public_warnings(
    case_dir: Path | None = None,
    meta: dict[str, Any] | None = None,
) -> list[str]:
    """Warn when mock mode is used on a public-demo or named-project case."""
    if _s().openfoam_mode != OpenFOAMMode.MOCK:
        return []
    payload = meta if meta is not None else (case_ops.read_meta(case_dir) if case_dir else {})
    project = payload.get("project")
    classification = payload.get("classification")
    if classification == "public_demo" or (isinstance(project, str) and project.strip()):
        return [MOCK_PUBLIC_WARNING]
    return []


def _s() -> Settings:
    if _settings is None:
        return _init()
    return _settings


def _j() -> JobManager:
    if _jobs is None:
        _init()
    assert _jobs is not None
    return _jobs


def _r() -> FoamRunner:
    if _runner is None:
        _init()
    assert _runner is not None
    return _runner


def _o() -> OperationManager:
    if _ops is None:
        _init()
    assert _ops is not None
    return _ops


def _operation_started(rec: Any, *, reused: bool) -> dict[str, Any]:
    verb = "already running" if reused else "started"
    summary = (
        f"{rec.kind} {verb} as operation {rec.operation_id}. "
        f"State {rec.state.value}, step {rec.step}. "
        "Poll get_operation_status."
    )
    data = rec.to_dict(include_result=False)
    data["reused"] = reused
    return ok(summary, data=data)


def _defer(
    *,
    kind: str,
    key: str,
    step: str,
    work: Any,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    rec, started = _o().start(kind=kind, key=key, work=work, step=step, meta=meta)
    return _operation_started(rec, reused=not started)


# ---------------------------------------------------------------------------
# Case management
# ---------------------------------------------------------------------------


@mcp.tool
def list_templates() -> dict[str, Any]:
    """List available OpenFOAM case templates (e.g. hagen_poiseuille)."""
    templates = case_ops.list_templates(_s().templates_root)
    return ok(
        f"Available templates: {', '.join(templates) if templates else 'none'}."
        if templates
        else "No templates installed.",
        data={"templates": templates},
    )


@mcp.tool
def list_projects() -> dict[str, Any]:
    """List committed projects under cases/projects. These are not workspace runs."""
    items = case_ops.list_projects(_s().projects_root)
    if not items:
        return ok(
            "No committed projects. Add a directory under cases/projects.",
            data={"projects": []},
        )
    parts = []
    for item in items:
        detail = ", ".join(bit for bit in (item.get("geometry"), item.get("application")) if bit)
        parts.append(f"{item['name']} ({detail})" if detail else item["name"])
    return ok(
        f"Found {len(items)} project(s): {', '.join(parts)}.",
        data={"projects": items},
    )


@mcp.tool
def list_cases() -> dict[str, Any]:
    """List CFD cases in the workspace with mesh and time status."""
    items = [case_ops.case_status(path) for path in list_working_cases(_s())]
    if not items:
        return ok("There are no cases yet. Create one with create_case.", data={"cases": []})
    names = ", ".join(c["name"] for c in items)
    return ok(f"Found {len(items)} case(s): {names}.", data={"cases": items})


@mcp.tool
def create_case(
    name: str,
    template: str = "hagen_poiseuille",
    description: str = "",
    project: str | None = None,
    classification: str | None = None,
    client_id: str | None = None,
) -> dict[str, Any]:
    """Create a workspace case from a template or a committed project.

    Args:
        name: Case directory name (letters, digits, ._-).
        template: Template name (default: hagen_poiseuille laminar pipe).
        description: Optional human description.
        project: Name under cases/projects. When set, dictionaries are copied
            as stored and template is not used.
        classification: Required. public_demo or private_client. New cases
            fail closed when this is omitted. Client work must pass
            private_client.
        client_id: Required for private_client. Looked up in the local
            clients config outside the repository.
    """
    if project is not None and project.strip():
        return _create_from_project(
            name,
            project.strip(),
            template,
            description,
            classification=classification,
            client_id=client_id,
        )
    try:
        fields_root = _creation_root(
            name,
            classification=classification,
            client_id=client_id,
            template=template,
            project=None,
        )
        path = case_ops.create_case_from_template(
            fields_root,
            _s().templates_root,
            name,
            template,
            description=description,
        )
        case_ops.apply_creation_classification(
            path,
            _s(),
            requested=classification,
            client_id=client_id,
            template=template,
            project=None,
        )
    except (
        FileExistsError,
        FileNotFoundError,
        ValueError,
        ClassificationError,
        ClientConfigError,
    ) as exc:
        return fail(str(exc))
    if template == "cylinder_aeroacoustic":
        summary = (
            f"Created case '{name}' from template '{template}'. "
            "Next: generate_mesh, check_mesh, then start_solver. "
            "The default end time is 0.2 seconds, so the 3600 second job limit is enough. "
            "summarize_results reads the Curle pressures."
        )
    elif template == "tandem_cylinders":
        summary = (
            f"Created case '{name}' from template '{template}'. "
            "Next: generate_mesh, check_mesh, then start_solver. "
            "Two cylinders, center spacing 0.4 m. "
            "The default end time is 0.2 seconds, so the 3600 second job limit is enough. "
            "summarize_results reads the Curle pressures."
        )
    elif template == "side_mirror":
        summary = (
            f"Created case '{name}' from template '{template}'. "
            "Next: generate_mesh, check_mesh, then start_solver. "
            "Semicircular housing on a plate, diameter 0.1 m. "
            "The default end time is 0.2 seconds, so the 3600 second job limit is enough. "
            "summarize_results reads the Curle pressures."
        )
    elif template == "pipe_cad_3d":
        summary = (
            f"Created case '{name}' from template '{template}'. "
            "Next: generate_cad_geometry, then generate_mesh, check_mesh, and start_solver. "
            "Default CAD pipe is radius 0.5 m, length 10 m, laminar Re 100."
        )
    else:
        summary = (
            f"Created case '{name}' from template '{template}'. "
            "Ready for parameter setup and meshing."
        )
    meta = case_ops.read_meta(path)
    return ok(
        summary,
        data={
            "name": name,
            "path": str(path),
            "template": template,
            "classification": meta.get("classification"),
            "approved_public": meta.get("approved_public"),
        },
        warnings=_mock_public_warnings(path, meta),
    )


def _creation_root(
    name: str,
    *,
    classification: str | None,
    client_id: str | None,
    template: str | None,
    project: str | None,
) -> Path:
    from vcfd.case_access import public_demos_for
    from vcfd.classification import choose_creation_classification

    fields = choose_creation_classification(
        requested=classification,
        client_id=client_id,
        template=template,
        project=project,
        demos=public_demos_for(_s()),
    )
    dest = destination_for_new_case(
        _s(),
        name,
        classification=str(fields["classification"]),
        client_id=fields.get("client_id") if isinstance(fields.get("client_id"), str) else None,
    )
    return dest.parent


def _create_from_project(
    name: str,
    project: str,
    template: str,
    description: str,
    classification: str | None = None,
    client_id: str | None = None,
) -> dict[str, Any]:
    try:
        case_ops._resolve_project_dir(_s().projects_root, project)
        dest_root = _creation_root(
            name,
            classification=classification,
            client_id=client_id,
            template=None,
            project=project,
        )
        path, warnings = case_ops.create_case_from_project(
            dest_root,
            _s().projects_root,
            name,
            project,
            description=description,
        )
        case_ops.apply_creation_classification(
            path,
            _s(),
            requested=classification,
            client_id=client_id,
            template=None,
            project=project,
        )
    except (
        FileExistsError,
        FileNotFoundError,
        ValueError,
        ClassificationError,
        ClientConfigError,
    ) as exc:
        return fail(str(exc))
    meta = case_ops.read_meta(path)
    solver_name = meta.get("solver") or "simpleFoam"
    if template != "hagen_poiseuille":
        warnings.append(f"Template '{template}' was not used because project '{project}' was set.")
    warnings.extend(_mock_public_warnings(path))
    summary = (
        f"Created case '{name}' from project '{project}'. "
        f"Solver is {solver_name}. "
        "Next: generate_mesh, check_mesh, then start_solver. "
        "Dictionaries were copied as stored. modifyMesh is not run."
    )
    return ok(
        summary,
        data={
            "name": name,
            "path": str(path),
            "project": project,
            "solver": solver_name,
            "classification": case_ops.read_meta(path).get("classification"),
            "approved_public": case_ops.read_meta(path).get("approved_public"),
        },
        warnings=warnings,
    )


@mcp.tool
def create_adapted_case(
    name: str,
    template: str,
    freestream_velocity: float | None = None,
    diameter: float | None = None,
    spacing: float | None = None,
    spacing_over_diameter: float | None = None,
    observer_distance_diameters: float | None = None,
    end_time: float | None = None,
    delta_t: float | None = None,
    mesh_density: str | None = None,
    reynolds_number: float | None = None,
    description: str = "",
    classification: str | None = None,
    client_id: str | None = None,
) -> dict[str, Any]:
    """Create an aeroacoustic case and apply parameter overrides.

    Templates: cylinder_aeroacoustic, tandem_cylinders, side_mirror.
    Omitted numbers keep the template value. Reynolds number stays at the
    template value unless reynolds_number is set, and viscosity changes so
    that U * D / nu matches that Reynolds number. spacing is meters and is
    only for tandem_cylinders. mesh_density is coarse or fine.
    """
    overrides = {
        key: value
        for key, value in {
            "freestream_velocity": freestream_velocity,
            "diameter": diameter,
            "spacing": spacing,
            "spacing_over_diameter": spacing_over_diameter,
            "observer_distance_diameters": observer_distance_diameters,
            "end_time": end_time,
            "delta_t": delta_t,
            "mesh_density": mesh_density,
            "reynolds_number": reynolds_number,
        }.items()
        if value is not None
    }
    try:
        dest_root = _creation_root(
            name,
            classification=classification,
            client_id=client_id,
            template=template,
            project=None,
        )
        path, params, warnings = adapt_case(
            dest_root,
            _s().templates_root,
            name,
            template,
            overrides=overrides,
            description=description,
        )
        case_ops.apply_creation_classification(
            path,
            _s(),
            requested=classification,
            client_id=client_id,
            template=template,
            project=None,
        )
    except (
        FileExistsError,
        FileNotFoundError,
        ValueError,
        ClassificationError,
        ClientConfigError,
    ) as exc:
        return fail(str(exc))
    meta = case_ops.read_meta(path)
    return ok(
        summary_for(params, warnings),
        data={
            "name": name,
            "path": str(path),
            "template": template,
            "parameters": params,
            "classification": meta.get("classification"),
            "approved_public": meta.get("approved_public"),
        },
        warnings=warnings,
    )


@mcp.tool
def describe_case(case_name: str) -> dict[str, Any]:
    """Describe a case: template, mesh status, parameters, latest time, solver."""
    try:
        path = _existing_case(case_name)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))
    status = case_ops.case_status(path)
    meshed = "meshed" if status["meshed"] else "not meshed yet"
    latest = status["latest_time"] or "no results"
    params = status.get("parameters") or {}
    if status.get("project"):
        origin = f"Project: {status['project']}."
    else:
        origin = f"Template: {status.get('template')}."
    summary = (
        f"Case '{case_name}' is {meshed}. Latest time: {latest}. "
        f"{origin} Solver: {status.get('solver')}."
    )
    if params:
        summary += (
            f" Pipe radius {params.get('radius')} m, length {params.get('length')} m, "
            f"bulk velocity {params.get('bulk_velocity')} m/s."
        )
    return ok(summary, data=status)


@mcp.tool
def delete_case(case_name: str, confirm: bool = False) -> dict[str, Any]:
    """Permanently delete a case directory. Requires confirm=true."""
    if not confirm:
        return fail(
            f"Refusing to delete '{case_name}' without confirm=true. "
            "Call again with confirm=true if you are sure."
        )
    try:
        path = _existing_case(case_name)
        case_ops.delete_case(path.parent, case_name)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))
    return ok(f"Deleted case '{case_name}'.", data={"name": case_name})


@mcp.tool
def clean_case(case_name: str, confirm: bool = False) -> dict[str, Any]:
    """Remove time directories and post-processing output; keep 0/, constant/, system/.

    Requires confirm=true.
    """
    if not confirm:
        return fail(f"Refusing to clean '{case_name}' without confirm=true.")
    try:
        path = _existing_case(case_name)
        removed = case_ops.clean_case(path)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))
    return ok(
        f"Cleaned case '{case_name}'. "
        f"Removed: {', '.join(removed) if removed else 'nothing extra'}.",
        data={"removed": removed},
    )


# ---------------------------------------------------------------------------
# Pre-processing
# ---------------------------------------------------------------------------


def _generate_cad_geometry_now(
    case_name: str,
    shape: str = "pipe",
    radius_m: float = DEFAULT_RADIUS_M,
    length_m: float = DEFAULT_LENGTH_M,
    geometry_name: str | None = None,
    linear_deflection_mm: float = DEFAULT_LINEAR_DEFLECTION_MM,
    angular_deflection_deg: float = DEFAULT_ANGULAR_DEFLECTION_DEG,
) -> dict[str, Any]:
    """Generate CAD and named meter-scaled STL patches for a case.

    Default shape is a 3D circular pipe: radius 0.5 m, length 10 m, axis +X
    from x=0 to x=length_m. Writes cad/<name>.FCStd, cad/<name>.step, and
    constant/triSurface/{inlet,outlet,walls}.stl. FreeCAD works in millimetres;
    STL vertices are scaled to metres once. Mock OpenFOAM mode writes
    placeholder files and sets mock true. The case must already exist.
    """
    try:
        path = _existing_case(case_name)
        data = write_cad_geometry(
            path,
            _s(),
            shape=shape,
            radius_m=radius_m,
            length_m=length_m,
            geometry_name=geometry_name,
            linear_deflection_mm=linear_deflection_mm,
            angular_deflection_deg=angular_deflection_deg,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        return fail(str(exc))
    fitted = None
    try:
        fitted = fit_pipe_cad_background(
            path,
            radius_m=float(data.get("radius_m", radius_m)),
            length_m=float(data.get("length_m", length_m)),
        )
    except (OSError, ValueError) as exc:
        return fail(str(exc))
    if fitted:
        data["mesh_fit"] = fitted
    mock = bool(data.get("mock"))
    patches = ", ".join(data.get("patches") or [])
    summary = (
        f"Generated {data.get('shape', shape)} CAD for case '{case_name}'. "
        f"Radius {data.get('radius_m')} m, length {data.get('length_m')} m, axis +X. "
        f"Wrote named STL patches {patches} in metres."
    )
    warnings: list[str] = []
    if fitted:
        summary += " Updated the snappyHexMesh background box and locationInMesh for this pipe."
    if mock:
        summary += " Mock mode wrote placeholder CAD and STL files; FreeCAD was not run."
        warnings.append(
            "Mock CAD is a placeholder. It is not a FreeCAD solid and is not mesh-ready evidence."
        )
    if has_snappy_hex_mesh(path):
        summary += " Next: generate_mesh to run blockMesh and snappyHexMesh."
    return ok(summary, data=data, warnings=warnings)


@mcp.tool
def generate_cad_geometry(
    case_name: str,
    shape: str = "pipe",
    radius_m: float = DEFAULT_RADIUS_M,
    length_m: float = DEFAULT_LENGTH_M,
    geometry_name: str | None = None,
    linear_deflection_mm: float = DEFAULT_LINEAR_DEFLECTION_MM,
    angular_deflection_deg: float = DEFAULT_ANGULAR_DEFLECTION_DEG,
) -> dict[str, Any]:
    """Generate CAD and named meter-scaled STL patches for a case.

    Default shape is a 3D circular pipe: radius 0.5 m, length 10 m, axis +X
    from x=0 to x=length_m. Writes cad/<name>.FCStd, cad/<name>.step, and
    constant/triSurface/{inlet,outlet,walls}.stl. FreeCAD works in millimetres;
    STL vertices are scaled to metres once. Mock OpenFOAM mode writes
    placeholder files and sets mock true. The case must already exist.
    Slow CAD runs return an operation_id; poll get_operation_status.
    """
    try:
        _existing_case(case_name)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))

    def work(progress: Any) -> dict[str, Any]:
        progress("generating CAD")
        return _generate_cad_geometry_now(
            case_name,
            shape=shape,
            radius_m=radius_m,
            length_m=length_m,
            geometry_name=geometry_name,
            linear_deflection_mm=linear_deflection_mm,
            angular_deflection_deg=angular_deflection_deg,
        )

    return _defer(
        kind="generate_cad_geometry",
        key=f"cad:{case_name}:{shape}:{geometry_name or case_name}",
        step="generating CAD",
        work=work,
        meta={"case_name": case_name, "shape": shape},
    )


@mcp.tool
def set_pipe_parameters(
    case_name: str,
    radius: float | None = None,
    length: float | None = None,
    viscosity: float | None = None,
    density: float | None = None,
    bulk_velocity: float | None = None,
    n_axial: int | None = None,
    n_radial: int | None = None,
    wedge_half_angle_deg: float | None = None,
) -> dict[str, Any]:
    """Set Hagen–Poiseuille circular pipe geometry (axisymmetric wedge), fluid, mesh.

    Units: meters, Pa·s (dynamic viscosity), kg/m³, m/s.
    Geometry is a true circular pipe extruded as a thin wedge about the axis.
    Refuses a planar channel and a 3D circular O-grid so those meshes stay
    as stored in the project.
    """
    try:
        path = _existing_case(case_name)
        data = apply_pipe_params(
            path,
            radius=radius,
            length=length,
            viscosity=viscosity,
            density=density,
            bulk_velocity=bulk_velocity,
            n_axial=n_axial,
            n_radial=n_radial,
            wedge_half_angle_deg=wedge_half_angle_deg,
        )
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))
    re = data["reynolds_number"]
    laminar = "laminar" if data["laminar_ok"] else "possibly transitional/turbulent"
    p = data["parameters"]
    return ok(
        f"Updated circular pipe parameters for '{case_name}' (axisymmetric wedge). "
        f"Radius {p['radius']} m, length {p['length']} m, bulk velocity {p['bulk_velocity']} m/s, "
        f"Re ≈ {re:.1f} ({laminar}). Remesh before solving.",
        data=data,
        warnings=[] if data["laminar_ok"] else ["Reynolds number is high for laminar assumption."],
    )


def _relative_case_path(case_dir: Path, path: Path) -> str:
    return str(path.resolve().relative_to(case_dir.resolve()))


def _generate_gmsh_mesh_for_case(
    case_name: str,
    path: Path,
    *,
    mesh_size_m: float | None,
    mesh_size_min_m: float | None,
    mesh_size_max_m: float | None,
    scale_factor: float,
    face_map: dict[str, list[int]] | None,
) -> dict[str, Any]:
    try:
        gmsh_meta = generate_gmsh_mesh(
            path,
            _s(),
            mesh_size_m=mesh_size_m,
            mesh_size_min_m=mesh_size_min_m,
            mesh_size_max_m=mesh_size_max_m,
            scale_factor=scale_factor,
            face_map=face_map,
        )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        return fail(str(exc))

    msh_rel = _relative_case_path(path, Path(gmsh_meta["msh_path"]))
    foam_args = ["gmshToFoam", msh_rel]
    timeout = _s().default_job_timeout_sec
    result = _r().run(path, foam_args, timeout=timeout)
    commands_run = ["gmsh", f"gmshToFoam {msh_rel}"]
    if not result.ok:
        return fail(
            f"gmshToFoam failed for '{case_name}'.",
            data={
                "returncode": result.returncode,
                "output_tail": result.stdout[-2000:],
                "mesher": "gmsh",
                "step_path": gmsh_meta["step_path"],
                "msh_path": gmsh_meta["msh_path"],
                "commands_run": commands_run,
            },
        )
    boundary = path / "constant" / "polyMesh" / "boundary"
    try:
        patches_updated = set_walls_patch_type_wall(boundary)
    except (FileNotFoundError, OSError) as exc:
        return fail(str(exc))
    parsed = case_ops.parse_check_mesh(result.stdout)
    cells = parsed.get("cells")
    cell_txt = f"{cells} cells" if cells else "mesh written"
    mock = bool(gmsh_meta.get("mock"))
    summary = (
        f"Gmsh mesh generated for '{case_name}' ({cell_txt}) from "
        f"{Path(gmsh_meta['step_path']).name} via MSH v2.2 and gmshToFoam. "
        "You can run check_mesh next."
    )
    warnings: list[str] = []
    if mock:
        summary += " Mock mode wrote a placeholder MSH file; Gmsh was not run."
        warnings.append(
            "Mock Gmsh mesh is a placeholder. It is not evidence that Gmsh or gmshToFoam ran."
        )
    data = {
        "parsed": parsed,
        "mode": result.mode,
        "mesher": "gmsh",
        "snappy": False,
        "steps": commands_run,
        "commands_run": commands_run,
        "step_path": gmsh_meta["step_path"],
        "msh_path": gmsh_meta["msh_path"],
        "patches_updated": patches_updated,
        "mock": mock,
        "scale_factor": gmsh_meta["scale_factor"],
        "mesh_size_m": gmsh_meta["mesh_size_m"],
        "gmsh": gmsh_meta,
    }
    return ok(summary, data=data, warnings=warnings)


def _generate_mesh_now(
    case_name: str,
    background: bool = False,
    mesher: str = "auto",
    mesh_size_m: float | None = None,
    mesh_size_min_m: float | None = None,
    mesh_size_max_m: float | None = None,
    scale_factor: float = DEFAULT_SCALE_FACTOR,
    face_map: dict[str, list[int]] | None = None,
) -> dict[str, Any]:
    """Mesh the case. Default auto: blockMesh, or snappyHexMesh when that dictionary exists.

    mesher may be auto, blockMesh, snappyHexMesh, or gmsh. Use background=true
    for an async job on the blockMesh / snappyHexMesh paths. CAD/STL cases need
    named STLs in constant/triSurface/ first; run generate_cad_geometry when
    they are missing. mesher='gmsh' needs a .step file in cad/, writes
    cad/<name>.msh as MSH v2.2, then runs gmshToFoam.
    """
    try:
        path = _existing_case(case_name)
        resolved = resolve_mesher(path, mesher)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))

    if resolved == "gmsh":
        return _generate_gmsh_mesh_for_case(
            case_name,
            path,
            mesh_size_m=mesh_size_m,
            mesh_size_min_m=mesh_size_min_m,
            mesh_size_max_m=mesh_size_max_m,
            scale_factor=scale_factor,
            face_map=face_map,
        )

    try:
        if resolved == "snappyHexMesh":
            fit_pipe_cad_background_from_case(path)
        steps = mesh_commands(path, mesher=resolved)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))

    snappy = resolved == "snappyHexMesh"
    step_names = [" ".join(step) for step in steps]
    timeout = _s().default_job_timeout_sec

    if background:
        try:
            cmd = _r().build_mesh_command(path, mesher=resolved)
            rec = _j().start(
                case_name,
                cmd,
                cwd=path if _s().openfoam_mode.value == "native" else None,
                meta={
                    "action": "snappyHexMesh" if snappy else "blockMesh",
                    "steps": step_names,
                    "mesher": resolved,
                },
                timeout_sec=timeout,
            )
        except (RuntimeError, ValueError) as exc:
            return fail(str(exc))
        pipeline = " then ".join(step_names)
        return ok(
            f"Started mesh generation for '{case_name}' as job {rec.job_id} ({pipeline}). "
            "Check status with get_job_status.",
            job_id=rec.job_id,
            data={
                **rec.to_dict(),
                "steps": step_names,
                "snappy": snappy,
                "mesher": resolved,
            },
            warnings=_mock_public_warnings(path),
        )

    result = _r().run_mesh(path, timeout=timeout, mesher=resolved)
    if not result.ok:
        failed = step_names[-1]
        for name in step_names:
            marker = f"==> {name}\n"
            if marker in result.stdout:
                failed = name
        label = "snappyHexMesh pipeline" if snappy else "blockMesh"
        if result.stdout and not result.stdout.startswith("==>"):
            return fail(result.stdout)
        return fail(
            f"{label} failed for '{case_name}' during {failed}.",
            data={
                "returncode": result.returncode,
                "output_tail": result.stdout[-2000:],
                "steps": step_names,
                "snappy": snappy,
                "mesher": resolved,
            },
        )
    parsed = case_ops.parse_check_mesh(result.stdout)
    cells = parsed.get("cells")
    cell_txt = f"{cells} cells" if cells else "mesh written"
    if snappy:
        summary = (
            f"snappyHexMesh generated for '{case_name}' ({cell_txt}) after "
            f"{' then '.join(step_names)}. You can run check_mesh next."
        )
    else:
        summary = f"Mesh generated for '{case_name}' ({cell_txt}). You can run check_mesh next."
    return ok(
        summary,
        data={
            "parsed": parsed,
            "mode": result.mode,
            "steps": step_names,
            "snappy": snappy,
            "mesher": resolved,
        },
        warnings=_mock_public_warnings(path),
    )


@mcp.tool
def generate_mesh(
    case_name: str,
    background: bool = False,
    mesher: str = "auto",
    mesh_size_m: float | None = None,
    mesh_size_min_m: float | None = None,
    mesh_size_max_m: float | None = None,
    scale_factor: float = DEFAULT_SCALE_FACTOR,
    face_map: dict[str, list[int]] | None = None,
) -> dict[str, Any]:
    """Mesh the case. Default auto: blockMesh, or snappyHexMesh when that dictionary exists.

    mesher may be auto, blockMesh, snappyHexMesh, or gmsh. Use background=true
    for an async job on the blockMesh / snappyHexMesh paths. CAD/STL cases need
    named STLs in constant/triSurface/ first; run generate_cad_geometry when
    they are missing. mesher='gmsh' needs a .step file in cad/, writes
    cad/<name>.msh as MSH v2.2, then runs gmshToFoam.
    A synchronous mesh returns an operation_id; poll get_operation_status.
    """
    try:
        path = _existing_case(case_name)
        resolved = resolve_mesher(path, mesher)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))
    if background and resolved != "gmsh":
        return _generate_mesh_now(
            case_name,
            background=True,
            mesher=mesher,
            mesh_size_m=mesh_size_m,
            mesh_size_min_m=mesh_size_min_m,
            mesh_size_max_m=mesh_size_max_m,
            scale_factor=scale_factor,
            face_map=face_map,
        )

    def work(progress: Any) -> dict[str, Any]:
        progress("meshing")
        return _generate_mesh_now(
            case_name,
            background=False,
            mesher=mesher,
            mesh_size_m=mesh_size_m,
            mesh_size_min_m=mesh_size_min_m,
            mesh_size_max_m=mesh_size_max_m,
            scale_factor=scale_factor,
            face_map=face_map,
        )

    return _defer(
        kind="generate_mesh",
        key=f"mesh:{case_name}:{resolved}",
        step="meshing",
        work=work,
        meta={"case_name": case_name, "mesher": resolved},
    )


def _save_check_mesh_log(case_dir: Path, output: str) -> tuple[str | None, str | None]:
    """Write checkMesh stdout/stderr to <case>/log.checkMesh. Returns path, error."""
    log_path = case_dir / "log.checkMesh"
    try:
        log_path.write_text(output, encoding="utf-8")
    except OSError as exc:
        return None, f"Could not write {log_path.name}: {exc}"
    return str(log_path), None


def _check_mesh_now(case_name: str) -> dict[str, Any]:
    """Run checkMesh and return a quality summary.

    The full checkMesh output is written to ``<case>/log.checkMesh``.
    ``data.log_path`` is that file.
    """
    try:
        path = _existing_case(case_name)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))
    result = _r().run(path, ["checkMesh"])
    parsed = case_ops.parse_check_mesh(result.stdout)
    log_path, log_error = _save_check_mesh_log(path, result.stdout)
    payload = {**parsed, "log_path": log_path}
    warnings = [log_error] if log_error else []
    if not result.ok:
        return fail(
            f"checkMesh failed for '{case_name}'.",
            data={"parsed": parsed, "output_tail": result.stdout[-2000:], "log_path": log_path},
            warnings=warnings,
        )
    cells = parsed.get("cells")
    nonortho = parsed.get("max_non_orthogonality")
    saved = f" Saved {Path(log_path).name}." if log_path else ""
    return ok(
        f"Mesh check for '{case_name}': cells={cells}, max non-orthogonality={nonortho}. "
        f"{'Mesh OK.' if parsed.get('mesh_ok') else 'Review mesh quality carefully.'}{saved}",
        data=payload,
        warnings=[*warnings, *_mock_public_warnings(path)],
    )


@mcp.tool
def check_mesh(case_name: str) -> dict[str, Any]:
    """Run checkMesh and return a quality summary.

    The full checkMesh output is written to ``<case>/log.checkMesh``.
    ``data.log_path`` is that file. The check returns an operation_id;
    poll get_operation_status.
    """
    try:
        _existing_case(case_name)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))

    def work(progress: Any) -> dict[str, Any]:
        progress("checking mesh")
        return _check_mesh_now(case_name)

    return _defer(
        kind="check_mesh",
        key=f"check:{case_name}",
        step="checking mesh",
        work=work,
        meta={"case_name": case_name},
    )


# ---------------------------------------------------------------------------
# Solver jobs
# ---------------------------------------------------------------------------


@mcp.tool
def describe_openfoam_runtime() -> dict[str, Any]:
    """Say which OpenFOAM Docker image and runtime the next solve will use.

    The voice AMI stays on the CPU image. A GPU runtime is a different host
    and is off until VCFD_OPENFOAM_GPU_IMAGE is set.
    """
    settings = _s()
    try:
        image = settings.resolve_openfoam_image()
        error = None
    except RuntimeError as exc:
        image = None
        error = str(exc)
    gpus = (
        settings.openfoam_gpus
        if settings.openfoam_runtime.value == "gpu" and settings.openfoam_gpus
        else None
    )
    platform = settings.openfoam_docker_platform or "host default"
    try:
        mounts = settings.extra_mounts()
    except ValueError as exc:
        return fail(str(exc), data={"runtime": settings.openfoam_runtime.value})
    if error:
        return fail(error, data={"runtime": settings.openfoam_runtime.value})
    summary = (
        f"OpenFOAM runtime is {settings.openfoam_runtime.value}. "
        f"Docker image {image}. Platform {platform}. "
    )
    if gpus:
        summary += f"GPUs requested: {gpus}. "
    else:
        summary += "No GPU devices are requested. "
    summary += (
        "The voice-agent AMI stays on the CPU image "
        "opencfd/openfoam-default:2506. That image has no CUDA."
    )
    return ok(
        summary,
        data={
            "runtime": settings.openfoam_runtime.value,
            "image": image,
            "platform": settings.openfoam_docker_platform,
            "gpus": gpus,
            "extra_mounts": mounts,
            "voice_ami_image": "opencfd/openfoam-default:2506",
        },
    )


def _gpu_status_bucket(settings: Settings, run_id: str) -> str | None:
    """Use the staged bucket. Client runs never fall back to vcfd-projects."""
    from vcfd.clients import SHARED_BUCKETS, client_id_for_bucket
    from vcfd.mcp_server.paths import validate_case_name

    record = _gpu_record_root() / validate_case_name(run_id) / "manifest.json"
    if not record.is_file():
        return settings.s3_bucket
    try:
        manifest = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return settings.s3_bucket
    if not isinstance(manifest, dict):
        return settings.s3_bucket
    bucket = manifest.get("s3_bucket")
    if not isinstance(bucket, str) or not bucket.strip():
        return settings.s3_bucket
    name = bucket.strip()
    mapped = client_id_for_bucket(settings.clients_config, name)
    if mapped:
        mapping = mapping_for_client(settings, mapped)
        if mapping.s3_bucket != name:
            raise ClientConfigError(
                f"GPU run '{run_id}' bucket does not match client '{mapped}'."
            )
        return name
    if settings.s3_bucket and name == settings.s3_bucket:
        return name
    if name in SHARED_BUCKETS:
        return name
    raise ClientConfigError(
        f"GPU run '{run_id}' names bucket '{name}', which is not the shared "
        "public bucket or a mapped client bucket."
    )


def _gpu_record_root() -> Path:
    root = _s().jobs_root.parent / "gpu-runs"
    root.mkdir(parents=True, exist_ok=True)
    return root


@mcp.tool
def stage_gpu_run(
    case_name: str,
    project: str = "default",
    client: str = "default",
    instance_type: str = "g6.xlarge",
    expected_hours: float = 1.0,
    checkpoint: bool = False,
) -> dict[str, Any]:
    """Price and stage a case for a separate GPU worker. Does not start an instance.

    The voice host stays on CPU. When VCFD_S3_BUCKET is set, the case archive
    and manifest are uploaded. Start the worker with launch-gpu.sh --confirm
    on a machine that has AWS credentials.
    """
    settings = _s()
    try:
        path = resolve_working_case(settings, case_name, must_exist=True)
        bucket = s3_bucket_for_case(settings, path)
        manifest = stage_case(
            path,
            _gpu_record_root(),
            project=project,
            client=client,
            instance_type=instance_type,
            expected_hours=expected_hours,
            checkpoint=checkpoint,
            gpu_image=settings.openfoam_gpu_image,
            bucket=bucket,
            region=settings.s3_region,
        )
    except (
        FileExistsError,
        FileNotFoundError,
        ValueError,
        ClassificationError,
        ClientConfigError,
    ) as exc:
        return fail(str(exc))
    warnings = list(manifest["cost"].get("warnings") or [])
    if bucket:
        try:
            upload_run(
                _gpu_record_root() / manifest["run_id"],
                bucket=bucket,
                region=settings.s3_region,
            )
        except (RuntimeError, ValueError) as exc:
            return fail(str(exc), data=manifest)
    return ok(gpu_summary(manifest), data=manifest, warnings=warnings)


@mcp.tool
def get_gpu_run_status(run_id: str) -> dict[str, Any]:
    """Read a staged or worker status. Does not start an instance."""
    settings = _s()
    try:
        bucket = _gpu_status_bucket(settings, run_id)
        status, warnings = status_for_run(
            _gpu_record_root(),
            run_id,
            bucket=bucket,
            region=settings.s3_region,
        )
    except (FileNotFoundError, ValueError, ClientConfigError) as exc:
        return fail(str(exc))
    state = status.get("status") or "unknown"
    message = status.get("message") or ""
    summary = f"GPU run {run_id} is {state}."
    if message:
        summary += f" {message}"
    summary += " No new instance was started by this check."
    return ok(summary, data=status, warnings=warnings)


@mcp.tool
def start_solver(
    case_name: str,
    solver: str | None = None,
    timeout_sec: int | None = None,
    num_procs: int = 1,
    backend: str | None = None,
    confirm: bool = False,
    use_gpu: bool = True,
) -> dict[str, Any]:
    """Start the OpenFOAM solver as a background job. Returns job_id immediately.

    timeout_sec overrides VCFD_DEFAULT_JOB_TIMEOUT_SEC for this job.
    It is clamped to 60–86400 seconds. Unsteady aeroacoustic runs can pass
    a longer value. The default remains 3600.

    num_procs defaults to 1 and keeps the serial solver. A value from 2 to 64
    writes system/decomposeParDict and runs decomposePar, mpirun, then
    reconstructPar -latestTime in the same background job.

    backend defaults to VCFD_DEFAULT_SOLVER_BACKEND (auto). auto uses the
    Nvidia GPU on an already-running openfoam-gpu host when that host is
    configured and reachable, and falls back to local CPU otherwise.
    backend='gpu' runs on that host. The first explicit GPU call with
    confirm=false returns a preview. confirm=true is required to execute
    an explicit GPU request. This never starts EC2.
    """
    try:
        path = _existing_case(case_name)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))
    try:
        ranks = validate_num_procs(num_procs)
        requested = _s().default_solver_backend if backend is None else backend
        backend_requested = validate_backend(requested)
    except ValueError as exc:
        return fail(str(exc))
    if not isinstance(use_gpu, bool):
        return fail("use_gpu must be true or false.")
    if not isinstance(confirm, bool):
        return fail("confirm must be true or false.")
    meta = case_ops.read_meta(path)
    setup_warnings: list[str] = []
    if meta.get("template") in {
        "cylinder_aeroacoustic",
        "tandem_cylinders",
        "side_mirror",
    }:
        report = check_aero_setup(path)
        if not report["ok"]:
            detail = " ".join(report["errors"])
            return fail(f"Setup check failed for '{case_name}'. {detail}", data=report)
        setup_warnings = list(report["warnings"])
    meta_solver = meta.get("solver") if isinstance(meta.get("solver"), str) else None
    try:
        solver_name = resolve_solver_name(
            path,
            explicit=solver,
            meta_solver=meta_solver,
        )
    except ValueError as exc:
        return fail(str(exc))
    timeout = clamp_job_timeout(timeout_sec, _s().default_job_timeout_sec)
    run_settings = _s()
    try:
        classified = classify_working_case(_s(), path)
        if classified.is_private_client:
            mapping = mapping_for_case(_s(), path)
            if mapping is None:
                raise ClientConfigError("Private client mapping is required before a run.")
            if not mapping.ssh_key.is_file() and _s().openfoam_mode.value != "mock":
                raise ClientConfigError(
                    f"Client SSH key '{mapping.ssh_key}' was not found. "
                    "Client runs do not fall back to the shared GPU host or local CPU."
                )
            run_settings = settings_for_client_run(_s(), mapping)
            if backend_requested == "local":
                raise ClientConfigError(
                    "Client runs cannot use local CPU. Use the client's mapped GPU host."
                )
            backend_used, fallback_reason = "gpu", None
            if _s().openfoam_mode.value != "mock":
                from vcfd.mcp_server.remote_gpu import probe_gpu_reachable

                if not probe_gpu_reachable(run_settings):
                    raise ClientConfigError(
                        "Client GPU host is unreachable. Client runs do not fall back "
                        "to the shared openfoam-gpu host or local CPU."
                    )
        else:
            backend_used, fallback_reason = resolve_solver_backend(_s(), backend_requested)
    except (ValueError, ClassificationError, ClientConfigError) as exc:
        return fail(str(exc))
    if backend_used == "gpu":
        gpu_confirm = confirm
        if backend_requested == "auto" and run_settings.gpu_auto_confirm:
            gpu_confirm = True
        return _start_remote_gpu_solver(
            case_name=case_name,
            path=path,
            solver_name=solver_name,
            ranks=ranks,
            timeout=timeout,
            confirm=gpu_confirm,
            use_gpu=use_gpu,
            setup_warnings=setup_warnings,
            backend_requested=backend_requested,
            settings=run_settings,
        )
    parallel = ranks > 1
    commands_run: list[str] = [solver_name]
    job_meta: dict[str, Any] = {
        "action": "solve",
        "solver": solver_name,
        "timeout_sec": timeout,
        "backend_requested": backend_requested,
        "backend_used": "local",
    }
    if fallback_reason:
        job_meta["fallback_reason"] = fallback_reason
    try:
        if parallel:
            write_decompose_par_dict(path, ranks)
            commands_run = parallel_commands_run(solver_name, ranks)
            job_meta.update(
                {
                    "num_procs": ranks,
                    "parallel": True,
                    "commands_run": commands_run,
                }
            )
            cmd = _r().build_solver_command(path, solver_name, num_procs=ranks)
        else:
            cmd = _r().build_command(path, [solver_name])
        rec = _j().start(
            case_name,
            cmd,
            cwd=path if _s().openfoam_mode.value == "native" else None,
            meta=job_meta,
            timeout_sec=timeout,
        )
    except (RuntimeError, ValueError) as exc:
        return fail(str(exc))
    if parallel:
        summary = (
            f"Started {solver_name} in parallel with {ranks} MPI ranks "
            f"for case '{case_name}' as job {rec.job_id}. "
            f"Time limit {timeout} seconds. "
            "I will not block; use get_job_status to monitor progress."
        )
        data = {
            **rec.to_dict(),
            "num_procs": ranks,
            "parallel": True,
            "commands_run": commands_run,
        }
    else:
        summary = (
            f"Started {solver_name} for case '{case_name}' as job {rec.job_id}. "
            f"Time limit {timeout} seconds. "
            "I will not block; use get_job_status to monitor progress."
        )
        data = rec.to_dict()
    data["backend_requested"] = backend_requested
    data["backend_used"] = "local"
    if fallback_reason:
        data["fallback_reason"] = fallback_reason
        summary += f" {fallback_reason}."
    elif backend_requested == "auto":
        summary += " Ran on local CPU."
    return ok(
        summary,
        job_id=rec.job_id,
        data=data,
        warnings=[*setup_warnings, *_mock_public_warnings(path)],
    )


def _start_remote_gpu_solver(
    *,
    case_name: str,
    path: Path,
    solver_name: str,
    ranks: int,
    timeout: int,
    confirm: bool,
    use_gpu: bool,
    setup_warnings: list[str],
    backend_requested: str = "gpu",
    settings: Settings | None = None,
) -> dict[str, Any]:
    settings = settings or _s()
    try:
        plan = build_plan(
            settings,
            case_name,
            solver_name,
            num_procs=ranks,
            use_gpu=use_gpu,
        )
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))
    if not confirm:
        return ok(
            preview_summary(plan),
            data=preview_data(plan, backend_requested=backend_requested),
            warnings=setup_warnings,
        )
    try:
        if not is_mock_mode(settings):
            # Validate connection settings now. The background job does the SSH
            # preflight and the mesh upload so this tool call stays short.
            target_from_settings(settings, case_name, use_gpu=use_gpu)
        gpu_warnings = prepare_local_case_for_gpu(
            path,
            num_procs=ranks,
            use_gpu=use_gpu,
        )
        job_meta = job_meta_for_plan(
            plan,
            timeout,
            backend_requested=backend_requested,
        )
        job_meta["remote_host"] = settings.gpu_host or job_meta.get("remote_host")
        job_meta["remote_user"] = settings.gpu_user
        job_meta["remote_ssh_key"] = settings.gpu_ssh_key
        job_meta["remote_dir"] = settings.gpu_remote_dir
        job_meta["cases_root"] = str(settings.cases_root)
        try:
            classified = classify_working_case(_s(), path)
            job_meta["private_client"] = bool(classified.is_private_client)
            if classified.client_id:
                job_meta["client_id"] = classified.client_id
        except (ClassificationError, ClientConfigError, ValueError):
            job_meta["private_client"] = False
        clear_pull_marker(path)
        if is_mock_mode(settings):
            host = plan.host or "mock-gpu-host"
            job_meta["remote_host"] = host
            cmd = [
                sys.executable,
                "-c",
                mock_gpu_script(
                    path,
                    solver_name,
                    num_procs=ranks,
                    use_gpu=use_gpu,
                    host=host,
                    docker_image=plan.docker_image,
                    commands_run=plan.commands_run,
                ),
            ]
        else:
            cmd = real_gpu_command(
                settings,
                case_name=case_name,
                solver=solver_name,
                num_procs=ranks,
                use_gpu=use_gpu,
                timeout_sec=timeout,
            )
        rec = _j().start(
            case_name,
            cmd,
            meta=job_meta,
            timeout_sec=timeout,
        )
    except (RuntimeError, ValueError, FileNotFoundError) as exc:
        return fail(str(exc))
    gpu_label = "GPU" if use_gpu else "CPU"
    rank_label = f"{ranks} MPI ranks" if ranks > 1 else "serial"
    host_label = job_meta.get("remote_host") or plan.host or "the remote host"
    summary = (
        f"Started remote {gpu_label} {solver_name} ({rank_label}) for case "
        f"'{case_name}' on {host_label} as job {rec.job_id}. "
        f"Time limit {timeout} seconds. "
        "I will not block; use get_job_status to monitor progress."
    )
    data = {
        **rec.to_dict(),
        "backend": "gpu",
        "backend_requested": backend_requested,
        "backend_used": "gpu",
        "remote_host": job_meta.get("remote_host"),
        "docker_image": plan.docker_image,
        "commands_run": plan.commands_run,
        "use_gpu": use_gpu,
        "num_procs": ranks,
    }
    return ok(
        summary,
        job_id=rec.job_id,
        data=data,
        warnings=[*setup_warnings, *gpu_warnings],
    )


@mcp.tool
def validate_setup(case_name: str) -> dict[str, Any]:
    """Check an aeroacoustic case before start_solver.

    Confirms dictionaries, patch names, time controls, and that Curle observers
    sit outside the mesh. This does not run checkMesh.
    """
    try:
        path = _existing_case(case_name)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))
    report = check_aero_setup(path)
    if not report["ok"]:
        return fail(
            f"Setup check failed for '{case_name}'. " + " ".join(report["errors"]),
            data=report,
        )
    cells = report.get("cells_estimated")
    summary = f"Setup check passed for '{case_name}'."
    if cells:
        summary += f" Estimated cells {cells}."
    if report["warnings"]:
        summary += " " + " ".join(report["warnings"])
    else:
        summary += (
            " Next: generate_mesh and check_mesh if the mesh is not built, then start_solver."
        )
    return ok(summary, data=report, warnings=report["warnings"])


def _gpu_job(rec: Any) -> bool:
    return rec.meta.get("backend") == "gpu" or rec.meta.get("backend_used") == "gpu"


def _settings_for_job(rec: Any) -> Settings:
    """Rebuild the host settings the job was launched with.

    Private client jobs never fall back to the shared openfoam-gpu host.
    """
    base = _s()
    host = rec.meta.get("remote_host")
    user = rec.meta.get("remote_user")
    key = rec.meta.get("remote_ssh_key")
    remote_dir = rec.meta.get("remote_dir")
    cases_root = rec.meta.get("cases_root")
    private = bool(rec.meta.get("private_client"))
    if private and (not host or not user or not key or not remote_dir or not cases_root):
        raise ClientConfigError(
            "Private client job is missing the host, user, SSH key, or remote path "
            "it was launched with. Refusing to use the shared GPU host."
        )
    if private and base.gpu_host and str(host) == str(base.gpu_host):
        raise ClientConfigError(
            "Private client job resolved to the shared GPU host. "
            "Client runs do not use openfoam-gpu."
        )
    updates: dict[str, Any] = {}
    if host:
        updates["gpu_host"] = host
    if user:
        updates["gpu_user"] = user
    if key:
        updates["gpu_ssh_key"] = key
    if remote_dir:
        updates["gpu_remote_dir"] = remote_dir
    if cases_root:
        updates["cases_root"] = Path(str(cases_root))
    if not updates:
        if private:
            raise ClientConfigError(
                "Private client job has no stored remote connection. "
                "Refusing to use the shared GPU host."
            )
        return base
    return base.model_copy(update=updates)


def _attach_remote_progress(rec: Any, data: dict[str, Any]) -> None:
    if not _gpu_job(rec) or is_mock_mode(_s()):
        return
    solver = rec.meta.get("solver")
    if not isinstance(solver, str) or not solver:
        return
    use_gpu = bool(rec.meta.get("use_gpu", True))
    try:
        settings = _settings_for_job(rec)
    except ClientConfigError as exc:
        data["remote_progress_error"] = str(exc)
        return
    progress = probe_remote_progress(settings, rec.case_name, solver, use_gpu=use_gpu)
    if progress:
        data["remote_progress"] = progress
        if progress.get("latest_time"):
            data["remote_latest_time"] = progress["latest_time"]
            data["remote_iteration"] = progress["latest_time"]
            data["remote_iteration_source"] = "newest time directory"
        if progress.get("time_line"):
            data["remote_time_line"] = progress["time_line"]


def _maybe_start_result_pull(rec: Any, data: dict[str, Any]) -> str | None:
    """Start or report a result pull. Never waits for rsync."""
    if not _gpu_job(rec):
        return None
    if rec.state.value != "finished":
        data["results_ready"] = False
        return None
    try:
        case_dir = _existing_case(rec.case_name)
    except (FileNotFoundError, ValueError):
        data["results_ready"] = False
        return None
    existing = _o().find_active(f"pull:{rec.job_id}")
    finished_pull = None
    if existing is None:
        for item in _o().list_recent(limit=100):
            if item.key == f"pull:{rec.job_id}" and item.state == OperationState.SUCCEEDED:
                finished_pull = item
                break
    if (
        is_mock_mode(_s())
        or pull_marker_matches(case_dir, rec.job_id)
        or finished_pull is not None
    ):
        data["results_ready"] = True
        rec.meta["results_pull"] = "done"
        if finished_pull is not None:
            data["pull_operation_id"] = finished_pull.operation_id
            data["pull_state"] = finished_pull.state.value
        return None

    use_gpu = bool(rec.meta.get("use_gpu", True))
    try:
        settings = _settings_for_job(rec)
    except ClientConfigError as exc:
        data["results_ready"] = False
        data["pull_error"] = str(exc)
        return None

    def work(progress: Any) -> dict[str, Any]:
        pulled = pull_remote_gpu_results(
            settings,
            rec.case_name,
            use_gpu=use_gpu,
            progress=progress,
        )
        write_pull_marker(case_dir, rec.job_id)
        count = pulled.get("file_count")
        size = pulled.get("bytes_pulled")
        return ok(
            f"Pulled {count} files ({size} bytes) for case '{rec.case_name}'.",
            data=pulled,
        )

    op, _started = _o().start(
        kind="result_pull",
        key=f"pull:{rec.job_id}",
        work=work,
        step="pulling results",
        meta={"job_id": rec.job_id, "case_name": rec.case_name},
    )
    data["results_ready"] = op.state == OperationState.SUCCEEDED
    data["pull_operation_id"] = op.operation_id
    data["pull_state"] = op.state.value
    data["pull_step"] = op.step
    if op.state == OperationState.FAILED:
        data["pull_error"] = op.error
    return op.operation_id


@mcp.tool
def get_job_status(job_id: str | None = None, case_name: str | None = None) -> dict[str, Any]:
    """Get status of a job by job_id, or list jobs for a case / all jobs.

    A finished remote GPU job starts a result-pull operation and returns
    immediately. Poll get_operation_status for the pull. This call does not
    wait for rsync.
    """
    if job_id:
        rec = _j().get(job_id)
        if not rec:
            return fail(f"Unknown job_id '{job_id}'.")
        log_tail = _j().tail_log(job_id, lines=15)
        residuals = case_ops.parse_residuals_from_log(log_tail)
        data = {**rec.to_dict(), "log_tail": log_tail, "residuals": residuals}
        _attach_remote_progress(rec, data)
        pull_id = _maybe_start_result_pull(rec, data)
        summary = f"Job {job_id} for case '{rec.case_name}' is {rec.state.value}." + (
            f" Error: {rec.error}" if rec.error else ""
        )
        remote_time = data.get("remote_latest_time")
        if remote_time:
            summary += (
                f" Remote newest time directory {remote_time}; "
                "that directory is the iteration."
            )
        if pull_id and not data.get("results_ready"):
            summary += (
                f" Result pull is {data.get('pull_state')} as operation {pull_id}. "
                "Poll get_operation_status."
            )
        elif data.get("results_ready"):
            summary += " Results are on this host."
        return ok(
            summary,
            job_id=job_id,
            data=data,
        )
    jobs = _j().list_jobs(case_name=case_name)
    if not jobs:
        return ok("No jobs found.", data={"jobs": []})
    listed: list[dict[str, Any]] = []
    pull_notes: list[str] = []
    for job in jobs[:20]:
        item = job.to_dict()
        pull_id = _maybe_start_result_pull(job, item)
        if pull_id and not item.get("results_ready"):
            pull_notes.append(f"{job.job_id} pull {pull_id}")
        listed.append(item)
    brief = [f"{j.job_id}:{j.state.value}" for j in jobs[:10]]
    summary = f"Found {len(jobs)} job(s). Latest: {', '.join(brief)}."
    if pull_notes:
        summary += " Result pulls: " + ", ".join(pull_notes) + ". Poll get_operation_status."
    return ok(summary, data={"jobs": listed})


@mcp.tool
def get_operation_status(operation_id: str) -> dict[str, Any]:
    """Return the state of a background operation. Always returns quickly."""
    rec = _o().get(operation_id)
    if rec is None:
        return fail(f"Unknown operation_id '{operation_id}'.")
    data = rec.to_dict(include_result=True)
    if rec.state == OperationState.SUCCEEDED and isinstance(rec.result, dict):
        summary = str(rec.result.get("summary") or f"Operation {operation_id} succeeded.")
        return ok(summary, data=data, warnings=list(rec.result.get("warnings") or []))
    if rec.state == OperationState.FAILED:
        summary = rec.error or f"Operation {operation_id} failed."
        return fail(summary, data=data)
    summary = (
        f"Operation {operation_id} is {rec.state.value}, step {rec.step}, "
        f"elapsed {data['elapsed_sec']} seconds."
    )
    return ok(summary, data=data)


@mcp.tool
def list_operations(limit: int = 20) -> dict[str, Any]:
    """List recent background operations, newest first."""
    records = _o().list_recent(limit=limit)
    if not records:
        return ok("No operations found.", data={"operations": []})
    brief = [f"{rec.operation_id}:{rec.state.value}" for rec in records[:10]]
    return ok(
        f"Found {len(records)} operation(s). Latest: {', '.join(brief)}.",
        data={"operations": [rec.to_dict(include_result=False) for rec in records]},
    )


@mcp.tool
def get_logs(job_id: str, lines: int = 40) -> dict[str, Any]:
    """Return the tail of a solver/mesh job log (filtered residual-friendly)."""
    rec = _j().get(job_id)
    if not rec:
        return fail(f"Unknown job_id '{job_id}'.")
    lines = max(5, min(lines, 200))
    tail = _j().tail_log(job_id, lines=lines)
    residuals = case_ops.parse_residuals_from_log(tail)
    return ok(
        f"Log tail for job {job_id} ({rec.state.value}).",
        job_id=job_id,
        data={"log_tail": tail, "residuals": residuals},
    )


@mcp.tool
def stop_job(job_id: str, force: bool = False) -> dict[str, Any]:
    """Stop a running job. force=true sends SIGKILL."""
    try:
        rec = _j().stop(job_id, force=force)
    except KeyError as exc:
        return fail(str(exc))
    return ok(
        f"Stopped job {job_id} for case '{rec.case_name}'.",
        job_id=job_id,
        data=rec.to_dict(),
    )


# ---------------------------------------------------------------------------
# Post-processing
# ---------------------------------------------------------------------------

_BRIEF_COMPARE_KEYS = (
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
)


def _max_residual_for_case(case_name: str) -> float | None:
    """Last initial residual in the newest job log that contains one."""
    for job in _j().list_jobs(case_name=case_name):
        if not job.log_path:
            continue
        path = Path(job.log_path)
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        value = case_ops.last_initial_residual(text[-20000:])
        if value is not None:
            return value
    return None


def _brief_summary_data(
    status: dict[str, Any],
    curle: list[dict[str, Any]],
    max_residual: float | None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "latest_time": status.get("latest_time"),
        "meshed": status.get("meshed"),
        "solver": status.get("solver"),
        "max_residual": max_residual,
    }
    if not curle:
        return data
    data["n_curle"] = len(curle)
    pressures = [row["p_curle"] for row in curle if row.get("p_curle") is not None]
    times = [row["time"] for row in curle if row.get("time") is not None]
    if times:
        data["curle_time"] = max(times)
    if pressures:
        data["p_curle_min"] = min(pressures)
        data["p_curle_max"] = max(pressures)
    return data


def _comparison_time(data: dict[str, Any]) -> Any:
    if data.get("time") is not None:
        return data["time"]
    sample = data.get("sample")
    if isinstance(sample, dict):
        return sample.get("time")
    return None


def _brief_compare_result(result: dict[str, Any]) -> dict[str, Any]:
    """Keep the spoken summary and the scalar errors. Drop profile tables."""
    data = result.get("data")
    if not isinstance(data, dict):
        return result
    brief: dict[str, Any] = {}
    when = _comparison_time(data)
    if when is not None:
        brief["time"] = when
    for key in _BRIEF_COMPARE_KEYS:
        if key == "time":
            continue
        if key in data:
            brief[key] = data[key]
    warnings = result.get("warnings")
    kept: list[str] = []
    if isinstance(warnings, list):
        kept = [item for item in warnings if "per-cell" not in str(item).lower()]
    client = dict(result)
    client["data"] = brief
    client["warnings"] = kept
    return client


@mcp.tool
def summarize_results(case_name: str, brief: bool = True) -> dict[str, Any]:
    """Summarize latest results for spoken delivery.

    ``brief`` defaults to true: latest time, meshed flag, solver, the last
    initial residual, and Curle count with min and max pressure. It does not
    return the status dictionary, residual history, or observer rows.
    ``brief=false`` returns that fuller payload.
    """
    try:
        path = _existing_case(case_name)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))
    status = case_ops.case_status(path)
    meta = case_ops.read_meta(path)
    params = status.get("parameters") or {}
    physics = meta.get("physics") or {}
    curle = read_curle_observers(path)
    latest = status.get("latest_time")
    acoustics = physics.get("acoustics")
    max_residual = _max_residual_for_case(case_name)
    if (not latest or latest in {"0", "0.orig"}) and not curle:
        summary = f"Case '{case_name}' has no solved time directories yet. Run start_solver first."
        if acoustics == "curle":
            summary += " Curle observer files are not in postProcessing yet."
        full = ok(summary, data={**status, "curle": curle})
        if not brief:
            return full
        return ok(summary, data=_brief_summary_data(status, curle, max_residual))
    p = _pipe_from_params(params)
    dp = pressure_drop(p) if p else None
    shown = latest if latest and latest not in {"0", "0.orig"} else "none"
    summary = f"Case '{case_name}' latest time is {shown}. Meshed: {status['meshed']}. "
    if p and dp is not None:
        summary += (
            f"Expected analytical pressure drop is about {dp:.4g} Pa for bulk velocity "
            f"{p.bulk_velocity} m/s. Centerline velocity should be near "
            f"{2 * p.bulk_velocity:.4g} m/s."
        )
    if max_residual is not None:
        summary += f" Last initial residual {max_residual:.4g}."
    pressures = [row["p_curle"] for row in curle if row.get("p_curle") is not None]
    times = [row["time"] for row in curle if row.get("time") is not None]
    if pressures and times:
        summary += (
            f" Curle observers: {len(curle)}. Latest sample time {max(times):.4g} s. "
            f"Acoustic pressure from {min(pressures):.4g} to {max(pressures):.4g}."
        )
    elif acoustics == "curle":
        summary += " Curle observer files are not in postProcessing yet."
    full_data = {"status": status, "delta_p_analytical_pa": dp, "curle": curle}
    if not brief:
        return ok(summary, data=full_data)
    return ok(summary, data=_brief_summary_data(status, curle, max_residual))


# Names that still use the axisymmetric wedge sampler and pipe parameters.
_WEDGE_GEOMETRIES = frozenset(
    {None, "axisymmetric_pipe", "axisymmetric_wedge", "axisymmetric_wedge_pipe"}
)


@mcp.tool
def compare_to_analytical(
    case_name: str,
    sample_x_min: float | None = None,
    sample_x_max: float | None = None,
    brief: bool = True,
    reference: str | None = None,
) -> dict[str, Any]:
    """Compare a solved case with pipe or planar Poiseuille theory.

    The model comes from case.yaml ``geometry`` or from vcfd.json.
    ``planar_channel`` uses ``u(y) = 1.5 U_mean (1 - (y/h)²)`` with
    ``h = H/2``. ``circular_pipe_3d`` and the axisymmetric wedge use
    Hagen–Poiseuille flow, ``u(r) = 2 U_bulk (1 - (r/R)²)``, so the
    centerline is 2 x the mean velocity. A 3D pipe samples each cell at
    its own radius and compares the pressure gradient inside the sample
    window, not the inlet-to-outlet drop. The window defaults to 80–90%
    of the length. ``sample_x_min`` and ``sample_x_max`` override it.
    A wedge still uses ``Δp = 32 μ L U_bulk / D²`` from inlet to outlet.

    For ``circular_pipe_3d``, ``reference="developed_gradient"`` compares
    the developed pressure gradient from the x = 7 m and x = 9 m plane
    averages (cell-band averages if postProcessing is missing) with
    ``32 μ U_bulk / D²``, and reports axis Umax as the maximum axial
    velocity on the axis sample inside that x = 7–9 m window when the
    sample file is present. Leave ``reference`` unset to keep the default
    window comparison.

    When ``postProcessing`` flux files exist, the result also reports
    inlet flux, outlet flux, and the relative mass-balance error from
    the latest sample. Known function-object names include
    ``inletPhi`` / ``outletPhi``, ``inMassFlow`` / ``outMassFlow``, and
    ``outletLeftPhi``.

    Any other geometry fails with an unsupported-geometry message. A wedge
    case with no pipe parameters still asks for ``set_pipe_parameters``.

    The full tool result is written to ``validation.json`` in the case
    directory (summary, success, data, and warnings). A later call replaces
    that file. ``data.validation_path`` is the path that was written.
    For ``circular_pipe_3d`` that file keeps every per-cell ``points``
    entry. The same call also writes a compact ``validation_summary.json``
    (under 20 KB) with the comparison scalars, analytical inputs, mass
    balance, and a radial profile of at most 50 bins. Re-running this tool
    on an already-solved case rewrites both files and does not re-solve.

    ``brief`` defaults to true. The spoken summary stays, and ``data`` keeps
    only the time, geometry, validating flag, centerline error, and
    pressure-drop error. Profile tables stay in ``validation.json``.
    ``brief=false`` returns the fuller client payload. For
    ``circular_pipe_3d`` that payload still omits ``points``, sets
    ``points_omitted``, and keeps ``radial_bins``.

    Missing time directories, or a missing, truncated, or unreadable ``U``,
    ``p``, or cell centres, fail the tool. Those failures are written to
    the same file when the case directory exists. Mock mode sets
    ``validating`` false.
    """
    try:
        path = _existing_case(case_name)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))

    def publish(case_dir: Path, result: dict[str, Any]) -> dict[str, Any]:
        if result.get("success"):
            result = _attach_mass_balance(case_dir, result)
        client = _store_validation(case_dir, result)
        if brief and client.get("success"):
            return _brief_compare_result(client)
        return client

    meta = case_ops.read_meta(path)
    params = meta.get("parameters") or {}
    physics = meta.get("physics") or {}
    if reference not in {None, "", "developed_gradient"}:
        return publish(
            path,
            fail(
                "Unknown compare_to_analytical reference. "
                "Leave it unset, or pass reference='developed_gradient'."
            ),
        )
    if reference == "developed_gradient" and not is_circular_pipe_3d(path):
        return publish(
            path,
            fail(
                "reference='developed_gradient' is only supported for circular_pipe_3d."
            ),
        )
    if is_planar_channel(path):
        status = case_ops.case_status(path)
        latest = status.get("latest_time")
        if not latest or latest in {"0", "0.orig"}:
            return publish(
                path,
                fail("No solved results to compare. Run the solver first."),
            )
        return publish(
            path,
            compare_planar_channel(
                path,
                case_name=case_name,
                spec=read_case_spec(path),
                latest=str(latest),
                sample_x_min=sample_x_min,
                sample_x_max=sample_x_max,
                validating=_s().openfoam_mode != OpenFOAMMode.MOCK,
                openfoam_mode=_s().openfoam_mode.value,
            ),
        )
    if is_circular_pipe_3d(path):
        status = case_ops.case_status(path)
        latest = status.get("latest_time")
        if not latest or latest in {"0", "0.orig"}:
            return publish(
                path,
                fail("No solved results to compare. Run the solver first."),
            )
        return publish(
            path,
            compare_circular_pipe_3d(
                path,
                case_name=case_name,
                spec=read_case_spec(path),
                latest=str(latest),
                sample_x_min=sample_x_min,
                sample_x_max=sample_x_max,
                validating=_s().openfoam_mode != OpenFOAMMode.MOCK,
                openfoam_mode=_s().openfoam_mode.value,
                reference=reference,
            ),
        )
    p = _pipe_from_params(params)
    is_curle = (
        physics.get("acoustics") == "curle" or meta.get("template") == "cylinder_aeroacoustic"
    )
    if not p and is_curle:
        return publish(
            path,
            fail(
                "Analytical comparison is the Hagen–Poiseuille pipe. "
                "For this cylinder, Curle pressures come from summarize_results."
            ),
        )
    geometry = case_geometry(path)
    if geometry not in _WEDGE_GEOMETRIES and not is_curle:
        return publish(
            path,
            fail(
                f"Geometry '{geometry}' is not supported by compare_to_analytical. "
                "Supported models are the planar channel, the 3D circular pipe, "
                "and the axisymmetric wedge pipe."
            ),
        )
    if not p:
        return publish(
            path,
            fail("Case is missing pipe parameters. Call set_pipe_parameters first."),
        )
    status = case_ops.case_status(path)
    latest = status.get("latest_time")
    if not latest or latest in {"0", "0.orig"}:
        return publish(
            path,
            fail("No solved results to compare. Run the solver first."),
        )

    n_axial = int(params.get("n_axial") or 40)
    n_radial = int(params.get("n_radial") or 10)
    try:
        sample = sample_pipe_results(
            path,
            n_axial=n_axial,
            n_radial=n_radial,
            radius=p.radius,
            time_name=str(latest),
        )
        cmp = compare_velocity_profile(
            p,
            sample["radii"],
            sample["u_axial_mean_by_radius"],
        )
        dp = compare_pressure_drop(p, sample["delta_p_kinematic"])
    except (OSError, ValueError) as exc:
        return publish(
            path,
            fail(f"Could not read solved fields for '{case_name}' at time {latest}: {exc}"),
        )

    pct = 100.0 * cmp["max_rel_error"]
    dp_pct = 100.0 * dp["delta_p_rel_error"]
    u_max_num = sample["u_max"]
    u_cl = cmp["u_centerline_analytical"]
    u_max_err = abs(u_max_num - u_cl) / max(abs(u_cl), 1e-12)
    validating = _s().openfoam_mode != OpenFOAMMode.MOCK
    summary = (
        f"Hagen–Poiseuille comparison for '{case_name}' at time {sample['time']}: "
        f"Re {cmp['re']:.1f}. "
        f"Pressure drop {dp['delta_p_sampled_pa']:.4g} Pa sampled, "
        f"{dp['delta_p_analytical_pa']:.4g} Pa analytical ({dp_pct:.3g}% relative). "
        f"Numerical max velocity {u_max_num:.4g} m/s versus centerline {u_cl:.4g} m/s "
        f"({100 * u_max_err:.2f}%). "
        f"Max profile error is {pct:.3g}% of centerline velocity."
    )
    warnings: list[str] = []
    if not validating:
        summary = "Mock OpenFOAM result is non-validating. " + summary
        warnings.append("OpenFOAM mode is mock, so this comparison is non-validating.")
    if not cmp["laminar_ok"]:
        warnings.append(
            "Reynolds number is above the typical laminar range; "
            "the Hagen–Poiseuille profile may not apply."
        )
    # A real solve can still be developing on a short pipe or a coarse mesh.
    if validating and u_max_err > 0.05:
        warnings.append(
            "Centerline velocity still differs from 2 times the bulk velocity. "
            "The flow may still be developing, or the mesh may be coarse. "
            "A longer pipe or more radial cells can reduce that gap."
        )
    data = {
        **cmp,
        **dp,
        "sample": sample,
        "u_max_numerical": u_max_num,
        "u_max_rel_error": u_max_err,
        "geometry": "axisymmetric_wedge_pipe",
        "validating": validating,
        "openfoam_mode": _s().openfoam_mode.value,
    }
    return publish(path, ok(summary, data=data, warnings=warnings))


def _attach_mass_balance(case_dir: Path, result: dict[str, Any]) -> dict[str, Any]:
    """Add latest inlet/outlet flux and relative mass-balance error."""
    mass = mass_balance_for_case(case_dir)
    data = result.get("data")
    if not isinstance(data, dict):
        data = {}
        result["data"] = data
    data["mass_balance"] = mass
    data["inlet_phi"] = mass.get("inlet_phi")
    data["outlet_phi"] = mass.get("outlet_phi")
    data["mass_balance_rel_error"] = mass.get("relative")
    relative = mass.get("relative")
    inlet = mass.get("inlet_phi")
    outlet = mass.get("outlet_phi")
    summary = result.get("summary")
    if (
        isinstance(summary, str)
        and isinstance(relative, float)
        and isinstance(inlet, (int, float))
        and isinstance(outlet, (int, float))
    ):
        result["summary"] = (
            f"{summary} Inlet flux {inlet:.6g}, outlet flux {outlet:.6g}, "
            f"relative mass-balance error {relative:.3g}."
        )
    return result


def _store_validation(case_dir: Path, result: dict[str, Any]) -> dict[str, Any]:
    """Write the full comparison to <case>/validation.json and return it.

    A ``circular_pipe_3d`` result can list thousands of per-cell ``points``.
    The file keeps that list. The returned copy drops it so the MCP client
    receives the summary, the scalar fields, and ``radial_bins``.
    """
    data = result.get("data")
    if not isinstance(data, dict):
        data = {}
        result["data"] = data
    dest = case_dir / "validation.json"
    data["validation_path"] = str(dest)
    try:
        dest.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    except (OSError, TypeError, ValueError) as exc:
        warnings = result.get("warnings")
        if not isinstance(warnings, list):
            warnings = []
            result["warnings"] = warnings
        warnings.append(f"Could not write {dest.name}: {exc}")
    summary_path = write_validation_summary(case_dir, result)
    if summary_path is None:
        warnings = result.get("warnings")
        if not isinstance(warnings, list):
            warnings = []
            result["warnings"] = warnings
        warnings.append("Could not write validation_summary.json.")
    return _client_validation_result(result)


def _client_validation_result(result: dict[str, Any]) -> dict[str, Any]:
    """Drop per-cell points from a circular_pipe_3d client response.

    Planar and wedge results are returned unchanged. The file on disk
    already holds the full result, including ``points``.
    """
    data = result.get("data")
    if not isinstance(data, dict) or data.get("geometry") != "circular_pipe_3d":
        return result
    points = data.get("points")
    if not isinstance(points, list):
        return result
    client = dict(result)
    client_data = dict(data)
    count = len(points)
    del client_data["points"]
    path = client_data.get("validation_path") or "validation.json"
    note = f"Full per-cell data ({count} points) is in {path}."
    client_data["points_omitted"] = count
    client_data["points_note"] = note
    warnings = result.get("warnings")
    client["warnings"] = [*warnings, note] if isinstance(warnings, list) else [note]
    client["data"] = client_data
    return client


_PARAVIEW_CANDIDATES = (
    "ParaView",
    "ParaView-6.2.0",
    "/Applications/ParaView-6.2.0.app",
    "/Applications/ParaView.app",
)


def _paraview_candidates() -> list[str]:
    """App names or paths for `open -a`, PARAVIEW_APP first when set."""
    import os

    ordered: list[str] = []
    from_env = os.environ.get("PARAVIEW_APP", "").strip()
    if from_env:
        ordered.append(from_env)
    ordered.extend(_PARAVIEW_CANDIDATES)
    unique: list[str] = []
    seen: set[str] = set()
    for candidate in ordered:
        if candidate in seen:
            continue
        seen.add(candidate)
        unique.append(candidate)
    return unique


def _first_vtk_file(vtk_dir: Path) -> Path | None:
    """First .vtk or .vtu file under the VTK directory, by path."""
    if not vtk_dir.is_dir():
        return None
    matches = [
        path
        for path in vtk_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in {".vtk", ".vtu"}
    ]
    matches.sort(key=lambda path: path.as_posix())
    return matches[0] if matches else None


def _ensure_foam_file(case_dir: Path, case_name: str) -> tuple[Path | None, str | None]:
    """Touch an empty <case>/<name>.foam marker. Return the path, or a warning."""
    foam = case_dir / f"{case_name}.foam"
    try:
        foam.touch(exist_ok=True)
    except OSError as exc:
        return None, f"The .foam file could not be created ({exc})."
    return foam, None


def _show_mesh_script() -> Path:
    """Repo script that loads a .foam file and shows a wireframe in a solid color."""
    return Path(__file__).resolve().parents[3] / "scripts" / "show_mesh.py"


def _gui_binary_from_app(app: Path) -> Path | None:
    binary = app / "Contents" / "MacOS" / "paraview"
    if binary.is_file():
        return binary
    return None


def _paraview_gui_executable() -> Path | None:
    """ParaView GUI binary. Contents/bin/paraview is not in the 6.2.0 bundle."""
    import os

    raw = os.environ.get("PARAVIEW_APP", "").strip()
    checked: list[Path] = []
    if raw:
        candidate = Path(raw)
        if candidate.is_file():
            return candidate
        if candidate.suffix == ".app":
            checked.append(candidate)
        else:
            checked.append(Path("/Applications") / f"{raw}.app")
    checked.extend(
        (
            Path("/Applications/ParaView-6.2.0.app"),
            Path("/Applications/ParaView.app"),
        )
    )
    seen: set[Path] = set()
    for app in checked:
        if app in seen:
            continue
        seen.add(app)
        found = _gui_binary_from_app(app)
        if found is not None:
            return found
    return None


def _open_paraview_script(target: Path) -> tuple[bool, list[str], str | None]:
    """Start the GUI on show_mesh.py. Return opened, argv, and a warning.

    The foam path is VCFD_PARAVIEW_FOAM because ParaView 6.2 rejects a
    filename beside --script. The process is detached so this call can return.
    """
    import os

    if target.suffix.lower() != ".foam":
        return False, [], None
    binary = _paraview_gui_executable()
    script = _show_mesh_script()
    if binary is None or not script.is_file():
        return False, [], None
    # /Applications/ParaView-6.2.0.app/Contents/MacOS/paraview --script=<show_mesh.py>
    command = [str(binary), f"--script={script}"]
    env = os.environ.copy()
    env["VCFD_PARAVIEW_FOAM"] = str(target)
    try:
        proc = subprocess.Popen(
            command,
            env=env,
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        return False, command, f"ParaView mesh script did not start ({exc})."
    try:
        code = proc.wait(timeout=0.4)
    except subprocess.TimeoutExpired:
        return True, command, None
    if code == 0:
        return False, command, "ParaView mesh script exited immediately."
    return False, command, f"ParaView mesh script did not start (exit {code})."


def _open_paraview(target: Path) -> tuple[bool, list[str], str | None]:
    """Try ParaView apps in order. Return opened, tried candidates, and a warning."""
    tried: list[str] = []
    last_detail = "open failed"
    for candidate in _paraview_candidates():
        tried.append(candidate)
        try:
            proc = subprocess.run(
                ["open", "-a", candidate, str(target)],
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError as exc:
            last_detail = str(exc)
            continue
        if proc.returncode == 0:
            return True, tried, None
        last_detail = (proc.stderr or proc.stdout or "open failed").strip()
    return False, tried, f"ParaView was not launched ({last_detail})."


def _export_for_paraview_now(
    case_name: str,
    make_zip: bool = True,
    upload_s3: bool = True,
    open_paraview: bool = False,
) -> dict[str, Any]:
    """Export case for ParaView (foamToVTK + zip).

    When VCFD_S3_BUCKET is configured and upload_s3 is true, uploads the zip to
    S3 and returns a time-limited presigned HTTPS download URL for the Mac.

    When open_paraview is true, or VCFD_AUTO_OPEN_PARAVIEW=1, a successful
    export opens `<case>/<case_name>.foam`. It prefers the ParaView 6.2 GUI
    binary ``--script`` ``scripts/show_mesh.py`` so the mesh is a wireframe
    in a solid color. The foam path is ``VCFD_PARAVIEW_FOAM`` because ``--script`` cannot
    take a filename. If that launch fails, it falls back to ``open -a`` using
    PARAVIEW_APP, ParaView, ParaView-6.2.0, /Applications/ParaView-6.2.0.app,
    and /Applications/ParaView.app. If the .foam file cannot be created, it
    opens the first .vtk or .vtu file under VTK instead. The default does not
    launch anything.
    """
    try:
        path = _existing_case(case_name)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))
    settings = _s()
    classified = classify_working_case(settings, path)
    repo = repo_root_for(settings)
    client_export = classified.is_private_client and bool(classified.client_id)
    if client_export:
        if path.resolve() == repo or path.resolve().is_relative_to(repo):
            return fail(
                "Private client cases must stay outside the repository. "
                "Refusing to export client files into git working files."
            )
        try:
            mapping_for_case(settings, path)
        except (ClassificationError, ClientConfigError, ValueError) as exc:
            return fail(str(exc))
    result = _r().run(path, ["foamToVTK"])
    vtk_dir = path / "VTK"
    zip_path = None
    n_curle = 0
    if make_zip:
        zip_path = path.parent / f"{case_name}_paraview.zip"
        if client_export:
            zip_resolved = zip_path.resolve()
            if zip_resolved == repo or zip_resolved.is_relative_to(repo):
                return fail(
                    "Refusing to write a client ParaView zip into the repository."
                )
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            # Include OpenFOAM case essentials, VTK, and Curle observer files.
            patterns = (
                "0/**/*",
                "constant/**/*",
                "system/**/*",
                "VTK/**/*",
                "postProcessing/**/*",
            )
            for pattern in patterns:
                for f in path.glob(pattern):
                    if f.is_file():
                        zf.write(f, arcname=str(f.relative_to(path.parent)))
                        if f.name.startswith("observer"):
                            n_curle += 1
            for t in case_ops.time_directories(path):
                if t in {"0", "0.orig"}:
                    continue
                for f in (path / t).rglob("*"):
                    if f.is_file():
                        zf.write(f, arcname=str(f.relative_to(path.parent)))

    s3_info: dict[str, Any] | None = None
    s3_warnings: list[str] = []
    bucket = None
    try:
        bucket = s3_bucket_for_case(settings, path)
    except (ClassificationError, ClientConfigError, ValueError) as exc:
        if upload_s3:
            return fail(str(exc))
    if make_zip and zip_path and upload_s3 and bucket:
        try:
            from vcfd.mcp_server.s3_export import upload_paraview_zip

            s3_info = upload_paraview_zip(
                zip_path,
                bucket=bucket,
                prefix=settings.s3_prefix,
                region=settings.s3_region,
                case_name=case_name,
                presign_expiry_sec=settings.s3_presign_expiry_sec,
            )
        except Exception as exc:
            s3_warnings.append(f"S3 upload failed: {exc}")

    parts = [
        f"Exported '{case_name}' for ParaView.",
        f"VTK dir: {vtk_dir}." if vtk_dir.exists() else "",
        f"Zip package: {zip_path}." if zip_path else "",
        f"Packed {n_curle} Curle observer files." if n_curle else "",
    ]
    if s3_info and s3_info.get("presigned_url"):
        hours = max(1, int((s3_info.get("presign_expiry_sec") or 3600) / 3600))
        parts.append(
            f"Uploaded to {s3_info['s3_uri']}. "
            f"Download on your Mac with the presigned URL (valid about {hours} hour(s)), "
            f"or run: ./scripts/fetch_paraview_from_s3.sh --case {case_name}"
        )
    elif s3_info:
        parts.append(f"Uploaded to {s3_info['s3_uri']}.")
    elif bucket and upload_s3 and not s3_info:
        parts.append("S3 upload was requested but did not complete.")
    else:
        parts.append(
            "Open the case or VTK files in ParaView on your Mac "
            "(or enable VCFD_S3_BUCKET for automatic cloud export)."
        )
    warnings = list(s3_warnings)
    paraview_opened = False
    paraview_tried: list[str] = []
    paraview_target: str | None = None
    paraview_command: list[str] | None = None
    if result.ok:
        foam, foam_warning = _ensure_foam_file(path, case_name)
        if foam_warning:
            warnings.append(foam_warning)
        if open_paraview or settings.auto_open_paraview:
            target = foam if foam is not None else _first_vtk_file(vtk_dir)
            if target is None:
                warnings.append(
                    "ParaView was not launched because no .foam, .vtk, or .vtu file was available."
                )
            else:
                paraview_target = str(target)
                script_warning = None
                if target.suffix.lower() == ".foam":
                    opened, command, script_warning = _open_paraview_script(target)
                    if opened:
                        paraview_opened = True
                        paraview_command = command
                        paraview_tried = command
                        parts.append(f"Opened ParaView on {target} in wireframe, solid color.")
                    elif script_warning:
                        warnings.append(script_warning)
                if not paraview_opened:
                    paraview_opened, paraview_tried, launch_warning = _open_paraview(target)
                    if paraview_opened:
                        paraview_command = ["open", "-a", paraview_tried[-1], str(target)]
                        parts.append(f"Opened ParaView on {target}.")
                    else:
                        if script_warning:
                            warnings.append(script_warning)
                        if launch_warning:
                            warnings.append(launch_warning)
    summary = " ".join(p for p in parts if p)

    data: dict[str, Any] = {
        "vtk_dir": str(vtk_dir) if vtk_dir.exists() else None,
        "zip_path": str(zip_path) if zip_path else None,
        "case_path": str(path),
        "s3": s3_info,
        "download_url": (s3_info or {}).get("presigned_url"),
        "s3_uri": (s3_info or {}).get("s3_uri"),
        "curle_files": n_curle,
        "paraview_opened": paraview_opened,
        "paraview_tried": paraview_tried,
        "paraview_target": paraview_target,
        "paraview_command": paraview_command,
    }
    if not result.ok:
        warnings.append("foamToVTK non-zero exit")
        return fail(
            summary if s3_info else "foamToVTK reported an error; package may still be usable.",
            data={**data, "output_tail": result.stdout[-1500:]},
            warnings=warnings,
        )
    return ok(summary, data=data, warnings=warnings)


@mcp.tool
def export_for_paraview(
    case_name: str,
    make_zip: bool = True,
    upload_s3: bool = True,
    open_paraview: bool = False,
) -> dict[str, Any]:
    """Export case for ParaView (foamToVTK + zip).

    When VCFD_S3_BUCKET is configured and upload_s3 is true, uploads the zip to
    S3 and returns a time-limited presigned HTTPS download URL for the Mac.
    The export returns an operation_id; poll get_operation_status.
    """
    try:
        _existing_case(case_name)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))

    def work(progress: Any) -> dict[str, Any]:
        progress("exporting")
        return _export_for_paraview_now(
            case_name,
            make_zip=make_zip,
            upload_s3=upload_s3,
            open_paraview=open_paraview,
        )

    return _defer(
        kind="export_for_paraview",
        key=f"export:{case_name}:{int(make_zip)}:{int(upload_s3)}",
        step="exporting",
        work=work,
        meta={"case_name": case_name},
    )


@mcp.tool
def visualize_case(
    case_dir: str,
    field: str = "U",
    component: str = "Magnitude",
    filters: list[str] | None = None,
    mode: str = "gui",
    camera: str = "isometric",
    slice_axis: str = "z",
    time_step: str = "latest",
    output_name: str | None = None,
    preset: str | None = None,
) -> dict[str, Any]:
    """Write a ParaView view script and open the GUI or render a batch PNG.

    case_dir is path-jailed to the workspace or repository. field defaults to U
    and component defaults to Magnitude. filters defaults to ["slice"]; allowed
    names are slice, streamlines, glyph, and plot_over_line. mode="gui" launches
    paraview --script=<script> without waiting. mode="batch" runs pvbatch and
    writes figures/<output_name>.png, plus a CSV profile when plot_over_line is
    requested. Mock mode writes the script and placeholder figures without
    ParaView. preset="deliverables" writes the three-PNG publication bundle
    under renders/ instead of a single figures/ view.
    """
    if preset is not None and preset != "":
        try:
            chosen = validate_preset(preset)
        except ValueError as exc:
            return fail(str(exc))
        if chosen == "deliverables":
            def capture(progress: Any) -> dict[str, Any]:
                progress("rendering")
                return write_paraview_capture(
                    _s(),
                    case_dir=case_dir,
                    preset="deliverables",
                    time_step=time_step,
                )

            return _defer(
                kind="visualize_case",
                key=f"visualize:{case_dir}:deliverables:{time_step}",
                step="rendering",
                work=capture,
                meta={"case_dir": case_dir, "preset": "deliverables"},
            )
    if mode == "batch":
        def render(progress: Any) -> dict[str, Any]:
            progress("rendering")
            return write_visualize_case(
                _s(),
                case_dir=case_dir,
                field=field,
                component=component,
                filters=filters,
                mode=mode,
                camera=camera,
                slice_axis=slice_axis,
                time_step=time_step,
                output_name=output_name,
            )

        return _defer(
            kind="visualize_case",
            key=f"visualize:{case_dir}:{field}:{output_name or 'view'}",
            step="rendering",
            work=render,
            meta={"case_dir": case_dir, "mode": mode},
        )
    return write_visualize_case(
        _s(),
        case_dir=case_dir,
        field=field,
        component=component,
        filters=filters,
        mode=mode,
        camera=camera,
        slice_axis=slice_axis,
        time_step=time_step,
        output_name=output_name,
    )


@mcp.tool
def paraview_capture(
    case_dir: str,
    preset: str = "deliverables",
    output_dir: str | None = None,
    time_step: str = "latest",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Render a ParaView PNG preset for a solved case.

    preset="deliverables" writes velocity_slice.png, pressure_slice.png, and
    mesh_overview.png at 1920x1080. The default output directory is
    <case>/renders/. Missing U or p skips that slice and records a warning.
    output_dir is jailed to the case directory. Mock mode writes placeholder
    PNGs and the real pvbatch script. dry_run writes the script and reports
    planned paths without rendering.
    """
    if dry_run:
        return write_paraview_capture(
            _s(),
            case_dir=case_dir,
            preset=preset,
            output_dir=output_dir,
            time_step=time_step,
            dry_run=True,
            jail_output=True,
        )

    def work(progress: Any) -> dict[str, Any]:
        progress("rendering")
        return write_paraview_capture(
            _s(),
            case_dir=case_dir,
            preset=preset,
            output_dir=output_dir,
            time_step=time_step,
            dry_run=False,
            jail_output=True,
        )

    return _defer(
        kind="paraview_capture",
        key=f"capture:{case_dir}:{preset}:{time_step}",
        step="rendering",
        work=work,
        meta={"case_dir": case_dir, "preset": preset},
    )


def _latest_solver_job_log(case_name: str) -> tuple[str | None, str | None]:
    """Return the newest solve-job log text and solver name for a case."""
    for job in _j().list_jobs(case_name):
        action = job.meta.get("action") if isinstance(job.meta, dict) else None
        solver = job.meta.get("solver") if isinstance(job.meta, dict) else None
        if action not in {None, "solve"} and solver is None:
            continue
        if not job.log_path:
            continue
        path = Path(job.log_path)
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if not text.strip():
            continue
        if "Solving for" not in text and "Time = " not in text:
            continue
        name = solver if isinstance(solver, str) and solver else None
        return text, name
    return None, None


def _build_run_artifacts_now(case_name: str) -> dict[str, Any]:
    """Write residuals, continuity, profile, and mesh-convergence files.

    Inspects a solved workspace case and writes ``analysis/residuals.csv``,
    ``analysis/continuity.csv``, ``analysis/profile.csv``,
    ``analysis/mesh_convergence.json``, ``analysis/residuals.svg``, and
    ``analysis/profile.svg`` when profile data exists. Profile rows come
    from ``validation.json``, ``validation_summary.json``, latest-time
    ``postProcessing`` radial ``.xy`` samples, or ``figures/*_profile.csv``.
    If none of those have profile data, the tool says so and does not write
    a header-only ``profile.csv``. Missing optional inputs are recorded as
    notes; the tool still writes what it can.
    """
    try:
        path = _existing_case(case_name)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))
    extra_log, extra_solver = _latest_solver_job_log(case_name)
    if extra_solver is None:
        meta = case_ops.read_meta(path)
        solver = meta.get("solver")
        extra_solver = solver if isinstance(solver, str) and solver else None
    try:
        payload = write_run_artifacts(
            path,
            extra_solver_log=extra_log,
            extra_solver_name=extra_solver,
        )
    except OSError as exc:
        return fail(f"Could not write analysis artifacts for '{case_name}': {exc}")
    notes = payload.get("notes") or []
    mass = payload.get("mass_balance") or {}
    relative = mass.get("relative")
    mass_txt = (
        f" Mass-balance relative imbalance {relative:.3g}."
        if isinstance(relative, float)
        else " Mass balance was not available."
    )
    iterations = payload.get("iterations")
    iter_txt = f"{iterations} iterations" if iterations is not None else "unknown iterations"
    profile_rows = payload.get("profile_rows") or 0
    if profile_rows:
        profile_txt = f" Profile rows {profile_rows}."
    else:
        profile_txt = (
            " Profile data was not available, so analysis/profile.csv was not written."
        )
    summary = (
        f"Wrote analysis artifacts for '{case_name}' under analysis/. "
        f"{iter_txt}.{mass_txt}{profile_txt}"
    )
    warnings = [note for note in notes if isinstance(note, str)]
    return ok(summary, data=payload, warnings=warnings)


@mcp.tool
def build_run_artifacts(case_name: str) -> dict[str, Any]:
    """Write residuals, continuity, profile, and mesh-convergence files.

    The write returns an operation_id; poll get_operation_status.
    """
    try:
        _existing_case(case_name)
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))

    def work(progress: Any) -> dict[str, Any]:
        progress("writing analysis")
        return _build_run_artifacts_now(case_name)

    return _defer(
        kind="build_run_artifacts",
        key=f"artifacts:{case_name}",
        step="writing analysis",
        work=work,
        meta={"case_name": case_name},
    )


@mcp.tool
def archive_case_results(
    case_dir: str,
    project_name: str,
    run_label: str = "voice_run",
    run_date: str | None = None,
    summary_notes: str = "",
    open_pr: bool = True,
    auto_merge: bool = False,
    confirm: bool = False,
    deliverables: bool = False,
) -> dict[str, Any]:
    """Archive a compact results bundle under cases/projects/<project>/results/.

    confirm defaults to false: return a preview of the destination, files,
    sizes, skipped heavy artifacts, gitignore exceptions, and the branch/PR
    plan. Nothing is written. confirm=true writes RESULTS.md and the
    allow-listed files. open_pr=true then creates branch
    results/<project>/<date>_<label> in an isolated git worktree and a GitHub
    PR against master, without switching the caller's checkout.
    Confirm reuses the same results branch and returns an existing pull
    request instead of failing because that branch already exists.
    auto_merge=true requests squash auto-merge after the PR is opened.
    deliverables=true also writes HANDOFF.md and REPORT.pdf into the
    archived results directory. Heavy time directories, VTK, processor
    folders, and oversized files are never copied.
    confirm=false stays a fast preview. confirm=true returns an
    operation_id; poll get_operation_status for the commit SHA, push
    status, and pull request.
    """
    if not confirm:
        return write_archive_case_results(
            _s(),
            case_dir=case_dir,
            project_name=project_name,
            run_label=run_label,
            run_date=run_date,
            summary_notes=summary_notes,
            open_pr=open_pr,
            auto_merge=auto_merge,
            confirm=False,
            deliverables=deliverables,
        )

    # Fast local checks only. Branch lookup and git ls-remote stay in the operation.
    from vcfd.archive import build_plan as build_archive_plan
    from vcfd.archive import validate_run_date
    from vcfd.publication import guard_archive_publication

    if not isinstance(confirm, bool):
        return fail("confirm must be true or false.")
    try:
        resolved_date = validate_run_date(run_date)
        plan = build_archive_plan(
            _s(),
            case_dir=case_dir,
            project_name=project_name,
            run_label=run_label,
            run_date=resolved_date,
            summary_notes=summary_notes,
            open_pr=open_pr,
            auto_merge=auto_merge,
            deliverables=deliverables,
        )
        guard_archive_publication(
            _s(),
            case_dir=plan.case_dir,
            project_name=plan.project_name,
        )
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))

    def work(progress: Any) -> dict[str, Any]:
        progress("archiving")
        return write_archive_case_results(
            _s(),
            case_dir=case_dir,
            project_name=project_name,
            run_label=run_label,
            run_date=resolved_date,
            summary_notes=summary_notes,
            open_pr=open_pr,
            auto_merge=auto_merge,
            confirm=True,
            deliverables=deliverables,
            progress=progress,
        )

    return _defer(
        kind="archive_case_results",
        key=f"archive:{project_name}:{resolved_date}:{run_label}",
        step="archiving",
        work=work,
        meta={
            "project_name": project_name,
            "run_label": run_label,
            "run_date": resolved_date,
            "case_dir": case_dir,
        },
    )


@mcp.tool
def upload_client_inputs(
    client_id: str,
    case_name: str,
    source_dir: str,
    confirm: bool = False,
) -> dict[str, Any]:
    """Upload client input files to that client's mapped private S3 bucket.

    confirm defaults to false and returns a preview. Files stay out of git.
    confirm=true returns an operation_id; poll get_operation_status.
    """
    if not confirm:
        return write_upload_client_inputs(
            _s(),
            client_id=client_id,
            case_name=case_name,
            source_dir=source_dir,
            confirm=False,
        )

    def work(progress: Any) -> dict[str, Any]:
        progress("uploading")
        return write_upload_client_inputs(
            _s(),
            client_id=client_id,
            case_name=case_name,
            source_dir=source_dir,
            confirm=True,
        )

    return _defer(
        kind="upload_client_inputs",
        key=f"upload:{client_id}:{case_name}",
        step="uploading",
        work=work,
        meta={"client_id": client_id, "case_name": case_name},
    )


@mcp.tool
def fetch_client_inputs(
    client_id: str,
    case_name: str,
    confirm: bool = False,
) -> dict[str, Any]:
    """Download client inputs from the mapped bucket into the client working directory.

    confirm defaults to false and returns a preview.
    confirm=true returns an operation_id; poll get_operation_status.
    """
    if not confirm:
        return write_fetch_client_inputs(
            _s(),
            client_id=client_id,
            case_name=case_name,
            confirm=False,
        )

    def work(progress: Any) -> dict[str, Any]:
        progress("fetching")
        return write_fetch_client_inputs(
            _s(),
            client_id=client_id,
            case_name=case_name,
            confirm=True,
        )

    return _defer(
        kind="fetch_client_inputs",
        key=f"fetch:{client_id}:{case_name}",
        step="fetching",
        work=work,
        meta={"client_id": client_id, "case_name": case_name},
    )


@mcp.tool
def apply_client_inputs(
    client_id: str,
    case_name: str,
    confirm: bool = False,
) -> dict[str, Any]:
    """Copy fetched client inputs into the private case under client_inputs/.

    confirm defaults to false and returns a preview. The case must already
    exist as private_client work for this client_id.
    confirm=true returns an operation_id; poll get_operation_status.
    """
    if not confirm:
        return write_apply_client_inputs(
            _s(),
            client_id=client_id,
            case_name=case_name,
            confirm=False,
        )

    def work(progress: Any) -> dict[str, Any]:
        progress("applying inputs")
        return write_apply_client_inputs(
            _s(),
            client_id=client_id,
            case_name=case_name,
            confirm=True,
        )

    return _defer(
        kind="apply_client_inputs",
        key=f"apply:{client_id}:{case_name}",
        step="applying inputs",
        work=work,
        meta={"client_id": client_id, "case_name": case_name},
    )


@mcp.tool
def archive_client_results(
    case_name: str,
    client_id: str,
    run_label: str = "client_run",
    run_date: str | None = None,
    summary_notes: str = "",
    deliverables: bool = True,
    include_latest_time: bool = False,
    confirm: bool = False,
) -> dict[str, Any]:
    """Archive client results and deliverables to the client's mapped S3 bucket.

    confirm defaults to false and returns a preview. Never writes into
    cases/projects, never calls git or gh, and leaves local working files.
    confirm=true returns an operation_id; poll get_operation_status.
    """
    if not confirm:
        return write_archive_client_results(
            _s(),
            case_name=case_name,
            client_id=client_id,
            run_label=run_label,
            run_date=run_date,
            summary_notes=summary_notes,
            deliverables=deliverables,
            include_latest_time=include_latest_time,
            confirm=False,
        )

    def work(progress: Any) -> dict[str, Any]:
        progress("archiving client results")
        return write_archive_client_results(
            _s(),
            case_name=case_name,
            client_id=client_id,
            run_label=run_label,
            run_date=run_date,
            summary_notes=summary_notes,
            deliverables=deliverables,
            include_latest_time=include_latest_time,
            confirm=True,
        )

    return _defer(
        kind="archive_client_results",
        key=f"client-archive:{client_id}:{case_name}:{run_label}",
        step="archiving client results",
        work=work,
        meta={"client_id": client_id, "case_name": case_name, "run_label": run_label},
    )


def _pipe_from_params(params: dict[str, Any]) -> PipeParams | None:
    try:
        return PipeParams(
            radius=float(params["radius"]),
            length=float(params["length"]),
            viscosity=float(params["viscosity"]),
            density=float(params["density"]),
            bulk_velocity=float(params["bulk_velocity"]),
        )
    except (KeyError, TypeError, ValueError):
        return None


def main() -> None:
    """CLI entry: stdio by default; HTTP when VCFD_TRANSPORT=http."""
    import os
    import sys

    settings = _init()
    transport = os.environ.get("VCFD_TRANSPORT", "stdio").lower()
    if transport in {"http", "streamable-http", "sse"}:
        # Optional simple bearer check via middleware is environment-specific;
        # document VCFD_AUTH_TOKEN for reverse proxy / gateway validation.
        if settings.auth_token:
            print(
                "Note: set reverse proxy or MCP client Authorization "
                "header to match VCFD_AUTH_TOKEN.",
                file=sys.stderr,
            )
        mcp.run(
            transport="streamable-http" if transport == "http" else transport,
            host=settings.host,
            port=settings.port,
        )
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
