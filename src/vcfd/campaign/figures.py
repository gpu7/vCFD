"""Write pvbatch scripts and simple SVG charts for campaign figures."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from vcfd.campaign.logs import parse_solver_log

PVBATCH_PIPE_SLICE = '''\
# pvbatch script: axial Ux slice for the 3-D pipe. Run on openfoam-gpu.
from paraview.simple import *

case_foam = "{case_foam}"
out_png = "{out_png}"

reader = OpenFOAMReader(FileName=case_foam)
reader.MeshRegions = ["internalMesh"]
reader.CellArrays = ["U", "p"]
UpdatePipeline()

slice = Slice(Input=reader)
slice.SliceType = "Plane"
slice.SliceType.Origin = [5.0, 0.0, 0.0]
slice.SliceType.Normal = [0.0, 0.0, 1.0]
UpdatePipeline()

view = GetActiveViewOrCreate("RenderView")
view.ViewSize = [1200, 500]
display = Show(slice, view)
ColorBy(display, ("CELLS", "U", "X"))
display.SetScalarBarVisibility(view, True)
lut = GetColorTransferFunction("U")
lut.ApplyPreset("Cool to Warm", True)
lut.RescaleTransferFunction(0.0, 2.0)
view.ResetCamera()
view.CameraPosition = [5.0, 0.0, 4.0]
view.CameraFocalPoint = [5.0, 0.0, 0.0]
view.CameraViewUp = [0.0, 1.0, 0.0]
Render()
SaveScreenshot(out_png, view, ImageResolution=[1200, 500])
'''

PVBATCH_PIPE_OUTLET = '''\
# pvbatch script: outlet Ux profile at x = 9 m.
from paraview.simple import *

case_foam = "{case_foam}"
out_png = "{out_png}"

reader = OpenFOAMReader(FileName=case_foam)
reader.MeshRegions = ["internalMesh"]
reader.CellArrays = ["U"]
UpdatePipeline()

slice = Slice(Input=reader)
slice.SliceType = "Plane"
slice.SliceType.Origin = [9.0, 0.0, 0.0]
slice.SliceType.Normal = [1.0, 0.0, 0.0]
UpdatePipeline()

view = GetActiveViewOrCreate("RenderView")
view.ViewSize = [800, 800]
display = Show(slice, view)
ColorBy(display, ("CELLS", "U", "X"))
display.SetScalarBarVisibility(view, True)
lut = GetColorTransferFunction("U")
lut.RescaleTransferFunction(0.0, 2.0)
view.ResetCamera()
Render()
SaveScreenshot(out_png, view, ImageResolution=[800, 800])
'''


PVBATCH_AIRWAY_GEOMETRY = '''\
# pvbatch: airway mesh/geometry view. Idealized, illustrative geometry.
from paraview.simple import *
case_foam = "{case_foam}"
out_png = "{out_png}"
reader = OpenFOAMReader(FileName=case_foam)
reader.MeshRegions = ["internalMesh"]
UpdatePipeline()
view = GetActiveViewOrCreate("RenderView")
view.ViewSize = [1200, 800]
display = Show(reader, view)
display.Representation = "Surface With Edges"
view.ResetCamera()
view.CameraPosition = [0.08, -0.12, 0.08]
view.CameraFocalPoint = [0.0, 0.0, 0.08]
view.CameraViewUp = [0.0, 0.0, 1.0]
Render()
SaveScreenshot(out_png, view, ImageResolution=[1200, 800])
'''

PVBATCH_AIRWAY_SLICE = '''\
# pvbatch: velocity magnitude on the y=0 symmetry slice.
from paraview.simple import *
case_foam = "{case_foam}"
out_png = "{out_png}"
reader = OpenFOAMReader(FileName=case_foam)
reader.MeshRegions = ["internalMesh"]
reader.CellArrays = ["U", "p"]
UpdatePipeline()
slice_filter = Slice(Input=reader)
slice_filter.SliceType = "Plane"
slice_filter.SliceType.Origin = [0.0, 0.0, 0.08]
slice_filter.SliceType.Normal = [0.0, 1.0, 0.0]
UpdatePipeline()
view = GetActiveViewOrCreate("RenderView")
view.ViewSize = [1200, 800]
display = Show(slice_filter, view)
ColorBy(display, ("CELLS", "U", "Magnitude"))
display.SetScalarBarVisibility(view, True)
lut = GetColorTransferFunction("U")
lut.RescaleTransferFunction(0.0, 1.0)
view.ResetCamera()
view.CameraPosition = [0.0, -0.18, 0.08]
view.CameraFocalPoint = [0.0, 0.0, 0.08]
view.CameraViewUp = [0.0, 0.0, 1.0]
Render()
SaveScreenshot(out_png, view, ImageResolution=[1200, 800])
'''

PVBATCH_AIRWAY_CARINA = '''\
# pvbatch: vorticity magnitude near the carina.
from paraview.simple import *
case_foam = "{case_foam}"
out_png = "{out_png}"
reader = OpenFOAMReader(FileName=case_foam)
reader.MeshRegions = ["internalMesh"]
reader.CellArrays = ["U"]
UpdatePipeline()
grad = Gradient(Input=reader)
grad.ScalarArray = ["POINTS", "U"]
grad.ComputeVorticity = 1
UpdatePipeline()
slice_filter = Slice(Input=grad)
slice_filter.SliceType = "Plane"
slice_filter.SliceType.Origin = [0.0, 0.0, 0.100]
slice_filter.SliceType.Normal = [0.0, 1.0, 0.0]
UpdatePipeline()
view = GetActiveViewOrCreate("RenderView")
view.ViewSize = [1000, 800]
display = Show(slice_filter, view)
ColorBy(display, ("POINTS", "Vorticity", "Magnitude"))
display.SetScalarBarVisibility(view, True)
view.ResetCamera()
view.CameraPosition = [0.0, -0.08, 0.105]
view.CameraFocalPoint = [0.0, 0.0, 0.105]
view.CameraViewUp = [0.0, 0.0, 1.0]
Render()
SaveScreenshot(out_png, view, ImageResolution=[1000, 800])
'''


PVBATCH_INHALER_GEOMETRY = '''\
# pvbatch: inhaler mesh/geometry. Idealized, illustrative geometry.
from paraview.simple import *
case_foam = "{case_foam}"
out_png = "{out_png}"
reader = OpenFOAMReader(FileName=case_foam)
reader.MeshRegions = ["internalMesh"]
UpdatePipeline()
view = GetActiveViewOrCreate("RenderView")
view.ViewSize = [1200, 800]
display = Show(reader, view)
display.Representation = "Surface With Edges"
view.ResetCamera()
view.CameraPosition = [0.04, -0.04, 0.03]
view.CameraFocalPoint = [0.0, 0.0, 0.014]
view.CameraViewUp = [0.0, 0.0, 1.0]
Render()
SaveScreenshot(out_png, view, ImageResolution=[1200, 800])
'''

PVBATCH_INHALER_SLICE = '''\
# pvbatch: velocity magnitude on the chamber mid-plane.
from paraview.simple import *
case_foam = "{case_foam}"
out_png = "{out_png}"
reader = OpenFOAMReader(FileName=case_foam)
reader.MeshRegions = ["internalMesh"]
reader.CellArrays = ["U", "p"]
UpdatePipeline()
slice_filter = Slice(Input=reader)
slice_filter.SliceType = "Plane"
slice_filter.SliceType.Origin = [0.0, 0.0, 0.005]
slice_filter.SliceType.Normal = [0.0, 0.0, 1.0]
UpdatePipeline()
view = GetActiveViewOrCreate("RenderView")
view.ViewSize = [900, 900]
display = Show(slice_filter, view)
ColorBy(display, ("CELLS", "U", "Magnitude"))
display.SetScalarBarVisibility(view, True)
view.ResetCamera()
Render()
SaveScreenshot(out_png, view, ImageResolution=[900, 900])
'''

PVBATCH_INHALER_SWIRL = '''\
# pvbatch: vorticity magnitude in the swirl chamber.
from paraview.simple import *
case_foam = "{case_foam}"
out_png = "{out_png}"
reader = OpenFOAMReader(FileName=case_foam)
reader.MeshRegions = ["internalMesh"]
reader.CellArrays = ["U"]
UpdatePipeline()
grad = Gradient(Input=reader)
grad.ScalarArray = ["POINTS", "U"]
grad.ComputeVorticity = 1
UpdatePipeline()
slice_filter = Slice(Input=grad)
slice_filter.SliceType = "Plane"
slice_filter.SliceType.Origin = [0.0, 0.0, 0.005]
slice_filter.SliceType.Normal = [0.0, 0.0, 1.0]
UpdatePipeline()
view = GetActiveViewOrCreate("RenderView")
view.ViewSize = [900, 900]
display = Show(slice_filter, view)
ColorBy(display, ("POINTS", "Vorticity", "Magnitude"))
display.SetScalarBarVisibility(view, True)
view.ResetCamera()
Render()
SaveScreenshot(out_png, view, ImageResolution=[900, 900])
'''


def write_pvbatch_scripts(
    out_dir: Path, case_foam: str, study_id: str = "1"
) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    if str(study_id) == "3":
        paths = {
            "geometry": out_dir / "inhaler_geometry.py",
            "velocity_slice": out_dir / "inhaler_velocity_slice.py",
            "swirl": out_dir / "inhaler_swirl.py",
        }
        paths["geometry"].write_text(
            PVBATCH_INHALER_GEOMETRY.format(
                case_foam=case_foam, out_png=str(out_dir / "inhaler_geometry.png")
            ),
            encoding="utf-8",
        )
        paths["velocity_slice"].write_text(
            PVBATCH_INHALER_SLICE.format(
                case_foam=case_foam, out_png=str(out_dir / "inhaler_velocity_slice.png")
            ),
            encoding="utf-8",
        )
        paths["swirl"].write_text(
            PVBATCH_INHALER_SWIRL.format(
                case_foam=case_foam, out_png=str(out_dir / "inhaler_swirl.png")
            ),
            encoding="utf-8",
        )
        return {key: str(path) for key, path in paths.items()}
    if str(study_id) == "2":
        paths = {
            "geometry": out_dir / "airway_geometry.py",
            "velocity_slice": out_dir / "airway_velocity_slice.py",
            "carina_vorticity": out_dir / "airway_carina_vorticity.py",
        }
        paths["geometry"].write_text(
            PVBATCH_AIRWAY_GEOMETRY.format(
                case_foam=case_foam, out_png=str(out_dir / "airway_geometry.png")
            ),
            encoding="utf-8",
        )
        paths["velocity_slice"].write_text(
            PVBATCH_AIRWAY_SLICE.format(
                case_foam=case_foam, out_png=str(out_dir / "airway_velocity_slice.png")
            ),
            encoding="utf-8",
        )
        paths["carina_vorticity"].write_text(
            PVBATCH_AIRWAY_CARINA.format(
                case_foam=case_foam, out_png=str(out_dir / "airway_carina_vorticity.png")
            ),
            encoding="utf-8",
        )
        return {key: str(path) for key, path in paths.items()}
    slice_path = out_dir / "pipe_axial_slice.py"
    outlet_path = out_dir / "pipe_outlet_profile.py"
    slice_path.write_text(
        PVBATCH_PIPE_SLICE.format(
            case_foam=case_foam,
            out_png=str(out_dir / "axial_ux.png"),
        ),
        encoding="utf-8",
    )
    outlet_path.write_text(
        PVBATCH_PIPE_OUTLET.format(
            case_foam=case_foam,
            out_png=str(out_dir / "outlet_ux.png"),
        ),
        encoding="utf-8",
    )
    return {"axial_slice": str(slice_path), "outlet_profile": str(outlet_path)}


def write_airway_split_svg(
    left: float | None, right: float | None, dest: Path
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    left_pct = 0.0 if left is None else 100.0 * left
    right_pct = 0.0 if right is None else 100.0 * right
    dest.write_text(
        _svg_bars(
            [("left %", left_pct), ("right %", right_pct)],
            "Airway flow split (idealized geometry)",
        ),
        encoding="utf-8",
    )
    return dest


def write_residual_svg(log_text: str, dest: Path) -> Path:
    parsed = parse_solver_log(log_text)
    samples: dict[str, list[tuple[int, float]]] = {}
    iteration = 0
    for line in log_text.splitlines():
        if line.startswith("Time = "):
            try:
                iteration = int(float(line.split("=", 1)[1].strip()))
            except ValueError:
                continue
        if "Initial residual" not in line or "Solving for" not in line:
            continue
        try:
            field = line.split("Solving for", 1)[1].split(",", 1)[0].strip()
            raw = line.split("Initial residual =", 1)[1].split(",", 1)[0].strip()
            value = float(raw)
        except (IndexError, ValueError):
            continue
        if value > 0:
            samples.setdefault(field, []).append((iteration, value))
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(_svg_residuals(samples, parsed.get("iterations")), encoding="utf-8")
    return dest


def write_timing_svg(summary: dict[str, Any], dest: Path) -> Path:
    bars: list[tuple[str, float]] = []
    for row in summary.get("rows") or []:
        median = (row.get("solve_time_sec") or {}).get("median")
        if median is None:
            continue
        label = f"{row['mesh_level']} {row['mode']}"
        bars.append((label, float(median)))
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(_svg_bars(bars, "Solve wall-clock (s)"), encoding="utf-8")
    return dest


def write_profile_svg(points: list[tuple[float, float]], dest: Path, radius: float = 0.5) -> Path:
    analytic = []
    steps = 40
    for index in range(steps + 1):
        radial = radius * index / steps
        speed = 2.0 * (1.0 - (radial / radius) ** 2)
        analytic.append((radial, speed))
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(_svg_profile(points, analytic), encoding="utf-8")
    return dest


def _svg_residuals(samples: dict[str, list[tuple[int, float]]], iterations: int | None) -> str:
    width, height = 720, 360
    pad = 40
    max_iter = max((pair[0] for series in samples.values() for pair in series), default=1)
    if iterations:
        max_iter = max(max_iter, iterations)
    colors = ["#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#8c564b"]
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="{pad}" y="20" font-size="14">Residuals vs iteration</text>',
    ]
    for index, (field, series) in enumerate(sorted(samples.items())):
        if not series:
            continue
        color = colors[index % len(colors)]
        coords = []
        for iteration, value in series:
            x = pad + (width - 2 * pad) * (iteration / max(max_iter, 1))
            logv = math.log10(max(value, 1e-12))
            y = pad + (height - 2 * pad) * ((0 - logv) / 12.0)
            y = min(max(y, pad), height - pad)
            coords.append(f"{x:.1f},{y:.1f}")
        parts.append(
            f'<polyline fill="none" stroke="{color}" stroke-width="1.5" '
            f'points="{" ".join(coords)}"/>'
        )
        parts.append(
            f'<text x="{width - 120}" y="{20 + 14 * index}" font-size="12" '
            f'fill="{color}">{field}</text>'
        )
    parts.append("</svg>\n")
    return "\n".join(parts)


def _svg_bars(bars: list[tuple[str, float]], title: str) -> str:
    width, height = 800, 360
    pad = 50
    peak = max((value for _, value in bars), default=1.0) or 1.0
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="{pad}" y="20" font-size="14">{title}</text>',
    ]
    if bars:
        slot = (width - 2 * pad) / len(bars)
        for index, (label, value) in enumerate(bars):
            bar_h = (height - 2 * pad) * (value / peak)
            x = pad + index * slot + 4
            y = height - pad - bar_h
            parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(slot - 8, 4):.1f}" '
                f'height="{bar_h:.1f}" fill="#1f77b4"/>'
            )
            parts.append(
                f'<text x="{x:.1f}" y="{height - 20}" font-size="9">{label}</text>'
            )
    parts.append("</svg>\n")
    return "\n".join(parts)


def _svg_profile(
    numerical: list[tuple[float, float]],
    analytic: list[tuple[float, float]],
) -> str:
    width, height = 640, 360
    pad = 40
    radius = max((point[0] for point in analytic), default=0.5) or 0.5
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="{pad}" y="20" font-size="14">Outlet Ux vs Hagen-Poiseuille</text>',
    ]

    def polyline(points: list[tuple[float, float]], color: str) -> str:
        coords = []
        for radial, speed in points:
            x = pad + (width - 2 * pad) * (radial / radius)
            y = height - pad - (height - 2 * pad) * (speed / 2.0)
            coords.append(f"{x:.1f},{y:.1f}")
        return (
            f'<polyline fill="none" stroke="{color}" stroke-width="1.5" '
            f'points="{" ".join(coords)}"/>'
        )

    parts.append(polyline(analytic, "#d62728"))
    if numerical:
        parts.append(polyline(numerical, "#1f77b4"))
    parts.append("</svg>\n")
    return "\n".join(parts)


def dump_figure_manifest(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
