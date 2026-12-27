"""Keep client data out of the public git repository.

One checker is shared by pre-commit, pre-push, archive_case_results, and CI.
Error messages name paths and reasons. They never print file contents.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

from vcfd.classification import (
    PRIVATE_CLIENT,
    PUBLIC_DEMO,
    ClassificationError,
    PublicDemos,
)

ZERO_SHAS = frozenset({"0" * 40, "0" * 64})
PUBLIC_DEMOS_PATH = "cases/public_demos.json"
WEB_SKIP = frozenset({"_template"})
CLIENT_CONFIG_NAMES = frozenset({"clients.json"})
ALLOWED_CLIENT_CONFIG = frozenset({"config/clients.example.json"})
BLOCKED_PREFIXES = (
    "cases/workspace/",
    "cases/work/",
    ".inputs/",
    "client_inputs/",
)
BLOCKED_DIR_NAMES = frozenset({".inputs", "client_inputs", ".vcfd"})
ARCHIVE_SUFFIXES = (".tar.zst", ".tar.gz", ".tgz", ".tar.zst.sha256", ".tar.gz.sha256")
CASE_ROOT_META = "vcfd.json"


class RepoGuardError(ValueError):
    """Raised when git inspection fails closed."""


def _git(
    repo: Path,
    args: Sequence[str],
    *,
    check: bool = True,
    input_bytes: bytes | None = None,
) -> subprocess.CompletedProcess[bytes]:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            input=input_bytes,
            check=False,
        )
    except FileNotFoundError as exc:
        raise RepoGuardError("git is not available.") from exc
    if check and proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace").strip()
        raise RepoGuardError(err or f"git {' '.join(args)} failed.")
    return proc


def _git_text(repo: Path, args: Sequence[str], *, check: bool = True) -> str:
    return _git(repo, args, check=check).stdout.decode("utf-8", "replace")


def repo_root_from(path: Path | None = None) -> Path:
    start = (path or Path.cwd()).resolve()
    proc = _git(start, ["rev-parse", "--show-toplevel"], check=False)
    if proc.returncode != 0:
        raise RepoGuardError("Not inside a git repository.")
    return Path(proc.stdout.decode("utf-8", "replace").strip())


def _is_zero_sha(value: str) -> bool:
    text = value.strip()
    return not text or text in ZERO_SHAS or set(text) == {"0"}


def _split_z(payload: bytes) -> list[str]:
    if not payload:
        return []
    parts = payload.split(b"\0")
    if parts and parts[-1] == b"":
        parts = parts[:-1]
    return [item.decode("utf-8", "surrogateescape") for item in parts]


def parse_name_status_z(payload: bytes) -> list[tuple[str, str, str | None]]:
    """Parse `git diff --name-status -z`. Returns (status, path, old_path)."""
    tokens = _split_z(payload)
    entries: list[tuple[str, str, str | None]] = []
    index = 0
    while index < len(tokens):
        status = tokens[index]
        index += 1
        if not status:
            continue
        code = status[0]
        if code in {"R", "C"}:
            if index + 1 >= len(tokens):
                raise RepoGuardError("Truncated rename or copy in git name-status output.")
            old_path = tokens[index]
            new_path = tokens[index + 1]
            index += 2
            entries.append((status, new_path, old_path))
            continue
        if index >= len(tokens):
            raise RepoGuardError("Truncated path in git name-status output.")
        path = tokens[index]
        index += 1
        entries.append((status, path, None))
    return entries


def _empty_tree(repo: Path) -> str:
    return _git_text(repo, ["hash-object", "-t", "tree", "/dev/null"]).strip()


def _has_head(repo: Path) -> bool:
    proc = _git(repo, ["rev-parse", "--verify", "--quiet", "HEAD"], check=False)
    return proc.returncode == 0


def list_index_paths(repo: Path) -> list[str]:
    return _split_z(_git(repo, ["ls-files", "-z", "--cached"]).stdout)


def list_tree_paths(repo: Path, treeish: str) -> list[str]:
    return _split_z(_git(repo, ["ls-tree", "-r", "-z", "--name-only", treeish]).stdout)


def read_index_blob(repo: Path, path: str) -> bytes | None:
    proc = _git(repo, ["cat-file", "-p", f":{path}"], check=False)
    if proc.returncode != 0:
        return None
    return proc.stdout


def read_tree_blob(repo: Path, treeish: str, path: str) -> bytes | None:
    proc = _git(repo, ["cat-file", "-p", f"{treeish}:{path}"], check=False)
    if proc.returncode != 0:
        return None
    return proc.stdout


def _posix(path: str) -> str:
    """Normalize a git path without stripping leading dots from names."""
    posix = path.replace("\\", "/")
    while posix.startswith("./"):
        posix = posix[2:]
    return posix.lstrip("/")


def _parts(path: str) -> tuple[str, ...]:
    return tuple(part for part in _posix(path).split("/") if part not in {"", "."})


def _is_client_archive(path: str) -> bool:
    name = Path(_posix(path)).name.lower()
    return any(name.endswith(suffix) for suffix in ARCHIVE_SUFFIXES)


def _is_client_config(path: str) -> bool:
    posix = _posix(path)
    if posix in ALLOWED_CLIENT_CONFIG:
        return False
    name = Path(posix).name
    if name in CLIENT_CONFIG_NAMES:
        return True
    if posix == "config/clients.json":
        return True
    return False


def path_block_reason(path: str) -> str | None:
    """Return a reason if the path itself is forbidden, else None."""
    posix = _posix(path)
    parts = _parts(posix)
    if not parts:
        return None
    if _is_client_config(posix):
        return "client configuration stays outside the public repository"
    if _is_client_archive(posix):
        return "client case archives stay in private S3, not git"
    if any(part in BLOCKED_DIR_NAMES for part in parts):
        return "client working files and fetched inputs stay out of git"
    for prefix in BLOCKED_PREFIXES:
        if posix == prefix.rstrip("/") or posix.startswith(prefix):
            return "runtime or client case files stay out of git"
    if parts[0] == "cases" and len(parts) >= 2 and parts[1] == "workspace":
        return "runtime or client case files stay out of git"
    return None


def _load_demos_from_blob(data: bytes | None) -> PublicDemos:
    if data is None:
        raise ClassificationError(
            "Public demo allow-list is missing. Publication checks fail closed."
        )
    try:
        parsed = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ClassificationError("Public demo allow-list could not be read.") from exc
    if not isinstance(parsed, dict):
        raise ClassificationError("Public demo allow-list must be a JSON object.")
    templates = parsed.get("templates") or []
    projects = parsed.get("projects") or []
    if not isinstance(templates, list) or not isinstance(projects, list):
        raise ClassificationError("Public demo allow-list must list templates and projects.")
    return PublicDemos(
        templates=frozenset(str(item).strip() for item in templates if str(item).strip()),
        projects=frozenset(str(item).strip() for item in projects if str(item).strip()),
    )


def _parse_meta(data: bytes | None) -> dict[str, object] | None:
    if data is None:
        return None
    try:
        parsed = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _meta_block_reason(path: str, meta: dict[str, object] | None, *, case_root: bool) -> str | None:
    if meta is None:
        if case_root:
            return "case metadata is missing or unreadable"
        return None
    classification = meta.get("classification")
    client_id = meta.get("client_id")
    if classification == PRIVATE_CLIENT:
        return "private client cases stay out of the public repository"
    if isinstance(client_id, str) and client_id.strip():
        return "client identifiers stay out of the public repository"
    if case_root:
        if classification != PUBLIC_DEMO:
            return "unmarked cases are private and stay out of the public repository"
        if meta.get("approved_public") is not True:
            return "case is not an approved public demo"
    elif classification not in {None, "", PUBLIC_DEMO}:
        return "case metadata is not an approved public demo"
    return None


def _case_root_for(path: str) -> tuple[str, str, str] | None:
    parts = _parts(path)
    if len(parts) >= 4 and parts[0] == "cases" and parts[1] in {"projects", "templates"}:
        return parts[1], parts[2], "/".join(parts[:3])
    return None


def _web_case_name(path: str) -> str | None:
    parts = _parts(path)
    if len(parts) >= 3 and parts[0] == "web" and parts[1] == "cases":
        return parts[2]
    return None


def check_paths_and_blobs(
    paths: Iterable[str],
    blobs: dict[str, bytes | None],
    *,
    demos: PublicDemos,
) -> list[str]:
    """Check a snapshot of paths. `blobs` maps path to file bytes."""
    errors: list[str] = []
    seen: set[str] = set()
    path_list = [_posix(path) for path in paths]
    path_set = set(path_list)

    def add(path: str, reason: str) -> None:
        message = f"Refusing '{path}': {reason}."
        if message not in seen:
            seen.add(message)
            errors.append(message)

    for path in path_list:
        reason = path_block_reason(path)
        if reason:
            add(path, reason)
            continue
        web_name = _web_case_name(path)
        if web_name and web_name not in WEB_SKIP and web_name not in demos.projects:
            add(path, "web case page is not an approved public demo")
            continue
        parts = _parts(path)
        if (
            len(parts) == 3
            and parts[0] == "cases"
            and parts[1] == "projects"
            and parts[2] not in {".gitignore", "README.md"}
        ):
            add(path, "project is not an approved public demo")
            continue
        root = _case_root_for(path)
        if root is None:
            if path.endswith("/" + CASE_ROOT_META) or path == CASE_ROOT_META:
                meta = _parse_meta(blobs.get(path))
                meta_reason = _meta_block_reason(path, meta, case_root=False)
                if meta_reason:
                    add(path, meta_reason)
            continue
        kind, name, prefix = root
        allowed = demos.projects if kind == "projects" else demos.templates
        if name not in allowed:
            label = "project" if kind == "projects" else "template"
            add(path, f"{label} is not an approved public demo")
            continue
        meta_path = f"{prefix}/{CASE_ROOT_META}"
        if path == meta_path or path.endswith("/" + CASE_ROOT_META):
            case_root = path == meta_path
            meta = _parse_meta(blobs.get(path))
            meta_reason = _meta_block_reason(path, meta, case_root=case_root)
            if meta_reason:
                add(path, meta_reason)

    project_names = {
        parts[2]
        for path in path_list
        if (parts := _parts(path))
        and len(parts) >= 4
        and parts[0] == "cases"
        and parts[1] == "projects"
        and parts[2] not in {".gitignore", "README.md"}
    }
    for name in sorted(project_names):
        if name not in demos.projects:
            add(f"cases/projects/{name}", "project is not an approved public demo")
            continue
        meta_path = f"cases/projects/{name}/{CASE_ROOT_META}"
        if meta_path not in path_set:
            add(meta_path, "unmarked cases are private and stay out of the public repository")
            continue
        meta_reason = _meta_block_reason(
            meta_path, _parse_meta(blobs.get(meta_path)), case_root=True
        )
        if meta_reason:
            add(meta_path, meta_reason)

    template_names = {
        parts[2]
        for path in path_list
        if (parts := _parts(path))
        and len(parts) >= 4
        and parts[0] == "cases"
        and parts[1] == "templates"
    }
    for name in sorted(template_names):
        if name not in demos.templates:
            add(f"cases/templates/{name}", "template is not an approved public demo")
            continue
        meta_path = f"cases/templates/{name}/{CASE_ROOT_META}"
        if meta_path not in path_set:
            add(meta_path, "unmarked cases are private and stay out of the public repository")
            continue
        meta_reason = _meta_block_reason(
            meta_path, _parse_meta(blobs.get(meta_path)), case_root=True
        )
        if meta_reason:
            add(meta_path, meta_reason)

    web_names = {
        name
        for path in path_list
        if (name := _web_case_name(path)) and name not in WEB_SKIP
    }
    for name in sorted(web_names):
        if name not in demos.projects:
            add(f"web/cases/{name}", "web case page is not an approved public demo")
            continue
        project_meta = f"cases/projects/{name}/{CASE_ROOT_META}"
        if project_meta not in path_set:
            add(
                f"web/cases/{name}",
                "web case page has no matching approved public project",
            )

    return errors


def _blobs_for_paths(
    repo: Path,
    paths: Iterable[str],
    *,
    treeish: str | None,
    index: bool,
) -> dict[str, bytes | None]:
    blobs: dict[str, bytes | None] = {}
    for path in paths:
        if index:
            blobs[path] = read_index_blob(repo, path)
        elif treeish is not None:
            blobs[path] = read_tree_blob(repo, treeish, path)
        else:
            blobs[path] = None
    return blobs


def check_index(repo: Path) -> list[str]:
    paths = list_index_paths(repo)
    blobs = _blobs_for_paths(repo, paths, treeish=None, index=True)
    try:
        demos = _load_demos_from_blob(blobs.get(PUBLIC_DEMOS_PATH))
    except ClassificationError as exc:
        return [str(exc)]
    return check_paths_and_blobs(paths, blobs, demos=demos)


def check_treeish(repo: Path, treeish: str) -> list[str]:
    paths = list_tree_paths(repo, treeish)
    blobs = _blobs_for_paths(repo, paths, treeish=treeish, index=False)
    try:
        demos = _load_demos_from_blob(blobs.get(PUBLIC_DEMOS_PATH))
    except ClassificationError as exc:
        return [str(exc)]
    return check_paths_and_blobs(paths, blobs, demos=demos)


def check_staged(repo: Path | None = None) -> list[str]:
    """Inspect the staged index, not the working tree."""
    root = repo_root_from(repo)
    return check_index(root)


def _changed_paths_for_commit(repo: Path, commit: str) -> list[tuple[str, str, str | None]]:
    parent = _git(repo, ["rev-parse", "--verify", "--quiet", f"{commit}^"], check=False)
    if parent.returncode == 0:
        payload = _git(
            repo,
            ["diff-tree", "-r", "-M", "-z", "--no-commit-id", "--name-status", commit],
        ).stdout
    else:
        payload = _git(
            repo,
            [
                "diff-tree",
                "-r",
                "-M",
                "-z",
                "--no-commit-id",
                "--name-status",
                "--root",
                commit,
            ],
        ).stdout
    return parse_name_status_z(payload)


def check_commit(repo: Path, commit: str) -> list[str]:
    """Inspect one commit tree and every blob introduced or changed by it."""
    errors = check_treeish(repo, commit)
    try:
        demos = _load_demos_from_blob(read_tree_blob(repo, commit, PUBLIC_DEMOS_PATH))
    except ClassificationError as exc:
        if str(exc) not in errors:
            errors.append(str(exc))
        return errors
    changed_paths: list[str] = []
    blobs: dict[str, bytes | None] = {}
    for status, path, _old in _changed_paths_for_commit(repo, commit):
        if status.startswith("D"):
            continue
        changed_paths.append(path)
        blobs[path] = read_tree_blob(repo, commit, path)
        reason = path_block_reason(path)
        if reason:
            message = f"Refusing '{path}': {reason}."
            if message not in errors:
                errors.append(message)
    if changed_paths:
        extra = check_paths_and_blobs(
            list_tree_paths(repo, commit),
            _blobs_for_paths(repo, list_tree_paths(repo, commit), treeish=commit, index=False),
            demos=demos,
        )
        for item in extra:
            if item not in errors:
                errors.append(item)
    return errors


def commits_for_push(repo: Path, local_sha: str, remote_sha: str) -> list[str]:
    if _is_zero_sha(local_sha):
        return []
    if _is_zero_sha(remote_sha):
        output = _git_text(repo, ["rev-list", local_sha, "--not", "--remotes"])
    else:
        output = _git_text(repo, ["rev-list", f"{remote_sha}..{local_sha}"])
    return [line.strip() for line in output.splitlines() if line.strip()]


def check_push_refs(repo: Path, lines: Iterable[str]) -> list[str]:
    errors: list[str] = []
    seen_commits: set[str] = set()
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 4:
            errors.append("Could not parse a pre-push ref line.")
            continue
        _local_ref, local_sha, _remote_ref, remote_sha = parts
        for commit in commits_for_push(repo, local_sha, remote_sha):
            if commit in seen_commits:
                continue
            seen_commits.add(commit)
            for item in check_commit(repo, commit):
                labeled = f"{commit[:12]}: {item}"
                if labeled not in errors:
                    errors.append(labeled)
    return errors


def check_range(repo: Path, base: str | None, head: str) -> list[str]:
    errors: list[str] = []
    if base and not _is_zero_sha(base):
        commits = [
            line.strip()
            for line in _git_text(repo, ["rev-list", f"{base}..{head}"]).splitlines()
            if line.strip()
        ]
    else:
        commits = [
            line.strip()
            for line in _git_text(repo, ["rev-list", head, "--not", "--remotes"]).splitlines()
            if line.strip()
        ]
        if not commits:
            commits = [head]
    seen: set[str] = set()
    for commit in commits:
        if commit in seen:
            continue
        seen.add(commit)
        for item in check_commit(repo, commit):
            labeled = f"{commit[:12]}: {item}"
            if labeled not in errors:
                errors.append(labeled)
    for item in check_treeish(repo, head):
        if item not in errors:
            errors.append(item)
    return errors


def check_ci(repo: Path, *, base: str | None = None, head: str | None = None) -> list[str]:
    resolved_head = head or os.environ.get("VCFD_GUARD_HEAD") or "HEAD"
    resolved_base = base or os.environ.get("VCFD_GUARD_BASE") or None
    if resolved_base and _is_zero_sha(resolved_base):
        resolved_base = None
    head_sha = _git_text(repo, ["rev-parse", resolved_head]).strip()
    base_sha = None
    if resolved_base:
        proc = _git(repo, ["rev-parse", "--verify", "--quiet", resolved_base], check=False)
        if proc.returncode == 0:
            base_sha = proc.stdout.decode("utf-8", "replace").strip()
    return check_range(repo, base_sha, head_sha)


def guard_archive_repo(repo: Path, *, stage: str, base_ref: str | None = None) -> None:
    """Run the shared checker inside archive_case_results. Fail before push."""
    if stage == "staged":
        errors = check_staged(repo)
    elif stage == "push":
        head = _git_text(repo, ["rev-parse", "HEAD"]).strip()
        remote = None
        if base_ref:
            proc = _git(repo, ["rev-parse", "--verify", "--quiet", base_ref], check=False)
            if proc.returncode == 0:
                remote = proc.stdout.decode("utf-8", "replace").strip()
        errors = check_range(repo, remote, head)
    else:
        raise RepoGuardError(f"Unknown archive guard stage '{stage}'.")
    if errors:
        raise RuntimeError(
            "Refusing to publish archive results because the client-data check failed. "
            + " ".join(errors)
        )


def _print_errors(errors: Sequence[str]) -> int:
    if not errors:
        return 0
    print("Client-data check failed. Confidential file contents are not shown.", file=sys.stderr)
    for item in errors:
        print(item, file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="vcfd-repo-guard",
        description="Refuse client data, private cases, and unapproved publication paths.",
    )
    parser.add_argument("--repo", type=Path, default=None)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check-staged", help="Inspect staged index content")
    sub.add_parser("check-push", help="Inspect every commit named on pre-push stdin")
    tree = sub.add_parser("check-tree", help="Inspect a commit or the current HEAD tree")
    tree.add_argument("--tree", default="HEAD")
    rng = sub.add_parser("check-range", help="Inspect every commit in base..head")
    rng.add_argument("--base", default=None)
    rng.add_argument("--head", default="HEAD")
    ci = sub.add_parser("check-ci", help="CI backstop for pull requests and master pushes")
    ci.add_argument("--base", default=None)
    ci.add_argument("--head", default=None)
    args = parser.parse_args(argv)
    try:
        repo = repo_root_from(args.repo)
        if args.command == "check-staged":
            return _print_errors(check_staged(repo))
        if args.command == "check-push":
            lines = sys.stdin.read().splitlines()
            return _print_errors(check_push_refs(repo, lines))
        if args.command == "check-tree":
            return _print_errors(check_treeish(repo, args.tree))
        if args.command == "check-range":
            return _print_errors(check_range(repo, args.base, args.head))
        return _print_errors(check_ci(repo, base=args.base, head=args.head))
    except (RepoGuardError, ClassificationError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
