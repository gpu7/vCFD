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
| `compare_to_analytical` | Hagen–Poiseuille comparison |
| `export_for_paraview` | foamToVTK + zip, including Curle files. `open_paraview=true` launches ParaView on the VTK directory |
| `describe_openfoam_runtime` | Image, CPU/GPU runtime, platform |
| `create_adapted_case` | Write a Curle case from parameter overrides |
| `validate_setup` | Dictionary and Curle check before `start_solver` |
| `stage_gpu_run` | Price and upload a case for a separate GPU worker. Does not launch |
| `get_gpu_run_status` | Read that worker's status |

The short cylinder demo (`create_case` → `generate_mesh` → `check_mesh` → `start_solver` → `summarize_results` → `export_for_paraview`) is in [aeroacoustics.md](aeroacoustics.md). The tandem baseline plus the 30 m/s adaptation is in [demos/tandem-adapted/README.md](demos/tandem-adapted/README.md). `create_adapted_case` and `stage_gpu_run` are the adaptation and GPU staging steps. Staging does not launch an instance.
