# MCP Tools

| Tool | Description |
|------|-------------|
| `list_templates` | Available case templates |
| `list_cases` | Workspace cases + status |
| `create_case` | Create from template |
| `describe_case` | Overview of one case |
| `delete_case` | Delete (confirm) |
| `clean_case` | Remove times/VTK (confirm) |
| `set_pipe_parameters` | Geometry/fluid/mesh for pipe |
| `generate_mesh` | blockMesh |
| `check_mesh` | checkMesh summary |
| `start_solver` | Background solver → job_id |
| `get_job_status` | Poll job |
| `get_logs` | Log tail |
| `stop_job` | Stop running job |
| `summarize_results` | Spoken results summary |
| `compare_to_analytical` | Hagen–Poiseuille velocity and pressure comparison. Fails if `U` or `p` cannot be read |
| `export_for_paraview` | foamToVTK + zip, including Curle files. `open_paraview=true` opens `<case>/<case>.foam` as a wireframe in a solid color |
| `describe_openfoam_runtime` | Image, CPU/GPU runtime, platform |
| `create_adapted_case` | Write a Curle case from parameter overrides |
| `validate_setup` | Dictionary and Curle check before `start_solver` |
| `stage_gpu_run` | Price and upload a case for a separate GPU worker. Does not launch |
| `get_gpu_run_status` | Read that worker's status |

## `compare_to_analytical`

Compares a solved Hagen–Poiseuille pipe with the laminar analytical solution. The tool reads the latest solved time directory.

- A missing solved time, or a missing, truncated, or unreadable `U` or `p`, returns `success: false`. The analytical parabola is not substituted for a field that could not be read.
- Velocity samples are axial speed on each radial band. `max_rel_error` is the maximum of `|u_numerical − u_analytical| / u_centerline`, with `u_centerline = 2 U_bulk`. The local analytical speed is not the denominator, because it is zero at the wall. `rel_error_normalization` is `centerline_velocity`.
- Incompressible OpenFOAM stores kinematic pressure `p/ρ` (m²/s²), dimensions `[0 2 -2 0 0 0 0]`. The sampled inlet-to-outlet drop is multiplied by the case density and compared, in pascals, with `Δp = 32 μ L U_bulk / D²`. That is the same as `8 μ L Q / (π R⁴)` with `Q = U_bulk π R²`. The result includes `delta_p_sampled_pa`, `delta_p_analytical_pa`, and `delta_p_rel_error`.
- Mock mode writes a placeholder uniform field. The tool still returns those numbers and sets `validating` to false. A mock comparison is not evidence that a solver matched the theory. Docker and native runs set `validating` to true when the fields were read. A large error on a real run means the profile or the pressure drop disagreed with theory.

The short cylinder demo (`create_case` → `generate_mesh` → `check_mesh` → `start_solver` → `summarize_results` → `export_for_paraview`) is in [aeroacoustics.md](aeroacoustics.md). The tandem baseline plus the 30 m/s adaptation is in [demos/tandem-adapted/README.md](demos/tandem-adapted/README.md). `create_adapted_case` and `stage_gpu_run` are the adaptation and GPU staging steps. Staging does not launch an instance.
