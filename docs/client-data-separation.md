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

The same publication rules run in the shared checker used by git hooks, `archive_case_results`, and CI. A page folder must match an approved public project.

## Shared S3 paths

Shared sync in both directions is public-only: only approved public projects and stamped public workspace runs move through `vcfd-projects`. If the allow-list cannot be read, the sync fails closed. `export_for_paraview` and `stage_gpu_run` use the client's mapped bucket for client cases. Public ParaView download helpers refuse a mapped client bucket and will not unpack those objects into the repository.

## Client S3 path

Client inputs, results, and deliverables move only through that client's mapped private bucket. The tools never call git or gh, never write client files into the repository, and never use `vcfd-projects` or another client's bucket. Unknown clients, unmarked cases, mismatched `client_id` values, missing mappings, and shared buckets fail before any transfer.

| Tool | Role |
| --- | --- |
| `upload_client_inputs` | Copy local input files from a directory outside the repo into `s3://<client-bucket>/inputs/<case>/` |
| `fetch_client_inputs` | Download those inputs into `<client cases_root>/.inputs/<case>/`. If the private case already exists, also copy them into `<case>/client_inputs/` |
| `apply_client_inputs` | Copy fetched inputs from `.inputs/<case>/` into the private client case under `client_inputs/` |
| `archive_client_results` | Build compact results, `HANDOFF.md`, `REPORT.pdf`, analysis, renders, and the packaged case archive, then upload them to `s3://<client-bucket>/results/<case>/<date>_<label>/` |

Uploads, fetches, and apply preview by default (`confirm=false`). `confirm=true` transfers or copies. Each uploaded object stores a SHA-256 checksum, and downloads fail if the stored checksum is missing or does not match. A download that fails verification is deleted from `.inputs/<case>/` and is not recorded as verified. `apply_client_inputs` copies only files whose checksums were verified at fetch time. Secrets and credential files are skipped. Path traversal and unsafe symlinks are refused. Partial failures list the files that succeeded and the files that failed. Verified local working files are left in place.

Typical client workflow:

1. `upload_client_inputs`
2. `fetch_client_inputs`
3. `create_case` with `classification="private_client"` and `client_id` if the case does not exist yet
4. `apply_client_inputs` so the fetched files land in `<case>/client_inputs/`
5. Run the case, then `archive_client_results`

`.inputs/` is reserved and is not treated as a case directory, so fetching inputs does not block `create_case` for the same name.

The same path is available from the command line:

```bash
./scripts/client-s3.sh upload-inputs --client-id example-client --case-name run1 --source-dir "$HOME/.vcfd/clients/example-client/incoming"
./scripts/client-s3.sh fetch-inputs --client-id example-client --case-name run1 --confirm
./scripts/client-s3.sh apply-inputs --client-id example-client --case-name run1 --confirm
./scripts/client-s3.sh archive --case-name run1 --client-id example-client --confirm
```

`archive_case_results` remains the public-demo path into `cases/projects/` and GitHub.

## Git hooks and CI

One checker, `python -m vcfd.repo_guard`, blocks client data, private or unmarked cases, client archives, client configuration, and unapproved projects or web case pages. Existing public case studies, templates, source code, tests, and documentation stay committable. Error messages name the path and the reason. They do not print file contents.

Enable the hooks once per checkout:

```bash
./scripts/install-git-hooks.sh
```

The installer writes `.git/hooks/pre-commit` and `.git/hooks/pre-push`. If either hook already exists and was not written by this installer, it refuses to overwrite that file. Pre-commit inspects the staged index, not the working tree. Pre-push inspects every commit being pushed, so a client file added in one commit and deleted in a later commit is still caught. New branches, deletions, renames, and filenames with spaces are handled. Both hooks resolve the main worktree with `git rev-parse --git-common-dir` and run the checker with that checkout's existing `.venv` (or `uv sync` in the main worktree only). A linked worktree such as the temporary `archive_case_results` checkout therefore does not build a new `.venv`. After pulling hook changes, re-run `./scripts/install-git-hooks.sh` so `.git/hooks` is updated.

`archive_case_results` runs the same checker in its temporary worktree after staging and again after the commit, before `git push`. That check does not depend on hooks being installed. A failure stops the archive before anything is pushed.

CI runs `python -m vcfd.repo_guard check-ci` on pull requests and pushes to `master` as a backstop.

You can also run the checker by hand:

```bash
uv run python -m vcfd.repo_guard check-staged
uv run python -m vcfd.repo_guard check-tree
```

## Manual setup after merge

1. Copy `config/clients.example.json` to `~/.vcfd/clients.json`.
2. Replace the dummy client id, bucket, GPU host, and SSH key with the real per-client values. Keep that file outside the repo. Each client needs its own bucket.
3. Create the private S3 buckets in AWS yourself until the owner approves a deploy. A draft per-client CloudFormation template is in [`deploy/aws/client/isolation.yaml`](../deploy/aws/client/isolation.yaml). It is not deployed from this repository. See [client-aws-isolation.md](client-aws-isolation.md).
4. Create `~/.vcfd/clients/<client_id>/` or set `cases_root` in the mapping to another directory outside the repo.
5. Point `VCFD_CLIENTS_CONFIG` and `VCFD_CLIENT_CASES_ROOT` at those paths if you do not use the defaults.
6. Keep using the shared `openfoam-gpu` host and `vcfd-projects` bucket only for approved public demos.
7. If you still have unmarked public workspace runs from before this change, preview and then confirm `migrate-public-workspace`.
8. Run `./scripts/install-git-hooks.sh` in the local checkout so pre-commit and pre-push refuse client data.
