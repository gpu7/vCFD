"""Parameterized ParaView views for a solved OpenFOAM case.

Writes a ParaView Python script under ``<case>/figures/``, ensures the
``.foam`` marker exists, then either launches the GUI or runs ``pvbatch``.
Mock OpenFOAM mode writes the real script plus placeholder PNG/CSV files
and records the argv that would run. No ParaView install is required.
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import struct
import subprocess
import zlib
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from vcfd.archive import infer_repo_root, resolve_archive_case_dir
from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server.responses import fail, ok

FIELD_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,31}$")
OUTPUT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
TIME_STEP_RE = re.compile(r"^[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?$")
PARAVIEW_APP_RE = re.compile(r"^ParaView-(.+)\.app$", re.IGNORECASE)

ALLOWED_COMPONENTS = frozenset({"Magnitude", "X", "Y", "Z"})
ALLOWED_FILTERS = ("slice", "streamlines", "glyph", "plot_over_line")
ALLOWED_FILTER_SET = frozenset(ALLOWED_FILTERS)
ALLOWED_MODES = frozenset({"gui", "batch"})
ALLOWED_CAMERAS = frozenset({"isometric", "xy", "xz", "yz", "auto"})
ALLOWED_SLICE_AXES = frozenset({"x", "y", "z"})
DEFAULT_FILTERS = ("slice",)
VECTOR_FIELDS = frozenset({"U", "wallShearStress"})

BATCH_TIMEOUT_SEC = 180
APPLICATIONS_ROOT = Path("/Applications")

PopenFn = Callable[..., Any]
RunFn = Callable[..., Any]


class ParaViewNotFoundError(FileNotFoundError):
    """Raised when paraview or pvbatch cannot be resolved in non-mock mode."""


def validate_field(field: str) -> str:
    if not isinstance(field, str) or not FIELD_RE.match(field):
        raise ValueError(
            "Invalid field. Use a safe identifier matching "
            "^[A-Za-z][A-Za-z0-9_.-]{0,31}$, for example U, p, k, omega, nut, T, "
            "or wallShearStress."
        )
    return field


def validate_component(component: str) -> str:
    if component not in ALLOWED_COMPONENTS:
        allowed = ", ".join(sorted(ALLOWED_COMPONENTS))
        raise ValueError(f"Invalid component. Use one of: {allowed}.")
    return component


def validate_filters(filters: list[str] | None) -> list[str]:
    if filters is None:
        return list(DEFAULT_FILTERS)
    if not isinstance(filters, list):
        raise ValueError(
            "Invalid filters. Pass a list of names: slice, streamlines, glyph, plot_over_line."
        )
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in filters:
        if not isinstance(item, str) or item not in ALLOWED_FILTER_SET:
            allowed = ", ".join(ALLOWED_FILTERS)
            raise ValueError(f"Unknown filter {item!r}. Allowed filters: {allowed}.")
        if item not in seen:
            seen.add(item)
            cleaned.append(item)
    return cleaned


def validate_mode(mode: str) -> str:
    if mode not in ALLOWED_MODES:
        raise ValueError('Invalid mode. Use "gui" or "batch".')
    return mode


def validate_camera(camera: str) -> str:
    if camera not in ALLOWED_CAMERAS:
        allowed = ", ".join(sorted(ALLOWED_CAMERAS))
        raise ValueError(f"Invalid camera. Use one of: {allowed}.")
    return camera


def validate_slice_axis(slice_axis: str) -> str:
    if slice_axis not in ALLOWED_SLICE_AXES:
        raise ValueError('Invalid slice_axis. Use "x", "y", or "z".')
    return slice_axis


def validate_time_step(time_step: str) -> str:
    if time_step == "latest":
        return time_step
    if not isinstance(time_step, str) or not TIME_STEP_RE.match(time_step):
        raise ValueError(
            'Invalid time_step. Use "latest" or a numeric time string such as "100" or "0.5".'
        )
    return time_step


def validate_output_name(output_name: str) -> str:
    if not isinstance(output_name, str) or not OUTPUT_NAME_RE.match(output_name):
        raise ValueError(
            "Invalid output_name. Use 1–64 chars: letters, digits, underscore, hyphen; "
            "must start with alphanumeric."
        )
    return output_name


def default_output_name(field: str, filters: Sequence[str]) -> str:
    joined = "_".join(filters) if filters else "mesh"
    raw = f"view_{field}_{joined}"
    slug = re.sub(r"[^A-Za-z0-9_-]", "_", raw)
    if not slug or not slug[0].isalnum():
        slug = f"v{slug}"
    return slug[:64]


def ensure_foam_file(case_dir: Path) -> Path:
    """Create the empty ``<case_name>.foam`` marker if it is missing."""
    foam = case_dir / f"{case_dir.name}.foam"
    foam.touch(exist_ok=True)
    return foam


def _is_executable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def _version_key(app_name: str) -> tuple[int, ...]:
    match = PARAVIEW_APP_RE.match(app_name)
    if not match:
        return (0,)
    parts: list[int] = []
    for token in match.group(1).split("."):
        digits = "".join(ch for ch in token if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) if parts else (0,)


def _mac_app_binaries(app: Path, binary_name: str) -> list[Path]:
    """Return executable binary_name paths inside a ParaView.app bundle.

    Official macOS builds put the GUI at Contents/MacOS/paraview and pvbatch
    at Contents/bin/pvbatch. Check both locations and keep first-seen order.
    """
    found: list[Path] = []
    seen: set[Path] = set()
    for folder in ("MacOS", "bin"):
        binary = app / "Contents" / folder / binary_name
        if not _is_executable(binary):
            continue
        key = binary.resolve()
        if key in seen:
            continue
        seen.add(key)
        found.append(binary)
    return found


def mac_paraview_binaries(
    binary_name: str,
    *,
    applications_root: Path | None = None,
) -> list[Path]:
    """macOS ParaView app binaries, versioned bundles newest first, then ParaView.app.

    Each bundle is searched under Contents/MacOS and Contents/bin so pvbatch
    is found on real ParaView installs where it lives beside, not inside, MacOS.
    """
    root = applications_root if applications_root is not None else APPLICATIONS_ROOT
    found: list[Path] = []
    seen: set[Path] = set()
    versioned: list[tuple[tuple[int, ...], list[Path]]] = []
    if root.is_dir():
        for app in root.glob("ParaView-*.app"):
            binaries = _mac_app_binaries(app, binary_name)
            if binaries:
                versioned.append((_version_key(app.name), binaries))
        versioned.sort(key=lambda item: item[0], reverse=True)
        for _key, binaries in versioned:
            for path in binaries:
                resolved = path.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                found.append(path)
        for path in _mac_app_binaries(root / "ParaView.app", binary_name):
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            found.append(path)
    return found


def discover_paraview_binary(
    kind: str,
    *,
    explicit: str | None = None,
    applications_root: Path | None = None,
) -> str | None:
    """Return a paraview or pvbatch path, or None if none of the known locations exist.

    Order: explicit / VCFD_PARAVIEW_CMD or VCFD_PVBATCH_CMD, PATH, then macOS
    ``/Applications/ParaView-*.app`` (newest first) and ``ParaView.app``,
    checking both ``Contents/MacOS`` and ``Contents/bin``.
    """
    if kind not in {"paraview", "pvbatch"}:
        raise ValueError("kind must be 'paraview' or 'pvbatch'.")
    env_name = "VCFD_PARAVIEW_CMD" if kind == "paraview" else "VCFD_PVBATCH_CMD"
    requested = (explicit or os.environ.get(env_name) or "").strip()
    if requested:
        path = Path(requested).expanduser()
        if _is_executable(path):
            return str(path.resolve())
        found = shutil.which(requested)
        if found:
            return found
        raise ParaViewNotFoundError(
            f"{env_name} is set to '{requested}', but that executable was not found."
        )

    which = shutil.which(kind)
    if which:
        return which
    for candidate in mac_paraview_binaries(kind, applications_root=applications_root):
        return str(candidate)
    return None


def _color_association(field: str, component: str) -> tuple[str, str] | tuple[str, str, str]:
    if field in VECTOR_FIELDS or component != "Magnitude":
        chosen = component if component != "Magnitude" else "Magnitude"
        return ("CELLS", field, chosen)
    return ("CELLS", field)


def render_paraview_script(
    *,
    foam_path: Path,
    png_path: Path,
    csv_path: Path,
    field: str,
    component: str,
    filters: Sequence[str],
    mode: str,
    camera: str,
    slice_axis: str,
    time_step: str,
) -> str:
    """Return a ParaView ``paraview.simple`` script with literals embedded via repr()."""
    color = _color_association(field, component)
    vector_field = field if field in VECTOR_FIELDS else "U"
    lines = [
        "# Generated by vCFD visualize_case. Paths and names are Python literals.",
        "from paraview.simple import *",
        "",
        f"FOAM_PATH = {str(foam_path)!r}",
        f"PNG_PATH = {str(png_path)!r}",
        f"CSV_PATH = {str(csv_path)!r}",
        f"FIELD = {field!r}",
        f"COMPONENT = {component!r}",
        f"FILTERS = {list(filters)!r}",
        f"MODE = {mode!r}",
        f"CAMERA = {camera!r}",
        f"SLICE_AXIS = {slice_axis!r}",
        f"TIME_STEP = {time_step!r}",
        f"COLOR_BY = {color!r}",
        f"VECTOR_FIELD = {vector_field!r}",
        "",
        "reader = OpenFOAMReader(FileName=FOAM_PATH)",
        'reader.MeshRegions = ["internalMesh"]',
        "wanted = []",
        'for name in (FIELD, VECTOR_FIELD, "U", "p"):',
        "    if name not in wanted:",
        "        wanted.append(name)",
        "reader.CellArrays = wanted",
        "reader.PointArrays = wanted",
        "try:",
        "    reader.SkipZeroTime = 0",
        "except Exception:",
        "    pass",
        "try:",
        "    reader.UpdatePipelineInformation()",
        "except Exception:",
        "    pass",
        "UpdatePipeline()",
        "",
        "times = []",
        "try:",
        "    times = [float(value) for value in list(reader.TimestepValues)]",
        "except Exception:",
        "    times = []",
        'if TIME_STEP == "latest":',
        "    chosen_time = times[-1] if times else 0.0",
        "else:",
        "    chosen_time = float(TIME_STEP)",
        "try:",
        "    scene = GetAnimationScene()",
        "    scene.UpdateAnimationUsingDataTimeSteps()",
        "    scene.AnimationTime = chosen_time",
        "except Exception:",
        "    scene = None",
        'view = GetActiveViewOrCreate("RenderView")',
        "view.ViewTime = chosen_time",
        "UpdatePipeline(chosen_time)",
        "",
        "bounds = reader.GetDataInformation().GetBounds()",
        "xmin, xmax, ymin, ymax, zmin, zmax = [float(value) for value in bounds]",
        "if xmax < xmin or ymax < ymin or zmax < zmin:",
        "    xmin, xmax, ymin, ymax, zmin, zmax = -1.0, 1.0, -1.0, 1.0, -1.0, 1.0",
        "cx = 0.5 * (xmin + xmax)",
        "cy = 0.5 * (ymin + ymax)",
        "cz = 0.5 * (zmin + zmax)",
        "dx = max(xmax - xmin, 1.0e-9)",
        "dy = max(ymax - ymin, 1.0e-9)",
        "dz = max(zmax - zmin, 1.0e-9)",
        "diag = (dx * dx + dy * dy + dz * dz) ** 0.5",
        "longest = max(dx, dy, dz)",
        "",
        "def _color(display):",
        "    ColorBy(display, COLOR_BY)",
        "    display.SetScalarBarVisibility(view, True)",
        "    try:",
        "        display.RescaleTransferFunctionToDataRange(True, False)",
        "    except Exception:",
        "        lut = GetColorTransferFunction(FIELD)",
        "        try:",
        "            lut.RescaleTransferFunctionToDataRange(True, False)",
        "        except Exception:",
        "            pass",
        "",
        "shown = []",
        'if "slice" in FILTERS:',
        "    base = Show(reader, view)",
        '    base.Representation = "Outline"',
        "    try:",
        "        base.Opacity = 0.25",
        "    except Exception:",
        "        pass",
        "    slice_filter = Slice(Input=reader)",
        '    slice_filter.SliceType = "Plane"',
        "    slice_filter.SliceType.Origin = [cx, cy, cz]",
        '    if SLICE_AXIS == "x":',
        "        slice_filter.SliceType.Normal = [1.0, 0.0, 0.0]",
        '    elif SLICE_AXIS == "y":',
        "        slice_filter.SliceType.Normal = [0.0, 1.0, 0.0]",
        "    else:",
        "        slice_filter.SliceType.Normal = [0.0, 0.0, 1.0]",
        "    UpdatePipeline()",
        "    slice_display = Show(slice_filter, view)",
        '    slice_display.Representation = "Surface"',
        "    _color(slice_display)",
        "    shown.append(slice_filter)",
        "else:",
        "    base_display = Show(reader, view)",
        '    base_display.Representation = "Surface"',
        "    _color(base_display)",
        "",
        'if "streamlines" in FILTERS:',
        '    tracer = StreamTracer(Input=reader, SeedType="Line")',
        '    tracer.Vectors = ["CELLS", VECTOR_FIELD]',
        "    if dx >= dy and dx >= dz:",
        "        tracer.SeedType.Point1 = [xmin, cy, cz]",
        "        tracer.SeedType.Point2 = [xmax, cy, cz]",
        "    elif dy >= dx and dy >= dz:",
        "        tracer.SeedType.Point1 = [cx, ymin, cz]",
        "        tracer.SeedType.Point2 = [cx, ymax, cz]",
        "    else:",
        "        tracer.SeedType.Point1 = [cx, cy, zmin]",
        "        tracer.SeedType.Point2 = [cx, cy, zmax]",
        "    try:",
        "        tracer.SeedType.Resolution = 40",
        "    except Exception:",
        "        pass",
        "    try:",
        "        tracer.MaximumStreamlineLength = diag",
        "    except Exception:",
        "        pass",
        "    UpdatePipeline()",
        "    tracer_display = Show(tracer, view)",
        "    _color(tracer_display)",
        "    shown.append(tracer)",
        "",
        'if "glyph" in FILTERS:',
        "    glyph = Glyph(Input=reader)",
        '    glyph.GlyphType = "Arrow"',
        '    glyph.OrientationArray = ["CELLS", VECTOR_FIELD]',
        '    glyph.ScaleArray = ["CELLS", VECTOR_FIELD]',
        "    glyph.ScaleFactor = 0.05 * longest",
        "    try:",
        '        glyph.GlyphMode = "Every Nth Point"',
        "        glyph.Stride = 5",
        "    except Exception:",
        "        pass",
        "    UpdatePipeline()",
        "    glyph_display = Show(glyph, view)",
        "    _color(glyph_display)",
        "    shown.append(glyph)",
        "",
        "plot_over_line = None",
        'if "plot_over_line" in FILTERS:',
        "    plot_over_line = PlotOverLine(Input=reader)",
        "    if dx >= dy and dx >= dz:",
        "        plot_over_line.Point1 = [xmin, cy, cz]",
        "        plot_over_line.Point2 = [xmax, cy, cz]",
        "    elif dy >= dx and dy >= dz:",
        "        plot_over_line.Point1 = [cx, ymin, cz]",
        "        plot_over_line.Point2 = [cx, ymax, cz]",
        "    else:",
        "        plot_over_line.Point1 = [cx, cy, zmin]",
        "        plot_over_line.Point2 = [cx, cy, zmax]",
        "    UpdatePipeline()",
        "    shown.append(plot_over_line)",
    ]
    if mode == "batch" and "plot_over_line" in filters:
        lines.append("    SaveData(CSV_PATH, proxy=plot_over_line)")
    lines.extend(
        [
            "",
            "view.ResetCamera()",
            'if CAMERA == "xy":',
            "    view.CameraPosition = [cx, cy, cz + 1.8 * longest]",
            "    view.CameraFocalPoint = [cx, cy, cz]",
            "    view.CameraViewUp = [0.0, 1.0, 0.0]",
            'elif CAMERA == "xz":',
            "    view.CameraPosition = [cx, cy - 1.8 * longest, cz]",
            "    view.CameraFocalPoint = [cx, cy, cz]",
            "    view.CameraViewUp = [0.0, 0.0, 1.0]",
            'elif CAMERA == "yz":',
            "    view.CameraPosition = [cx + 1.8 * longest, cy, cz]",
            "    view.CameraFocalPoint = [cx, cy, cz]",
            "    view.CameraViewUp = [0.0, 0.0, 1.0]",
            'elif CAMERA == "isometric":',
            "    offset = 1.4 * longest",
            "    view.CameraPosition = [cx + offset, cy + offset, cz + offset]",
            "    view.CameraFocalPoint = [cx, cy, cz]",
            "    view.CameraViewUp = [0.0, 0.0, 1.0]",
            "view.ResetCamera()",
            "Render()",
        ]
    )
    if mode == "batch":
        lines.append("SaveScreenshot(PNG_PATH, view, ImageResolution=[1600, 900])")
    lines.append("")
    source = "\n".join(lines)
    ast.parse(source)
    return source


def placeholder_png_bytes() -> bytes:
    """Return a tiny valid 1x1 RGB PNG."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    raw = b"\x00\x20\x80\xc0"
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def write_placeholder_outputs(
    *,
    png_path: Path,
    csv_path: Path | None,
    field: str,
) -> None:
    png_path.write_bytes(placeholder_png_bytes())
    if csv_path is not None:
        csv_path.write_text(f"arc_length,{field}\n0.0,0.0\n1.0,0.0\n", encoding="utf-8")


def _command_for(mode: str, binary: str, script_path: Path) -> list[str]:
    if mode == "gui":
        return [binary, f"--script={script_path}"]
    return [binary, str(script_path)]


def _missing_binary_message(kind: str, script_path: Path) -> str:
    env_name = "VCFD_PARAVIEW_CMD" if kind == "paraview" else "VCFD_PVBATCH_CMD"
    return (
        f"{kind} was not found. Install ParaView or set {env_name} to the "
        f"{kind} executable. The view script is at {script_path} and can be run "
        f"manually. Mock mode (VCFD_OPENFOAM_MODE=mock) writes the script and "
        f"placeholder figures without ParaView."
    )


def visualize_case(
    settings: Settings,
    *,
    case_dir: str,
    field: str = "U",
    component: str = "Magnitude",
    filters: list[str] | None = None,
    mode: str = "gui",
    camera: str = "isometric",
    slice_axis: str = "z",
    time_step: str = "latest",
    output_name: str | None = None,
    popen: PopenFn | None = None,
    run: RunFn | None = None,
    applications_root: Path | None = None,
) -> dict[str, Any]:
    """Generate a ParaView view script and launch the GUI or run pvbatch."""
    try:
        field = validate_field(field)
        component = validate_component(component)
        resolved_filters = validate_filters(filters)
        mode = validate_mode(mode)
        camera = validate_camera(camera)
        slice_axis = validate_slice_axis(slice_axis)
        time_step = validate_time_step(time_step)
        if output_name is None or output_name == "":
            resolved_name = default_output_name(field, resolved_filters)
        else:
            resolved_name = validate_output_name(output_name)
        repo_root = infer_repo_root(settings.projects_root, settings.cases_root)
        extra_roots: list[Path] = []
        try:
            from vcfd.case_access import client_roots_for

            extra_roots = client_roots_for(settings)
        except Exception:
            extra_roots = [settings.client_cases_root]
        resolved_case = resolve_archive_case_dir(
            case_dir,
            cases_root=settings.cases_root,
            projects_root=settings.projects_root,
            repo_root=repo_root,
            extra_roots=extra_roots,
        )
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))

    figures = resolved_case / "figures"
    try:
        figures.mkdir(parents=True, exist_ok=True)
        foam_path = ensure_foam_file(resolved_case)
        script_path = figures / f"{resolved_name}.py"
        png_path = figures / f"{resolved_name}.png"
        csv_needed = "plot_over_line" in resolved_filters
        csv_path = figures / f"{resolved_name}_profile.csv" if csv_needed else None
        source = render_paraview_script(
            foam_path=foam_path,
            png_path=png_path,
            csv_path=csv_path or (figures / f"{resolved_name}_profile.csv"),
            field=field,
            component=component,
            filters=resolved_filters,
            mode=mode,
            camera=camera,
            slice_axis=slice_axis,
            time_step=time_step,
        )
        script_path.write_text(source, encoding="utf-8")
    except (OSError, SyntaxError, ValueError) as exc:
        return fail(f"Could not write the ParaView view script ({exc}).")

    mock = settings.openfoam_mode == OpenFOAMMode.MOCK
    kind = "paraview" if mode == "gui" else "pvbatch"
    explicit = settings.paraview_cmd if kind == "paraview" else settings.pvbatch_cmd
    data: dict[str, Any] = {
        "case_dir": str(resolved_case),
        "foam_path": str(foam_path),
        "script_path": str(script_path),
        "field": field,
        "component": component,
        "filters": resolved_filters,
        "mode": mode,
        "camera": camera,
        "slice_axis": slice_axis,
        "time_step": time_step,
        "output_name": resolved_name,
        "png_path": str(png_path) if mode == "batch" else None,
        "csv_path": str(csv_path) if mode == "batch" and csv_path is not None else None,
        "mock": mock,
    }

    try:
        binary = discover_paraview_binary(
            kind,
            explicit=explicit,
            applications_root=applications_root,
        )
    except ParaViewNotFoundError as exc:
        if mock:
            binary = None
        else:
            data["command"] = _command_for(mode, kind, script_path)
            return fail(str(exc), data=data)

    command_binary = binary or kind
    command = _command_for(mode, command_binary, script_path)
    data["command"] = command

    if mock:
        if mode == "batch":
            write_placeholder_outputs(png_path=png_path, csv_path=csv_path, field=field)
        summary = (
            f"Mock {mode} view for '{resolved_case.name}' colored by {field}. "
            f"Wrote {script_path.name} under figures/."
        )
        if mode == "batch":
            summary += f" Placeholder PNG: {png_path.name}."
            if csv_path is not None:
                summary += f" Placeholder CSV: {csv_path.name}."
        else:
            summary += " ParaView was not launched."
        return ok(summary, data=data)

    if binary is None:
        return fail(_missing_binary_message(kind, script_path), data=data)

    if mode == "gui":
        launcher = popen or subprocess.Popen
        try:
            proc = launcher(
                command,
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            return fail(
                f"ParaView did not start ({exc}). The view script is at {script_path}.",
                data=data,
            )
        data["pid"] = getattr(proc, "pid", None)
        summary = (
            f"Launched ParaView on '{resolved_case.name}' with {field} "
            f"({component}) and filters {', '.join(resolved_filters) or 'none'}."
        )
        return ok(summary, data=data)

    runner = run or subprocess.run
    try:
        proc = runner(
            command,
            capture_output=True,
            text=True,
            timeout=BATCH_TIMEOUT_SEC,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", "replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", "replace")
        data["stdout"] = stdout[-1500:]
        data["stderr"] = stderr[-1500:]
        return fail(
            f"pvbatch timed out after {BATCH_TIMEOUT_SEC} s. Script: {script_path}.",
            data=data,
        )
    except OSError as exc:
        return fail(
            f"pvbatch did not start ({exc}). The view script is at {script_path}.",
            data=data,
        )

    stdout = proc.stdout or ""
    stderr = proc.stderr or ""
    if proc.returncode != 0:
        data["stdout"] = stdout[-1500:]
        data["stderr"] = stderr[-1500:]
        data["returncode"] = proc.returncode
        return fail(
            f"pvbatch failed with exit {proc.returncode}. Script: {script_path}.",
            data=data,
        )
    if not png_path.is_file():
        data["stdout"] = stdout[-1500:]
        data["stderr"] = stderr[-1500:]
        return fail(
            f"pvbatch finished but {png_path} was not written. Script: {script_path}.",
            data=data,
        )
    if csv_path is not None and not csv_path.is_file():
        data["stdout"] = stdout[-1500:]
        data["stderr"] = stderr[-1500:]
        return fail(
            f"pvbatch finished but {csv_path} was not written. Script: {script_path}.",
            data=data,
        )
    summary = (
        f"Rendered a batch view of '{resolved_case.name}' colored by {field}. "
        f"PNG: {png_path}."
    )
    if csv_path is not None:
        summary += f" CSV profile: {csv_path}."
    return ok(summary, data=data)
