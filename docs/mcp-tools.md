# MCP Tools

| Tool | Description |
|------|-------------|
| `list_templates` | Available case templates |
| `list_projects` | Committed projects under `cases/projects/` |
| `list_cases` | Workspace cases + status |
| `create_case` | Create from a template, or copy a committed project with `project`. `classification` is required: `public_demo` or `private_client`. Client work also needs `client_id` |
| `describe_case` | Overview of one case |
| `delete_case` | Delete (confirm) |
| `clean_case` | Remove times/VTK (confirm) |
| `set_pipe_parameters` | Geometry/fluid/mesh for pipe |
| `generate_cad_geometry` | FreeCAD pipe CAD + named meter-scaled STLs |
| `generate_mesh` | `blockMesh`, `snappyHexMesh`, or Gmsh (`mesher="gmsh"`: STEP → MSH v2.2 → `gmshToFoam`). Returns an operation id; poll `get_operation_status`. If `VCFD_OPENFOAM_MODE` is unset, the server stays in mock mode and a public-demo or named-project case gets a warning that the mesh is a placeholder |
| `check_mesh` | checkMesh summary. Writes `<case>/log.checkMesh` and returns `data.log_path` |
| `build_run_artifacts` | Write `analysis/` residuals, continuity, profile, mesh-convergence JSON, and SVG charts. Registered on the FastMCP server used by `scripts/start-fastmcp.sh` and `scripts/dev_http_local.sh` |
| `start_solver` | Background solver → job_id. Default `backend="auto"` uses the Nvidia GPU on an already-running `openfoam-gpu` host when that host is configured and reachable, and falls back to local CPU otherwise. Optional `num_procs` (1–64) for parallel MPI. Explicit `backend="gpu"` still needs `confirm=true` |
| `get_job_status` | Poll job. A finished remote GPU job starts a result pull and returns immediately |
| `get_operation_status` | Poll a background operation. Always returns quickly with state, step, elapsed time, and the final result |
| `list_operations` | List recent background operations |
| `get_logs` | Log tail |
| `stop_job` | Stop running job |
| `summarize_results` | Spoken results summary. `brief` defaults to true (latest time, last residual, Curle min/max) |
| `compare_to_analytical` | Wedge pipe, 3D circular pipe, or planar Poiseuille comparison. Writes `validation.json` and compact `validation_summary.json` in the case. `brief` defaults to true. Optional `reference="developed_gradient"` for `circular_pipe_3d`. Fails if `U` or `p` cannot be read |
| `export_for_paraview` | foamToVTK + zip, including Curle files. `open_paraview=true` opens `<case>/<case>.foam` as a wireframe in a solid color |
| `visualize_case` | Write a ParaView view script under `<case>/figures/`. `mode="gui"` launches the interactive window; `mode="batch"` runs `pvbatch` and writes a PNG, plus a CSV when `plot_over_line` is requested. `preset="deliverables"` writes the three-PNG publication bundle under `renders/` |
| `paraview_capture` | Render a named ParaView preset. `preset="deliverables"` writes `velocity_slice.png`, `pressure_slice.png`, and `mesh_overview.png` at 1920×1080 under `<case>/renders/` |
| `archive_case_results` | Compact results bundle under `cases/projects/<project>/results/<date>_<label>/`. Refuses anything that is not an approved public demo, including preview. `confirm` defaults to false (preview only). `confirm=true` writes the bundle; `open_pr=true` then opens a GitHub PR after the shared client-data check. `auto_merge` optionally requests squash auto-merge. `deliverables=true` also writes `HANDOFF.md` and `REPORT.pdf` |
| `upload_client_inputs` | Upload client input files to the mapped private bucket. `confirm` defaults to false (preview). Never writes into the repository |
| `fetch_client_inputs` | Download client inputs into `<client cases_root>/.inputs/<case>/`. If the private case already exists, also copy them into `<case>/client_inputs/`. Verifies stored SHA-256 and deletes a download that fails verification. `confirm` defaults to false (preview) |
| `apply_client_inputs` | Copy verified fetched inputs into the private client case under `client_inputs/`. Unverified files are refused. `confirm` defaults to false (preview) |
| `archive_client_results` | Archive client results and standard deliverables to the mapped private bucket. Preview by default. Never calls git or gh |
| `describe_openfoam_runtime` | Image, CPU/GPU runtime, platform |
| `create_adapted_case` | Write a Curle case from parameter overrides |
| `validate_setup` | Dictionary and Curle check before `start_solver` |
| `stage_gpu_run` | Price and upload a case for a separate GPU worker. Does not launch |
| `get_gpu_run_status` | Read that worker's status |

## `create_case` from a project

`list_projects` names the directories under `cases/projects/`. `create_case(name, project="laminar-pipe-flow-case0")` copies that directory into the workspace. The workspace name can differ from the project name. Dictionaries are copied as stored: `blockMeshDict`, boundary conditions, and `controlDict` are not rewritten, and `modifyMeshDict` is not run. `generate_mesh` runs `blockMesh` only unless the copied case contains `system/snappyHexMeshDict`.

When `project` is set, `template` is ignored. `start_solver` runs the `application` in `system/controlDict` (`icoFoam` or `simpleFoam` for these channels) unless the call passes `solver`. The name must be a single solver token.

`set_pipe_parameters` refuses a case whose `case.yaml` geometry is `planar_channel` or `circular_pipe_3d`.

## `generate_cad_geometry`

Writes CAD and named surface patches for a workspace case that already exists. The first shape is `pipe`: a 3-D circular pipe, default `radius_m=0.5` and `length_m=10.0`, axis along `+X` from `x=0` to `x=length_m`. Later shapes can reuse the same tool.

The case must be created first (`create_case`). `geometry_name` defaults to the case name. Optional tessellation controls are `linear_deflection_mm` (default 1.0) and `angular_deflection_deg` (default 15).

Outputs:

- `<case>/cad/<name>.FCStd` and `<case>/cad/<name>.step`
- `<case>/constant/triSurface/inlet.stl`, `outlet.stl`, and `walls.stl` as ASCII STL with `solid <patch>` headers
- JSON metadata in the tool `data`: paths, bounding box in metres, volume in m³, patch names, and triangle counts

FreeCAD stores lengths in millimetres. The generator builds the pipe in millimetres, classifies faces (`x ≈ 0` inlet, `x ≈ length` outlet, cylindrical wall `walls`), tessellates each face, then scales STL vertices to metres by `0.001` once.

`VCFD_FREECAD_CMD` overrides FreeCADCmd discovery (`FreeCADCmd`, `freecadcmd`, then the Mac `FreeCAD.app` locations). When `VCFD_OPENFOAM_MODE=mock`, the tool writes placeholder `.FCStd` / `.step` markers and valid meter-scaled ASCII STLs, and sets `data.mock` to true. Mock CAD is not evidence that FreeCAD ran. In docker or native mode a missing FreeCADCmd is an error. Non-positive radius or length, and an unsupported `shape`, fail with a clear message.

This tool does not run `snappyHexMesh`. After the STLs are written, call `generate_mesh`. When the case is the `pipe_cad_3d` template (or any case whose `snappyHexMeshDict` names `inlet.stl`, `outlet.stl`, and `walls.stl`), `generate_cad_geometry` also rewrites the background `blockMeshDict` box and `locationInMesh` so a resized pipe still sits inside the mesh. Default padding is 0.2 m beyond each end and 0.1 m beyond the radius. `locationInMesh` is `(length_m/2, 0, 0)`.

## `pipe_cad_3d` template

`create_case(name, template="pipe_cad_3d")` copies a 3-D laminar CAD pipe that matches `laminar-pipe-flow-case2-3d` physics: `simpleFoam`, `nu = 0.01`, `U_in = (1 0 0)`, Re = 100, patches `inlet`, `outlet`, and `walls`. The mesh path is CAD STLs plus `snappyHexMesh`, not the O-grid `blockMesh` of that project.

Default dictionaries:

- `system/blockMeshDict`: background box `x ∈ [-0.2, 10.2]`, `y, z ∈ [-0.6, 0.6]`
- `system/surfaceFeatureExtractDict`: `inlet.stl`, `outlet.stl`, `walls.stl`, `includedAngle 150`
- `system/snappyHexMeshDict`: those surfaces with `patchInfo` types `patch` / `patch` / `wall`, `locationInMesh (5 0 0)`, `addLayers false`

Speakable loop: `create_case` → `generate_cad_geometry` → `generate_mesh` → `check_mesh` → `start_solver` → `export_for_paraview`.

## `generate_mesh`

`mesher` defaults to `"auto"`. `"auto"` keeps the previous dispatch: cases without `system/snappyHexMeshDict` still run `blockMesh` only. That keeps `hagen_poiseuille`, the Curle templates, and the planar-channel projects unchanged. `"blockMesh"` forces `blockMesh`. `"snappyHexMesh"` runs the snappy pipeline and fails if that dictionary is missing.

When `system/snappyHexMeshDict` is present and `mesher` is `"auto"` or `"snappyHexMesh"`, `generate_mesh`:

1. Requires the STL files named in that dictionary, or at least one non-empty `constant/triSurface/*.stl`. Missing surfaces fail with a message to run `generate_cad_geometry` first.
2. Runs `blockMesh` (background box).
3. Runs `surfaceFeatureExtract` when `system/surfaceFeatureExtractDict` exists.
4. Runs `snappyHexMesh -overwrite`.

A failed step stops the pipeline and returns the log tail. `background=true` starts the same sequence as one job. Mock mode writes a placeholder `polyMesh` and dummy `.eMesh` files so CI can exercise the dispatch without OpenFOAM.

### Gmsh path (`mesher="gmsh"`)

Use this after `generate_cad_geometry` when the volume mesh should come from the STEP solid instead of snappyHexMesh:

`cad/<name>.step` → Gmsh (scale millimetres to metres, Physical Surfaces `inlet` / `outlet` / `walls`, Physical Volume `fluid`) → `cad/<name>.msh` (MSH v2.2) → `gmshToFoam cad/<name>.msh` → `constant/polyMesh/`.

1. Requires a `.step` file in `cad/`, default `cad/<case>.step`. A missing STEP fails with a message to run `generate_cad_geometry` first. Paths stay inside the case directory.
2. Sets `Geometry.OCCScaling` from `scale_factor` (default `0.001`) so FreeCAD millimetre STEP geometry becomes metres.
3. Auto-classifies an axis-aligned `+X` pipe: min-X planar cap `inlet`, max-X planar cap `outlet`, remaining surfaces `walls`. Optional `face_map` overrides that mapping for custom CAD (`{"inlet": [1], "outlet": [2], "walls": [3]}`).
4. Meshes the volume. `mesh_size_m` sets the target element size; `mesh_size_min_m` and `mesh_size_max_m` are optional bounds.
5. Writes MSH version 2.2 (`Mesh.MshFileVersion = 2.2`) to `cad/<name>.msh`.
6. Runs `gmshToFoam` through the OpenFOAM runner (Docker or native). `gmshToFoam` imports 2-D Physical Groups as `type patch;`, so the `walls` patch is rewritten to `type wall;`.

`VCFD_GMSH_CMD` overrides Gmsh discovery. Empty discovery uses the `gmsh` Python package when it is installed, then `gmsh` on `PATH`, then `/opt/homebrew/bin/gmsh` and `/usr/local/bin/gmsh`. Docker or native mode without Gmsh is an error. Mock mode writes a minimal valid MSH v2.2 file with `mock: true` and a placeholder `polyMesh`, so CI needs neither Gmsh nor Docker. The tool `data` includes `mesher: "gmsh"`, `step_path`, `msh_path`, `commands_run`, and `patches_updated`.

## `start_solver`

`start_solver(case_name, solver=None, timeout_sec=None, num_procs=1, backend=None, confirm=false, use_gpu=true)` starts the case solver as a background job and returns `job_id`. Poll with `get_job_status`. `timeout_sec` overrides `VCFD_DEFAULT_JOB_TIMEOUT_SEC` and is clamped to 60–86400 seconds.

`backend` defaults to `VCFD_DEFAULT_SOLVER_BACKEND` (`auto`). `auto` prefers the Nvidia GPU on the already-running `openfoam-gpu` host when `VCFD_GPU_HOST` and `VCFD_GPU_SSH_KEY` are set and, in non-mock mode, a short SSH probe succeeds. If the host is unconfigured or unreachable, `auto` falls back to local CPU and records `fallback_reason`. `VCFD_GPU_AUTO_CONFIRM` defaults to true, so a reachable `auto` run starts without an extra confirmation step. Set `VCFD_GPU_AUTO_CONFIRM=false` to restore a GPU preview until `confirm=true`. These settings never launch, start, stop, or modify EC2.

The tool records `backend_requested`, `backend_used`, and optional `fallback_reason` in the response and in `job.json`, so `get_job_status` shows which backend ran.

`num_procs` is the local MPI rank count. It must be an integer from 1 to 64. The default `1` keeps the existing serial solver command and does not write `system/decomposeParDict`.

When `num_procs` is greater than 1, the tool:

1. Writes or updates `system/decomposeParDict` with `method scotch;` and `numberOfSubdomains` equal to `num_procs`. An existing file is left unchanged when that count already matches. Other case files are not rewritten. The path stays inside the case directory.
2. Runs one background job: `decomposePar -force`, then `mpirun --allow-run-as-root --use-hwthread-cpus -np <num_procs> <solver> -parallel`, then `reconstructPar -latestTime` if the solver succeeded. Those `mpirun` flags match the campaign harness on `opencfd/openfoam-default:2506`.
3. Records `parallel: true`, `num_procs`, and `commands_run` in the job metadata and in the tool `data`, so `get_job_status` and `get_logs` can show the parallel sequence.

`summarize_results` and `compare_to_analytical` read the latest reconstructed time directory at the case root. `reconstructPar -latestTime` is enough for that path.

In `VCFD_OPENFOAM_MODE=mock`, the tool still writes `decomposeParDict`, records the parallel metadata, and writes the mock solved time directory. CI does not need OpenFOAM or Docker. This is a local CPU MPI path. It does not SSH to EC2 or start a GPU instance.

### Default backend (`backend="auto"`)

`start_solver` with `backend` omitted, or `backend="auto"`, is the default path:

1. If `VCFD_GPU_HOST` or `VCFD_GPU_SSH_KEY` is empty, run local CPU and set `fallback_reason` to `openfoam-gpu not configured`. Standard mock CI uses this path.
2. In `VCFD_OPENFOAM_MODE=mock`, a configured host routes to the mock GPU backend without SSH.
3. In docker or native mode, a configured host is probed with SSH `ConnectTimeout=3`. Reachable hosts run on `openfoam-gpu` with `vcfd-openfoam-cuda:v2506`, petsc4Foam CUDA (`use_gpu=true`), and MPI when `num_procs > 1`.
4. If that probe fails or times out, fall back to local CPU and set `fallback_reason` to `openfoam-gpu unreachable; fell back to local CPU`.
5. When `VCFD_GPU_AUTO_CONFIRM=true` (the default) or `confirm=true`, a chosen GPU run starts immediately. When auto-confirm is false and `confirm=false`, the tool returns the GPU preview.

`backend="local"` always runs local serial or MPI CPU and does not probe SSH, even when `VCFD_GPU_HOST` is set. Explicit `backend="gpu"` keeps the preview and confirm rules below. An explicit GPU request that cannot reach the host fails; it does not silently fall back.

### Remote GPU host (`backend="gpu"`)

`start_solver(..., backend="gpu")` runs the case on an **already-running** `openfoam-gpu` EC2 host. It never launches, starts, stops, or modifies EC2 or any other AWS resource. If SSH fails, the tool tells the operator to verify that `openfoam-gpu` is running and to run `./update-aws-sg-my-ip.sh` when the operator IP changed.

The first explicit `backend="gpu"` call with `confirm=false` (the default) returns a preview and does not execute. The preview names the target host, Docker image, solver, `num_procs`, and `use_gpu`. Call again with `backend="gpu"` and `confirm=true` to start the background job.

Connection settings, documented with placeholders in `.env.example`:

- `VCFD_DEFAULT_SOLVER_BACKEND` — `auto` (default), `gpu`, or `local`
- `VCFD_GPU_AUTO_CONFIRM` — default `true`; `false` restores preview-first confirmation for `backend="auto"`
- `VCFD_GPU_HOST` — remote host or IP
- `VCFD_GPU_USER` — default `ubuntu`
- `VCFD_GPU_SSH_KEY` — path to the SSH private key
- `VCFD_GPU_REMOTE_DIR` — default `/home/ubuntu/vCFD/cases/workspace/remote_mcp`
- `VCFD_GPU_DOCKER_IMAGE` — default `vcfd-openfoam-cuda:v2506`
- `VCFD_GPU_CPU_DOCKER_IMAGE` — default `opencfd/openfoam-default:2506`

Non-mock mode requires `VCFD_GPU_HOST` and `VCFD_GPU_SSH_KEY`. Case names stay inside the local cases root. Solver names must match the existing allow-list. Remote paths are absolute POSIX paths with no shell characters.

When `confirm=true`, the job:

1. Checks SSH reachability (`ssh -i <key> -o BatchMode=yes -o ConnectTimeout=10 ... true`).
2. Syncs the local case to `<VCFD_GPU_REMOTE_DIR>/<case_name>`.
3. Runs Docker on the remote host. `use_gpu=true` (default) passes `--gpus all` and `vcfd-openfoam-cuda:v2506`, with `PETSC_OPTIONS=-use_gpu_aware_mpi 0`. When `system/controlDict.gpu` and `system/fvSolution.gpu` exist they are copied over the CPU dictionaries, matching the campaign harness (`libs (petscFoam);`, PETSc `aijcusparse`, pressure CG+GAMG, velocity BiCG+Jacobi). Otherwise those petsc4Foam CUDA entries are written onto the local case. `use_gpu=false` uses the CPU image and omits `--gpus`.
4. Serial runs call the solver directly. `num_procs` greater than 1 writes `decomposeParDict` and runs `decomposePar -force`, `mpirun --allow-run-as-root --use-hwthread-cpus -np <num_procs> <solver> -parallel`, then `reconstructPar -latestTime`.
5. Leaves the solved case on the remote host. When `get_job_status` sees that the remote job finished, it starts a result-pull operation and returns immediately. Poll `get_operation_status` until the files are back so `summarize_results`, `compare_to_analytical`, and `export_for_paraview` can run on the Mac.

The job is tracked in `job.json` with `backend="gpu"`, `backend_requested`, `backend_used`, `remote_host`, `remote_user`, `remote_ssh_key`, `remote_dir`, `cases_root`, `docker_image`, and `commands_run`, so `get_job_status`, `get_logs`, and `stop_job` work as for a local solve. The result pull and progress probe use that stored connection. A private client job never falls back to the shared `openfoam-gpu` host. `get_job_status` reports the newest remote time directory as the iteration when a short SSH probe succeeds, because the solver log may exist only on the container stdout. It does not wait for the result pull. Readiness is per job id, so solving the same case again pulls again.

In `VCFD_OPENFOAM_MODE=mock`, explicit `backend="gpu"` still requires `confirm=true`. The tool skips SSH and Docker, records the GPU metadata, and writes a mock solved time directory. CI needs neither AWS nor SSH.

## `compare_to_analytical`

Compares a solved case with laminar pipe or planar-channel theory. The model comes from `case.yaml` `geometry` (`planar_channel`, `circular_pipe_3d`, or `axisymmetric_pipe`) or from `vcfd.json`. The tool reads the latest solved time directory. A geometry that is none of those, and is not a Curle case, fails with an unsupported-geometry message.

- The full tool result (`summary`, `success`, `data`, `warnings`) is written to `<case>/validation.json`. A later call replaces that file. `data.validation_path` is the path written. The same file is written when the comparison fails after the case directory has been found. A missing case has nowhere to write. For `circular_pipe_3d`, that file keeps every per-cell `points` entry.
- The same call also writes `<case>/validation_summary.json`, kept under 20 KB. That compact record holds the case, time, geometry, reference mode, analytical inputs (`D`/`R`, `L`, `nu`, `rho`, `U_bulk`, `Re`), axis or window Umax with the sample x window, developed `dp/dx` with the planes used, inlet/outlet flux and mass-balance relative error, max/mean profile errors and their normalization, the point count, and a radial profile of at most 50 binned points. `validation.json` is unchanged. Re-running `compare_to_analytical` on an already-solved case rewrites both files from the existing fields and does not start the solver again, so an older run can be backfilled without re-solving.
- `brief` defaults to true. The client then receives the summary plus `time`, `geometry`, `validating`, the centerline error (`u_max_rel_error`), and the pressure-drop error (`delta_p_rel_error`), with the sampled and analytical values. Profile tables stay in `validation.json`. `brief=false` returns the fuller payload. For `circular_pipe_3d` that fuller payload still omits `points`, sets `points_omitted`, and keeps `radial_bins`.
- `summarize_results` uses the same `brief` default. The client receives `latest_time`, `meshed`, `solver`, and `max_residual` (the last initial residual in the newest job log, or null). Curle results add the observer count and the min and max acoustic pressure, not the observer rows. `brief=false` returns the status dictionary and those rows.
- A missing solved time, or a missing, truncated, or unreadable `U` or `p`, returns `success: false`. The analytical parabola is not substituted for a field that could not be read.
- Velocity samples are axial speed on each radial band. `max_rel_error` is the maximum of `|u_numerical − u_analytical| / u_centerline`, with `u_centerline = 2 U_bulk`. The local analytical speed is not the denominator, because it is zero at the wall. `rel_error_normalization` is `centerline_velocity`.
- Incompressible OpenFOAM stores kinematic pressure `p/ρ` (m²/s²), dimensions `[0 2 -2 0 0 0 0]`. The sampled inlet-to-outlet drop is multiplied by the case density and compared, in pascals, with `Δp = 32 μ L U_bulk / D²`. That is the same as `8 μ L Q / (π R⁴)` with `Q = U_bulk π R²`. The result includes `delta_p_sampled_pa`, `delta_p_analytical_pa`, and `delta_p_rel_error`.
- Mock mode writes a placeholder uniform field. The tool still returns those numbers and sets `validating` to false. A mock comparison is not evidence that a solver matched the theory. Docker and native runs set `validating` to true when the fields were read. A large error on a real run means the profile or the pressure drop disagreed with theory.

A `planar_channel` case uses a different solution. `h = H/2` and `u(y) = 1.5 U_mean (1 - (y/h)²)`. The pressure gradient is `dp/dx = -12 μ U_mean / H²`, with `μ = ρ nu`, reported in pascals. These channel projects store kinematic `nu` and no density, so `ρ = 1 kg/m³` unless `case.yaml` sets `density` or `rho`. Velocity-driven cases (case0 and case2) take `U_mean` from `U_in_m_s`. A pressure-driven case (`U_in_m_s: null` and `analytic.p_in`, case1) uses `U_mean = H² (p_in - p_out) / (12 nu L)` and compares the profile with that speed. The imposed drop in pascals is `ρ (p_in - p_out)`.

Samples are cell-center `Ux` bands inside an x window, with x the fastest blockMesh index. The default window is 80% to 90% of the length (8 m to 9 m on the 10 m channel). `analytic.sample_x_m` overrides that default. `sample_x_min` and `sample_x_max` override both. Profile error is `|u - u(y)| / u_centerline` with `u_centerline = 1.5 U_mean`. The sampled pressure drop is taken between the first and last cell centers in the window and scaled to the full length.

A `circular_pipe_3d` case is the full pipe, not the wedge. `u(r) = 2 U_mean (1 - (r/R)²)` and the centerline is `2 U_mean`. The same 80% to 90% window is the default. Each cell in the window is compared at its own radius `sqrt(y² + z²)`. Cell centres come from `constant/polyMesh` or from a `C` field when that file is present. The pressure comparison uses the gradient between the first and last cross-section stations in the window, scaled to the full length, because the inlet drop includes entry losses. Kinematic `dp/dx = -8 nu U / R²`. Cross-section pressure means are volume-weighted when cell volumes are available; otherwise they are unweighted and the result says so. The client response leaves out the per-cell `points` list. `points_omitted` is that count, and the full list stays in `validation.json`. `set_pipe_parameters` is refused so the O-grid is not rewritten as a wedge.

`compare_to_analytical(case_name, reference="developed_gradient")` is the Case Study #1 improvement-campaign check. Leave `reference` unset for the default window comparison. The developed-gradient option reads area-averaged `p` from `postProcessing/pPlane7` and `postProcessing/pPlane9` when those files exist. If they are missing, it falls back to volume-weighted cell-band averages on the axial stations nearest x = 7 m and x = 9 m. It reports `dpdx_sampled_pa_per_m` against `dpdx_analytical_pa_per_m = -32 μ U_bulk / D²` (kinematic `-8 nu U / R²`). Axis Umax is the maximum axial velocity `Ux` on the `axisAndRadii` axis sample inside the developed window x = 7 m to 9 m. OpenFOAM `sets` raw files write scalars before vectors, so `axis_p_U.xy` columns are `x p Ux Uy Uz`; the parser uses that order and never treats `p` as velocity. If the axis sample is missing, the window cell maximum is used and the result says so. `data.reference` is `developed_gradient` or `window`. Brief and full comparison output also report `inlet_phi`, `outlet_phi`, and `mass_balance_rel_error` from the latest `postProcessing` flux sample when `inletPhi`/`outletPhi`, `inMassFlow`/`outMassFlow`, or `outletLeftPhi` files exist.

The short cylinder demo (`create_case` → `generate_mesh` → `check_mesh` → `start_solver` → `summarize_results` → `export_for_paraview`) is in [aeroacoustics.md](aeroacoustics.md). The tandem baseline plus the 30 m/s adaptation is in [demos/tandem-adapted/README.md](demos/tandem-adapted/README.md). `create_adapted_case` and `stage_gpu_run` are the adaptation and GPU staging steps. Staging does not launch an instance.

## `check_mesh`

Runs `checkMesh` and returns cell count, max non-orthogonality, and whether the log contains `Mesh OK`. Max non-orthogonality is parsed from both `Max non-orthogonality = …` and OpenFOAM v2506 `Mesh non-orthogonality Max: …`. The full stdout/stderr is written to `<case>/log.checkMesh` on every call, including a failed check. `data.log_path` is that file. `archive_case_results` already copies `log.*`, so the mesh log is included in a compact results bundle.

## `build_run_artifacts`

`build_run_artifacts(case_name)` inspects a solved workspace case and writes compact analysis files under `<case>/analysis/`:

- `residuals.csv` — first-solve initial and final residuals per iteration, parsed from `log.simpleFoam`, `log.pimpleFoam`, `log.icoFoam`, or another solver log in the case. If the case has no solver log, the latest solve-job log is copied to `log.<solver>` first.
- `continuity.csv` — local, global, and cumulative continuity errors per iteration.
- `profile.csv` — from `validation.json` `points` or `radial_bins`, otherwise `validation_summary.json` `radial_profile`, otherwise the latest-time `postProcessing/**/radial*_p_U.xy` sample (`radial9` preferred; OpenFOAM `sets` columns are `x p Ux Uy Uz`, so `Ux` is used and `p` is never treated as velocity), otherwise `figures/*_profile.csv`. If none of those have profile rows, the tool says so and does not write a header-only `profile.csv`.
- `mesh_convergence.json` — `checkMesh` status, iteration count, final residuals versus `system/fvSolution` `residualControl`, last continuity errors, and inlet/outlet mass balance from `postProcessing/` `surfaceFieldValue` output or solver-log `surfaceFieldValue` lines. Max non-orthogonality is read from `Max non-orthogonality = …` and from OpenFOAM v2506 `Mesh non-orthogonality Max: …`. The latest `inletPhi`/`outletPhi` sample is used when those files exist, including the older `inMassFlow`/`outMassFlow` names.
- `residuals.svg`, and `profile.svg` when profile data exists.

Missing optional inputs are recorded as notes. The tool does not fail just because `log.checkMesh`, `validation.json`, or mass-flux output is absent. Case templates and committed project dictionaries record inlet and outlet `phi` with OpenFOAM v2506 `surfaceFieldValue` function objects.

## `archive_case_results`

Copies a compact, size-capped results bundle from a solved workspace case into `cases/projects/<project_name>/results/<run_date>_<run_label>/`. `case_dir` is path-jailed to the workspace or repository. `project_name` must match `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`. `run_label` defaults to `voice_run`. `run_date` defaults to today (`YYYY-MM-DD`). A Case Study #1 follow-up run created from `laminar-pipe-flow-case2-3d-r<N>-<label>` can be archived into the parent Case Study #1 folder by passing `project_name="laminar-pipe-flow-case2-3d"` and `run_label="r<N>_<label>"`. The workspace case stays an approved public demo because its source project is on the allow-list; the destination project must also be approved.

`confirm` defaults to false. That call is a dry-run preview: destination folder, files to copy with byte sizes, skipped or excluded paths and why, the `.gitignore` exception lines, and the branch/PR plan. Nothing is written and git is not touched. If the planned branch `results/<project_name>/<run_date>_<run_label>` already exists locally or on `origin`, the preview still writes nothing and notes that confirm will reuse that branch for the same project and `run_label`.

When `confirm=true`, the tool writes `RESULTS.md`, copies the allow-list, updates `.gitignore` idempotently, and updates the project `case.yaml` and `README.md` `## Results` section. Allow-listed files are `job.json`, `vcfd.json`, `validation.json`, `validation_summary.json`, compact solver logs (`log.*`, `solver.log`, tailed if oversized), and small `.csv` / `.json` / `.md` / `.txt` / `.png` / `.svg` / `.dat` / `.pdf` files from the case root or `postProcessing/`, `figures/`, `renders/`, and `analysis/`. `build_run_artifacts` outputs under `analysis/` (`residuals.csv`, `continuity.csv`, `profile.csv`, `mesh_convergence.json`, `residuals.svg`, `profile.svg`) are included when present and within the cap. Time directories, `processor*`, `constant/polyMesh/`, `VTK/`, `.vtk` / `.vtu` / `.vtp`, `.stl`, `.msh`, archives, files over 2 MB, and bundles over 10 MB are skipped. If `validation.json` exceeds the per-file cap, it is still skipped and the preview, confirm summary, and `RESULTS.md` note that `validation_summary.json` was archived instead. `RESULTS.md` quotes the compact summary's key numbers when that file is present.

`deliverables` defaults to false, which keeps the previous archive behavior. When `deliverables=true`, the archived results directory also receives `HANDOFF.md` and `REPORT.pdf`. The handoff notes cover the run overview, solver and OpenFOAM v2506, mesh and convergence metrics from `analysis/mesh_convergence.json`, `log.checkMesh`, `validation.json`, and `RESULTS.md` when those files exist, the deliverable inventory, `scripts/package_client_case.sh` instructions, and the CFD simulation and modeling disclaimer (not licensed PE design sign-off). `REPORT.pdf` is a pure-Python summary of setup, quantitative results, mesh and convergence metrics, artifact inventory, and the same disclaimer. Missing optional inputs degrade to notes. The tool `data` then includes `report_pdf` and `handoff_md`.

`confirm=true` returns an `operation_id` immediately. Poll `get_operation_status` for the commit SHA, push status, and pull request. Asking again for the same project, date, and `run_label` while that archive is running returns the same operation id.

`open_pr=false` writes the local bundle only. `open_pr=true` (the default) with `confirm=true` requires an authenticated `gh` CLI, then creates an isolated temporary git worktree from `origin/master` (falling back to `master` or `HEAD`) without tracking master, writes the bundle and metadata inside that worktree, stages only the results folder, `.gitignore`, `cases/projects/.gitignore`, `case.yaml`, and `README.md`, commits on branch `results/<project_name>/<run_date>_<run_label>`, pushes, and runs `gh pr create --base master`. Each git or gh command uses `VCFD_ARCHIVE_GIT_TIMEOUT_SEC` (default 300 seconds). The caller's checkout, current branch, and unrelated local edits stay untouched. Confirm is idempotent for the same project and `run_label`: an existing local branch or leftover archive worktree is reused when it already holds that destination, the branch is rebased onto current master when that is safe, a remote branch is pushed or left unchanged, and an existing pull request for that head is returned instead of opening a duplicate. The result summary states the commit SHA, whether the branch was pushed, and the pull request URL or the exact error. The temporary worktree is removed on success and failure. If a commit exists and was not pushed, the local branch is kept. `auto_merge=true` then runs `gh pr merge <pr_url> --squash --auto`. In `VCFD_OPENFOAM_MODE=mock`, `confirm=false` is still a preview; `confirm=true` writes the bundle and records the git/gh argv lists without GitHub auth or network access.

## `visualize_case`

Writes a parameterized ParaView Python script for a solved case and either opens the live GUI or renders headless figures. `case_dir` is path-jailed to the workspace or repository. The tool creates `<case>/<case_name>.foam` when that marker is missing and writes the script to `<case>/figures/<output_name>.py`.

Defaults: `field="U"`, `component="Magnitude"`, `filters=["slice"]`, `mode="gui"`, `camera="isometric"`, `slice_axis="z"`, `time_step="latest"`. `field` must match `^[A-Za-z][A-Za-z0-9_.-]{0,31}$` (`U`, `p`, `k`, `omega`, `nut`, `T`, `wallShearStress`). `component` is `Magnitude`, `X`, `Y`, or `Z`. Allowed filters are `slice`, `streamlines`, `glyph`, and `plot_over_line`. Unknown names fail with a clear message. `camera` is `isometric`, `xy`, `xz`, `yz`, or `auto`. `slice_axis` is `x`, `y`, or `z` and places the slice on the bounding-box center. `time_step` is `latest` or a numeric time string. `output_name` is an optional slug `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`; the default is `view_<field>_<filters>`.

The generated script uses `paraview.simple`, matching `scripts/pvbatch/`. It opens the `.foam` file with `OpenFOAMReader`, enables cell and point arrays, jumps to the requested time, and reads dataset bounds at run time so slice origin, streamline seeds, glyph scale, and plot-over-line endpoints fit the loaded geometry. The view is colored by `field` (and `component` for vectors), the transfer function is rescaled to the data range, and a scalar bar is shown.

- `slice` cuts a plane at the bounding-box center with the requested normal and leaves the base mesh as a translucent outline.
- `streamlines` seeds a `StreamTracer` line across the bounds and colors the tubes by `field`.
- `glyph` draws arrows scaled to the bounding-box length.
- `plot_over_line` samples the principal axis through the bounds. In batch mode the script also writes `<output_name>_profile.csv`.

`mode="gui"` launches `paraview --script=<script>` detached and returns `pid`, `script_path`, `foam_path`, and `command`. `mode="batch"` runs `pvbatch <script>` with a timeout and writes `<case>/figures/<output_name>.png` at 1600×900. Those PNG and CSV files sit under `figures/`, which `archive_case_results` already copies into a compact results bundle.

`VCFD_PARAVIEW_CMD` and `VCFD_PVBATCH_CMD` override binary discovery. Empty discovery uses `PATH`, then macOS `/Applications/ParaView-*.app` newest first and `/Applications/ParaView.app`, checking both `Contents/MacOS/{paraview,pvbatch}` and `Contents/bin/{paraview,pvbatch}` (official Mac builds put `pvbatch` in `Contents/bin`). Commands are argv lists, never a shell string. If the required binary is missing in docker or native mode, the tool fails with an actionable message and still returns `script_path` so the script can be inspected or run by hand.

In `VCFD_OPENFOAM_MODE=mock`, the tool writes the real ParaView script, creates the `.foam` marker, records the argv that would run, and in batch mode writes a tiny placeholder PNG (and a placeholder CSV when `plot_over_line` is requested). `data.mock` is true. CI needs no ParaView install.

## `paraview_capture`

Renders a named ParaView preset. Allowed presets are `slice` and `deliverables`. `case_dir` is path-jailed to the workspace or repository.

`preset="deliverables"` writes a publication-ready three-PNG bundle at 1920×1080 with a white background:

- `velocity_slice.png` — velocity magnitude slice with scalar bar and title
- `pressure_slice.png` — pressure slice with scalar bar and title
- `mesh_overview.png` — surface-with-edges mesh overview

The default output directory is `<case>/renders/`. Pass `output_dir` to choose another folder inside the case. If `U` or `p` is missing, that slice is skipped and a warning is returned; the mesh overview is still written. Two-dimensional and wedge cases pick the thin axis for the slice normal and camera. `dry_run=true` writes the `pvbatch` script and reports planned PNG paths without rendering.

The same bundle is available from `visualize_case(..., preset="deliverables")` and from `uv run python scripts/paraview_render.py <case> --preset deliverables`. Mock mode writes placeholder PNGs. `data.png_paths` lists the generated files.

Client case archives are built with `./scripts/package_client_case.sh <case>`. Default format is `.tar.zst` when `zstd` is installed, otherwise `.tar.gz`. The default archive includes `0/` or `0.orig/`, `constant/`, `system/`, and optional notes, `log.checkMesh`, `analysis/`, and `renders/`. Pass `--include-latest-time` to add the latest solved time directory. Secrets, processor directories, VTK, and vCFD automation paths are excluded.
