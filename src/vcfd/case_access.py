"""Resolve working cases across the public workspace and client roots."""

from __future__ import annotations

import shutil
from pathlib import Path

from vcfd.classification import (
    ClassificationError,
    PublicDemos,
    classify_case,
    load_public_demos,
    resolve_public_demos_file,
)
from vcfd.clients import (
    ClientConfigError,
    ClientMapping,
    assert_client_root_safe,
    client_roots_from_config,
    require_client_mapping,
)
from vcfd.config import Settings
from vcfd.mcp_server.paths import resolve_case_dir, validate_case_name


def repo_root_for(settings: Settings) -> Path:
    for start in (
        settings.projects_root.resolve(),
        settings.cases_root.resolve(),
        Path.cwd().resolve(),
    ):
        for candidate in (start, *start.parents):
            if (candidate / ".git").exists():
                return candidate
            if (candidate / ".gitignore").is_file() and (candidate / "cases").is_dir():
                return candidate
    projects = settings.projects_root.resolve()
    if projects.name == "projects" and projects.parent.name == "cases":
        return projects.parent.parent
    return Path.cwd().resolve()


def public_demos_for(settings: Settings) -> PublicDemos:
    path = resolve_public_demos_file(
        public_demos_file=settings.public_demos_file,
        projects_root=settings.projects_root,
        cases_root=settings.cases_root,
    )
    return load_public_demos(path)


def client_cases_root_for(settings: Settings) -> Path:
    return assert_client_root_safe(settings.client_cases_root, repo_root_for(settings))


def client_roots_for(settings: Settings) -> list[Path]:
    default_root = client_cases_root_for(settings)
    return client_roots_from_config(
        config_path=settings.clients_config,
        default_cases_root=default_root,
        repo_root=repo_root_for(settings),
    )


def mapping_for_client(settings: Settings, client_id: str) -> ClientMapping:
    return require_client_mapping(
        client_id,
        config_path=settings.clients_config,
        default_cases_root=client_cases_root_for(settings),
        repo_root=repo_root_for(settings),
        shared_bucket=settings.s3_bucket,
        shared_gpu_host=settings.gpu_host,
    )


def resolve_working_case(settings: Settings, name: str, *, must_exist: bool = True) -> Path:
    """Find a case in the public workspace or a client working root."""
    validate_case_name(name)
    public = resolve_case_dir(settings.cases_root, name, must_exist=False)
    _assert_not_escaping_symlink(public, settings.cases_root)
    matches: list[Path] = []
    if public.is_dir():
        matches.append(public)
    for root in client_roots_for(settings):
        if not root.exists():
            continue
        candidate = resolve_case_dir(root, name, must_exist=False)
        _assert_client_case_path(candidate, root, repo_root_for(settings))
        if candidate.is_dir() and _looks_like_case(candidate):
            matches.append(candidate)
        nested = _nested_client_case(root, name, repo_root_for(settings))
        if nested is not None:
            matches.append(nested)
    unique: list[Path] = []
    seen: set[Path] = set()
    for item in matches:
        resolved = item.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(resolved)
    if len(unique) > 1:
        raise ValueError(
            f"Case '{name}' exists in more than one working root. "
            "Rename one copy so public and client cases stay separate."
        )
    if unique:
        return unique[0]
    if must_exist:
        raise FileNotFoundError(f"Case '{name}' not found.")
    return public


def destination_for_new_case(
    settings: Settings,
    name: str,
    *,
    classification: str,
    client_id: str | None,
) -> Path:
    validate_case_name(name)
    existing = None
    try:
        existing = resolve_working_case(settings, name, must_exist=True)
    except FileNotFoundError:
        existing = None
    if existing is not None:
        raise FileExistsError(f"Case '{name}' already exists.")
    if classification == "private_client":
        if not client_id:
            raise ClassificationError("Private client cases require client_id.")
        mapping = mapping_for_client(settings, client_id)
        mapping.cases_root.mkdir(parents=True, exist_ok=True)
        dest = resolve_case_dir(mapping.cases_root, name, must_exist=False)
        _assert_client_case_path(dest, mapping.cases_root, repo_root_for(settings))
        return dest
    dest = resolve_case_dir(settings.cases_root, name, must_exist=False)
    _assert_not_escaping_symlink(dest, settings.cases_root)
    return dest


def classify_working_case(settings: Settings, case_dir: Path):
    return classify_case(
        case_dir,
        demos=public_demos_for(settings),
        projects_root=settings.projects_root,
        client_roots=client_roots_for(settings),
    )


def mapping_for_case(settings: Settings, case_dir: Path) -> ClientMapping | None:
    classified = classify_working_case(settings, case_dir)
    if classified.is_public_demo:
        return None
    client_id = classified.client_id
    if not client_id:
        raise ClientConfigError(
            "Private case is missing client_id. Client runs fail closed and do not "
            "use shared GPU, CPU, or S3 resources."
        )
    return mapping_for_client(settings, client_id)


def settings_for_client_run(settings: Settings, mapping: ClientMapping) -> Settings:
    return settings.model_copy(
        update={
            "gpu_host": mapping.gpu_host,
            "gpu_user": mapping.gpu_user,
            "gpu_ssh_key": str(mapping.ssh_key),
            "s3_bucket": mapping.s3_bucket,
            "cases_root": mapping.cases_root,
        }
    )


def s3_bucket_for_case(settings: Settings, case_dir: Path) -> str | None:
    mapping = mapping_for_case(settings, case_dir)
    if mapping is None:
        return settings.s3_bucket
    if settings.s3_bucket and mapping.s3_bucket == settings.s3_bucket:
        raise ClientConfigError(
            "Client cases cannot upload to the shared S3 bucket. "
            "Map the client to its own bucket."
        )
    return mapping.s3_bucket


def safe_copytree(src: Path, dest: Path) -> None:
    _assert_tree_symlinks_safe(src)
    shutil.copytree(src, dest, symlinks=False)
    _assert_tree_symlinks_safe(dest)


def list_working_cases(settings: Settings) -> list[Path]:
    found: list[Path] = []
    roots = [settings.cases_root, *client_roots_for(settings)]
    seen: set[Path] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for path in sorted(root.iterdir()):
            if not path.is_dir() or path.name.startswith("."):
                continue
            if path.name in RESERVED_CLIENT_DIRS:
                continue
            if not _looks_like_case(path):
                for nested in sorted(path.iterdir()):
                    if nested.is_dir() and _looks_like_case(nested):
                        resolved = nested.resolve()
                        if resolved not in seen:
                            seen.add(resolved)
                            found.append(nested)
                continue
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            found.append(path)
    return found


RESERVED_CLIENT_DIRS = frozenset({".inputs", "inputs", ".archives"})


def _looks_like_case(path: Path) -> bool:
    return (path / "vcfd.json").is_file() or (path / "system").is_dir()


def _nested_client_case(root: Path, name: str, repo_root: Path) -> Path | None:
    if not root.is_dir():
        return None
    matches: list[Path] = []
    for child in root.iterdir():
        if not child.is_dir() or child.name.startswith("."):
            continue
        if child.name in RESERVED_CLIENT_DIRS:
            continue
        candidate = child / name
        if candidate.is_dir() and _looks_like_case(candidate):
            _assert_client_case_path(candidate, root, repo_root)
            matches.append(candidate)
    if len(matches) > 1:
        raise ValueError(f"Case '{name}' exists under more than one client directory.")
    return matches[0] if matches else None


def _assert_not_escaping_symlink(path: Path, root: Path) -> None:
    if path.exists() and path.is_symlink():
        resolved = path.resolve()
        if not resolved.is_relative_to(root.resolve()):
            raise ValueError("Case path is a symlink that escapes its working root.")


def _assert_client_case_path(path: Path, client_root: Path, repo_root: Path) -> None:
    _assert_not_escaping_symlink(path, client_root)
    if not path.exists():
        parent = path.parent.resolve()
        if parent == repo_root.resolve() or parent.is_relative_to(repo_root.resolve()):
            raise ValueError("Client case path would land inside the repository.")
        return
    resolved = path.resolve()
    if resolved == repo_root.resolve() or resolved.is_relative_to(repo_root.resolve()):
        raise ValueError("Client case path resolves inside the repository.")
    if not resolved.is_relative_to(client_root.resolve()) and not any(
        resolved.is_relative_to(child.resolve())
        for child in client_root.iterdir()
        if child.is_dir()
    ):
        # Nested client_id/case layouts are allowed under the default client root.
        if not resolved.is_relative_to(client_root.resolve()):
            raise ValueError("Client case path escapes the client working root.")


def _assert_tree_symlinks_safe(root: Path) -> None:
    if not root.exists():
        return
    base = root.resolve()
    for path in root.rglob("*"):
        if not path.is_symlink():
            continue
        try:
            target = path.resolve()
        except OSError as exc:
            raise ValueError(f"Could not resolve symlink {path}: {exc}") from exc
        if not target.is_relative_to(base):
            raise ValueError(f"Symlink '{path}' escapes the case directory.")
