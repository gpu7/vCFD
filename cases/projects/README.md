# Named projects

Three places in this repository hold public demo cases:

| Path | What it is |
| --- | --- |
| `cases/templates/` | Reusable public demo templates. Committed. |
| `cases/workspace/` | Live public demo run directories. Gitignored. |
| `cases/projects/<name>/` | A named public project kept in Git. |

Approved public demos are listed in [`cases/public_demos.json`](public_demos.json). Client working files stay outside the repository. Git hooks and CI refuse unapproved project folders. See [docs/client-data-separation.md](../../docs/client-data-separation.md).

Run public demos in `cases/workspace/`. `create_case` with `project` set to a directory name copies that project into the workspace and does not rewrite its dictionaries. Copy into `cases/projects/<name>/` only the files you intend to keep: `README.md`, `case.yaml`, `system/`, `constant/`, `0/`, `0.orig/`, and notes. `archive_case_results` refuses any case or project that is not an approved public demo.

This directory ignores transient output: `VTK/`, `processor*`, `*.zip`, `postProcessing/`, `dynamicCode/`, and solved time directories (`0.1/`, `100/`, `2000/`, and the same names one level deeper). `0/` and `0.orig/` stay eligible to commit. A project folder may start with a digit; the time-directory rules apply inside the case, not to the project name.

Campaign timings and figures, when they are committed, go in `results/<date>_<label>/` as `RESULTS.md`, small CSVs, scripts, and final figures. The harness itself is documented in [docs/campaign-benchmark.md](../../docs/campaign-benchmark.md). Case Study #2 is [`branching-airway-3d`](branching-airway-3d/README.md): idealized, illustrative geometry — not patient-specific clinical data. Case Study #3 is [`inhaler-passage-3d`](inhaler-passage-3d/README.md): idealized, illustrative geometry — not a specific commercial device. Case Study #3b is [`inhaler-passage-3d-pimple`](inhaler-passage-3d-pimple/README.md): the laminar transient `pimpleFoam` variant of that same geometry. Case Study #4 is [`laminar-elbow-90-3d`](laminar-elbow-90-3d/README.md): independent demo geometry for a 90-degree plain-bore elbow. Case Study #1 improvement-campaign follow-ups are the six `laminar-pipe-flow-case2-3d-r*` projects listed in [`cases/public_demos.json`](../public_demos.json).
