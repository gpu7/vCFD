# Named projects

Three places hold cases:

| Path | What it is |
| --- | --- |
| `cases/templates/` | Reusable templates. Committed. |
| `cases/workspace/` | Live run directories. Gitignored. |
| `cases/projects/<name>/` | A named project or case we want in Git. |

Run the solver in `cases/workspace/`. `create_case` with `project` set to a directory name copies that project into the workspace and does not rewrite its dictionaries. Copy into `cases/projects/<name>/` only the files you intend to keep: `README.md`, `case.yaml`, `system/`, `constant/`, `0/`, `0.orig/`, and notes.

This directory ignores transient output: `VTK/`, `processor*`, `*.zip`, `postProcessing/`, `dynamicCode/`, and solved time directories (`0.1/`, `100/`, `2000/`, and the same names one level deeper). `0/` and `0.orig/` stay eligible to commit. A project folder may start with a digit; the time-directory rules apply inside the case, not to the project name.

Campaign timings and figures, when they are committed, go in `results/<date>_<label>/` as `RESULTS.md`, small CSVs, scripts, and final figures. The harness itself is documented in [docs/campaign-benchmark.md](../../docs/campaign-benchmark.md). Case Study #2 is [`branching-airway-3d`](branching-airway-3d/README.md): idealized, illustrative geometry — not patient-specific clinical data. Case Study #3 is [`inhaler-passage-3d`](inhaler-passage-3d/README.md): idealized, illustrative geometry — not a specific commercial device.
