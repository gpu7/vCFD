# Client data separation

This repository is public. Every case study on the website and in GitHub is a public-facing result. None of those pages or archives are derived from client projects. Client data and results stay out of git.

## Classification

Every case is classified at creation as `public_demo` or `private_client`.

- Approved public templates and projects are listed in [`cases/public_demos.json`](../cases/public_demos.json). Existing committed case studies were migrated onto that list.
- Every new case needs an explicit `classification`. Omitting it fails closed.
- New public work still needs an approved public template or project. Passing `classification="public_demo"` for anything else fails.
- Client work must pass `classification="private_client"` and a `client_id` that exists in the local clients config.
- Unmarked cases are private. Existing public workspace runs are migrated explicitly:

```bash
uv run python -m vcfd.publication migrate-public-workspace
uv run python -m vcfd.publication migrate-public-workspace --confirm
```

- Private or conflicting markers always win, including on an allow-listed project directory.
- A client case cannot be converted into a public demo through a normal workflow.
- `scripts/adapt_case.py` requires `--classification`. Client adaptations are written to the client's mapped cases root outside the repo. Invalid client configuration fails before any files are written.
- Migration never promotes a case that has a `client_id` or other client indicators.

## Where files live

| Kind | Location |
| --- | --- |
| Public demo runs | `cases/workspace/` (gitignored) |
| Public archives | `cases/projects/<name>/` |
| Client working files | `VCFD_CLIENT_CASES_ROOT`, default `~/.vcfd/clients/<client_id>/` |
| Per-client mapping | `VCFD_CLIENTS_CONFIG`, default `~/.vcfd/clients.json` |

The committed example is [`config/clients.example.json`](../config/clients.example.json). It uses dummy values only. Do not write real client names, bucket names, hosts, or key paths into this repository.

Client paths are jailed outside the repo. Path traversal and symlinks that resolve into the repository are refused.

## Per-client mapping

Each client maps to its own S3 bucket, GPU host, and SSH key. An unknown client, a missing field, a shared `vcfd-projects` bucket, or the shared `openfoam-gpu` host stops with an error before any transfer or run. Client runs do not fall back to the shared GPU host, local CPU, or `vcfd-projects`.

Public demos keep the current `start_solver` `backend="auto"` behavior: prefer an already-running `openfoam-gpu` host, then fall back to local CPU if that host is unreachable. Nothing in this path launches EC2.

## Publication guards

`archive_case_results` refuses a case that is not an approved public demo, and refuses a destination project that is not on the allow-list. The refusal happens during preview and confirmation, whether or not `open_pr` is set, and before anything is written.

Case-study pages under `web/cases/` are written by hand from [`web/cases/_template/`](../web/cases/_template/). There is no page generator in this PR. Validate pages with:

```bash
uv run python -m vcfd.publication check-web
```

Later git hooks and CI can call the same check. A page folder must match an approved public project.

## Shared S3 paths

Until a later S3-only client archive path lands, client cases must not upload to the shared bucket. `export_for_paraview` and `stage_gpu_run` use the client's mapped bucket. Shared sync in both directions is public-only: only approved public projects and stamped public workspace runs move through `vcfd-projects`. If the allow-list cannot be read, the sync fails closed.

## Manual setup after merge

1. Copy `config/clients.example.json` to `~/.vcfd/clients.json`.
2. Replace the dummy client id, bucket, GPU host, and SSH key with the real per-client values. Keep that file outside the repo.
3. Create `~/.vcfd/clients/<client_id>/` or set `cases_root` in the mapping to another directory outside the repo.
4. Point `VCFD_CLIENTS_CONFIG` and `VCFD_CLIENT_CASES_ROOT` at those paths if you do not use the defaults.
5. Keep using the shared `openfoam-gpu` host and `vcfd-projects` bucket only for approved public demos.
6. If you still have unmarked public workspace runs from before this change, preview and then confirm `migrate-public-workspace`.
