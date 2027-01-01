# FreeCAD geometry scripts (`tools/freecad`)

Headless FreeCAD 1.0 Python scripts that produce mesh-ready geometry for the
OpenFOAM workflow (`surfaceCheck`, `snappyHexMesh`, `checkMesh`):

| File | Purpose |
|---|---|
| `elbow_generator.py` | Parametric round-pipe elbow fluid volume (the bore, not the pipe wall). |
| `plain_bore_cleanup.py` | Smooths threaded or irregular port ends on an imported STEP/STL fitting fluid volume. |
| `mesh_checks.py` | Shared parameter loading, SI-meter STEP/STL export, patch splitting, and topology/geometry checks. |
| `test_job1.py` | Test suite (pure-Python checks plus FreeCAD integration tests). |
| `case4_elbow_report.json` | Example report from `elbow_generator.py` for the Case Study #4 elbow. |

All exported geometry (STEP and STL) is in **SI meters**, with named patches
`inlet`, `outlet`, and `walls`.

## Requirements

- FreeCAD 1.0 (`freecadcmd` on `PATH`). Developed and tested with FreeCAD 1.0.0.
- NumPy (bundled with FreeCAD's Python).
- `pytest` only if you run the tests through pytest; `python3 test_job1.py` works without it.

## IP and classification

Only original or parametric geometry, or geometry you have the right to
redistribute, belongs in this repository. Geometry derived from vendor CAD
catalogs, and any client geometry, must stay outside git (client geometry
belongs in its designated private storage). `plain_bore_cleanup.py` labels
outputs `"internal"` when the input path contains `vcfd-cad-library` or the
output directory contains `/internal/`, and then writes an `INTERNAL_ONLY.txt`
marker next to them. Pass `"classification": "internal"` explicitly for any
other restricted input.

## Passing parameters to `freecadcmd`

`freecadcmd` treats unknown `--flag` arguments as its own options, so the
scripts accept parameters in three ways:

1. Inline JSON through an environment variable (recommended):
   ```bash
   VCFD_PARAMS='{"nps":"1","schedule":"40","out_dir":"./out"}' freecadcmd tools/freecad/elbow_generator.py
   ```
2. A JSON config file:
   ```bash
   VCFD_PARAMS_JSON=params.json freecadcmd tools/freecad/elbow_generator.py
   ```
3. The `python3` CLI wrapper, which parses flags and re-executes `freecadcmd`:
   ```bash
   python3 tools/freecad/elbow_generator.py --nps 1 --schedule 40 --out-dir ./out
   ```

## 1. `elbow_generator.py`

Builds the fluid bore of a circular pipe elbow with straight inlet and outlet
legs using FreeCAD `Part.Wire.makePipeShell`.

| Parameter | CLI flag | Default | Description |
|---|---|---|---|
| `nps` | `--nps` | `"1"` | Nominal pipe size: `1/2`, `3/4`, `1`, `1-1/4`, `1-1/2`, `2`, `2-1/2`, `3`, `3-1/2`, `4`. |
| `id_m` | `--id-m` | `null` | Explicit bore ID in meters (overrides the ASME B36.10 table). |
| `schedule` | `--schedule` | `"40"` | Pipe schedule (`"40"` or `"80"`). |
| `bend_angle_deg` | `--bend-angle-deg` | `90.0` | Centerline bend angle in degrees (`1` to `180`). |
| `bend_radius_type` | `--bend-radius-type` | `"long"` | ASME B16.9 bend radius: `"long"` (`1.5 x NPS`) or `"short"` (`1.0 x NPS`). |
| `bend_radius_m` | `--bend-radius-m` | `null` | Explicit centerline bend radius in meters. |
| `inlet_length_d` | `--inlet-length-d` | `5.0` | Straight inlet leg length in multiples of ID. |
| `inlet_length_m` | `--inlet-length-m` | `null` | Explicit inlet leg length in meters. |
| `outlet_length_d` | `--outlet-length-d` | `10.0` | Straight outlet leg length in multiples of ID. |
| `outlet_length_m` | `--outlet-length-m` | `null` | Explicit outlet leg length in meters. |
| `out_dir` | `--out-dir` | `"elbow_out"` | Output directory (relative to the working directory). |
| `basename` | `--basename` | `"elbow"` | Prefix for the STEP, combined STL, and JSON report. |
| `linear_deflection_m` | `--linear-deflection-m` | `5e-5` | STL tessellation linear deflection in meters (0.05 mm). |
| `angular_deflection_deg` | `--angular-deflection-deg` | `5.0` | STL tessellation angular deflection in degrees. |

Outputs in `out_dir`:

- `<basename>.step`: closed BRep STEP solid with `SI_UNIT($,.METRE.)` and meter coordinates.
- `inlet.stl`, `outlet.stl`, `walls.stl`: individual ASCII STLs in SI meters, ready for `constant/triSurface/`.
- `<basename>_combined.stl`: multi-solid ASCII STL (`solid inlet`, `solid outlet`, `solid walls`).
- `<basename>_report.json`: topology and geometry checks, analytic volume comparison, and provenance.

The Case Study #4 elbow (1" Schedule 40, long-radius 90 degrees, 5D inlet leg,
10D outlet leg) is the default parameter set:

```bash
python3 tools/freecad/elbow_generator.py --out-dir cases/workspace/case4_elbow
```

Pipe dimensions come from published ASME B36.10M-2018 values (OD and wall
thickness, NPS 1/2 through 4, Schedules 40 and 80), with ID = OD - 2 x wall.
Bend radii follow ASME B16.9.

### Acceptance result

The default Case Study #4 output was meshed with the Case 4 snappyHexMesh
settings (uniform 0.75 mm background, surface refinement (0 0), explicit
feature snap, two wall layers) on OpenFOAM v2506.
`checkMesh -allGeometry -allTopology` reported **Mesh OK** with 732,836 cells,
max non-orthogonality 43.7, max skewness 0.52, and 100% wall-layer coverage.
The Case 4 STLs already in the repository gave 732,602 cells and max
non-orthogonality 44.3 with the same settings.

## 2. `plain_bore_cleanup.py`

Smooths threaded or irregular port ends on an imported STEP or STL
pipe-fitting fluid volume, so snappyHexMesh does not have to resolve threads.

| Parameter | CLI flag | Default | Description |
|---|---|---|---|
| `input_path` | `--input` | required | Input `.stl`, `.step`, or `.stp` fluid volume. |
| `input_units` | `--input-units` | `"mm"` | Input units: `"mm"`, `"m"`, or `"in"` (scaled to SI meters). |
| `out_dir` | `--out-dir` | required | Output directory. |
| `basename` | `--basename` | `"plainbore"` | Output filename prefix. |
| `ports` | JSON only | `null` | Optional port planes `[{"point":[x,y,z],"normal":[nx,ny,nz],"name":"inlet"\|"outlet"}]` in `input_units`. Auto-detected if omitted. |
| `swap_ports` | `--swap-ports` | `false` | Swap the auto-assigned `inlet` / `outlet` roles. |
| `thread_zone_length` | `--thread-zone-length` | `null` | Optional thread-zone length (number or two-element list, in `input_units`). Auto-detected if omitted. |
| `axial_rings` | `--axial-rings` | `4` | Axial subdivisions along each reconstructed plain-bore cylinder (STL mode). |
| `classification` | `--classification` | auto | `"internal"` or `"public"`. |

```bash
python3 tools/freecad/plain_bore_cleanup.py --input fitting_fluid.stl --input-units mm --out-dir ./plainbore_out
```

Method:

1. **Port detection.** Clusters facets by outward normal and plane offset to
   find the two largest flat port planes, unless ports are supplied. By
   default the lower-Z port becomes `inlet` and the higher-Z port `outlet`
   (`swap_ports` inverts this).
2. **Thread-zone and plain-bore measurement.** Slices the geometry every
   0.25 mm inward from each port and tracks the radial standard deviation
   `std(r)`. The plain-bore band is where `std(r)` drops after the threads and
   before it rises at the bend. A least-squares circle fit there gives the
   bore radius and leg axis.
3. **Cut and reconstruction.**
   - STL input: clips triangles exactly at the last plain-bore station,
     extrudes the cut boundary loop straight out to the original port plane,
     and caps it flat.
   - STEP input: boolean-cuts at the cut plane and unions an analytic cylinder
     of the measured radius out to the original port plane.
4. **Patch split and checks.** Splits `inlet`, `outlet`, and `walls`, writes
   SI-meter outputs, and records watertightness, shell count, outward normals,
   volume, bounding box, and port planarity in the report.

Validation: the cleanup was validated internally on a threaded 1-inch fitting
fluid volume. The cleaned result meshed with a uniform 0.75 mm background and
two wall layers on OpenFOAM v2506 and gave **Mesh OK** with 151,251 cells, max
non-orthogonality 40.0, max skewness 0.51, and 100% wall-layer coverage. The
repository test covers the STEP-input path on the generated Case 4 elbow,
where the volume must stay within 0.1%.

## Tests

```bash
python3 tools/freecad/test_job1.py
uv run pytest -q tests/test_freecad_tools.py
```

`tests/test_freecad_tools.py` makes CI collect these tests. The pure-Python
tests (unit scaling, pipe-table parameter resolution, STL patch checks, circle
fit) always run. The FreeCAD integration tests (Case 4 regeneration, a 2"
Schedule 80 short-radius 45-degree elbow, and the STEP cleanup path) skip
cleanly when `freecadcmd` is not installed.

## Limitations

- **Two-port fittings.** Auto-detection assumes two ports (elbow, reducer,
  bend). Tees or manifolds need explicit `ports` and role logic beyond
  `inlet`/`outlet`.
- **Plain-bore band.** Thread auto-detection assumes a short plain-bore
  cylindrical land between the threads and the bend, as on standard threaded
  elbows. If the threads run directly into a curved surface, pass
  `thread_zone_length`.
- **STL-to-STEP faceting.** For STL input, the exported STEP solid is a faceted
  BRep converted from the cleaned mesh, not analytic surfaces.
- **Exit codes.** `freecadcmd` can exit with status 0 even when a script raises
  an exception, so check the log output or the report's
  `checks.all_checks_passed`.
- **STEP units in FreeCAD 1.0.** `Part.exportUnits("M")` labels the file in
  meters without rescaling the internal mm coordinates.
  `mesh_checks.export_step_meters()` scales the shape by `1e-3` before export
  and checks the volume after re-import.
- **STL tessellation.** The default 0.05 mm / 5 degree tessellation produces
  some very thin triangles on the port caps (minimum triangle quality about
  3e-5). They did not affect the snappyHexMesh result above.
