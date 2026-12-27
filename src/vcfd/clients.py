"""Per-client configuration stored outside the repository.

Unknown clients or missing mappings fail closed. Client runs never fall
back to the shared openfoam-gpu host, local CPU, or the vcfd-projects bucket.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vcfd.classification import ClassificationError, validate_client_id

SHARED_BUCKETS = frozenset({"vcfd-projects"})
SHARED_GPU_HOST_MARKERS = frozenset({"openfoam-gpu"})
_BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
_HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,252}$")
_USER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9._-]{0,31}$")


class ClientConfigError(ValueError):
    """Raised when client configuration is missing or incomplete."""


@dataclass(frozen=True)
class ClientMapping:
    client_id: str
    s3_bucket: str
    gpu_host: str
    gpu_user: str
    ssh_key: Path
    cases_root: Path


def load_clients_config(path: Path) -> dict[str, Any]:
    resolved = path.expanduser()
    if not resolved.is_file():
        raise ClientConfigError(
            f"Client configuration '{resolved}' was not found. "
            "Copy config/clients.example.json to a path outside the repository "
            "and set VCFD_CLIENTS_CONFIG. Unknown clients fail closed."
        )
    try:
        data = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ClientConfigError(f"Could not read client configuration {resolved}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("clients"), dict):
        raise ClientConfigError("Client configuration must be a JSON object with a 'clients' map.")
    return data


def require_client_mapping(
    client_id: str,
    *,
    config_path: Path,
    default_cases_root: Path,
    repo_root: Path,
    shared_bucket: str | None = None,
    shared_gpu_host: str | None = None,
) -> ClientMapping:
    name = validate_client_id(client_id)
    data = load_clients_config(config_path)
    clients = data["clients"]
    raw = clients.get(name)
    if not isinstance(raw, dict):
        raise ClientConfigError(
            f"Unknown client '{name}'. Add a complete mapping in the local clients "
            "config before any transfer or run. Shared resources are not a fallback."
        )
    bucket = _require_str(raw, "s3_bucket", name)
    host = _require_str(raw, "gpu_host", name)
    key_text = _require_str(raw, "ssh_key", name)
    user = str(raw.get("gpu_user") or "ubuntu").strip() or "ubuntu"
    if not _BUCKET_RE.match(bucket):
        raise ClientConfigError(f"Client '{name}' has an invalid s3_bucket.")
    if bucket in SHARED_BUCKETS or (shared_bucket and bucket == shared_bucket.strip()):
        raise ClientConfigError(
            f"Client '{name}' cannot use the shared bucket '{bucket}'. "
            "Map the client to its own S3 bucket."
        )
    _assert_unique_client_bucket(clients, name, bucket)
    if not _HOST_RE.match(host):
        raise ClientConfigError(f"Client '{name}' has an invalid gpu_host.")
    if host in SHARED_GPU_HOST_MARKERS or (shared_gpu_host and host == shared_gpu_host.strip()):
        raise ClientConfigError(
            f"Client '{name}' cannot use the shared GPU host '{host}'. "
            "Map the client to its own GPU host."
        )
    if not _USER_RE.match(user):
        raise ClientConfigError(f"Client '{name}' has an invalid gpu_user.")
    ssh_key = Path(key_text).expanduser()
    if not ssh_key.is_absolute():
        ssh_key = ssh_key.resolve()
    cases_root = _client_cases_root(raw.get("cases_root"), default_cases_root, name)
    assert_outside_repo(cases_root, repo_root, what=f"client '{name}' cases_root")
    assert_outside_repo(ssh_key, repo_root, what=f"client '{name}' ssh_key")
    return ClientMapping(
        client_id=name,
        s3_bucket=bucket,
        gpu_host=host,
        gpu_user=user,
        ssh_key=ssh_key,
        cases_root=cases_root,
    )


def client_roots_from_config(
    *,
    config_path: Path,
    default_cases_root: Path,
    repo_root: Path,
) -> list[Path]:
    roots = [default_cases_root]
    if config_path.expanduser().is_file():
        try:
            data = load_clients_config(config_path)
        except ClientConfigError:
            data = {"clients": {}}
        for client_id, raw in data["clients"].items():
            if not isinstance(raw, dict):
                continue
            try:
                name = validate_client_id(str(client_id))
            except ClassificationError:
                continue
            roots.append(_client_cases_root(raw.get("cases_root"), default_cases_root, name))
    unique: list[Path] = []
    seen: set[Path] = set()
    for root in roots:
        resolved = root.expanduser()
        try:
            resolved = resolved.resolve()
        except OSError:
            pass
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(resolved)
    _ = repo_root
    return unique


def assert_outside_repo(path: Path, repo_root: Path, *, what: str) -> Path:
    try:
        resolved = path.expanduser().resolve()
        repo = repo_root.resolve()
    except OSError as exc:
        raise ClientConfigError(f"Could not resolve {what}: {exc}") from exc
    if resolved == repo or resolved.is_relative_to(repo):
        raise ClientConfigError(
            f"{what} must stay outside the repository. Client files cannot be placed in git."
        )
    return resolved


def assert_client_root_safe(client_root: Path, repo_root: Path) -> Path:
    expanded = client_root.expanduser()
    if expanded.exists() and expanded.is_symlink():
        target = expanded.resolve()
        repo = repo_root.resolve()
        if target == repo or target.is_relative_to(repo):
            raise ClientConfigError(
                "Client cases root is a symlink into the repository. Refusing to use it."
            )
    return assert_outside_repo(expanded, repo_root, what="VCFD_CLIENT_CASES_ROOT")


def _client_cases_root(value: object, default_root: Path, client_id: str) -> Path:
    if isinstance(value, str) and value.strip():
        root = Path(value.strip()).expanduser()
    else:
        root = default_root.expanduser() / client_id
    if not root.is_absolute():
        root = root.resolve()
    return root


def mapped_client_buckets(config_path: Path) -> dict[str, str]:
    """Return client_id → bucket for complete mappings. Missing config is empty."""
    resolved = config_path.expanduser()
    if not resolved.is_file():
        return {}
    data = load_clients_config(resolved)
    buckets: dict[str, str] = {}
    for client_id, raw in data["clients"].items():
        if not isinstance(raw, dict):
            continue
        try:
            name = validate_client_id(str(client_id))
        except ClassificationError:
            continue
        bucket = raw.get("s3_bucket")
        if isinstance(bucket, str) and bucket.strip():
            buckets[name] = bucket.strip()
    return buckets


def client_id_for_bucket(config_path: Path, bucket: str) -> str | None:
    wanted = bucket.strip()
    for client_id, mapped in mapped_client_buckets(config_path).items():
        if mapped == wanted:
            return client_id
    return None


def _assert_unique_client_bucket(clients: dict[str, Any], client_id: str, bucket: str) -> None:
    for other_id, raw in clients.items():
        if str(other_id) == client_id or not isinstance(raw, dict):
            continue
        other_bucket = raw.get("s3_bucket")
        if isinstance(other_bucket, str) and other_bucket.strip() == bucket:
            raise ClientConfigError(
                f"Client '{client_id}' cannot share S3 bucket '{bucket}' with "
                f"client '{other_id}'. Each client needs a private bucket."
            )


def _require_str(raw: dict[str, Any], field: str, client_id: str) -> str:
    value = raw.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ClientConfigError(
            f"Client '{client_id}' is missing {field}. "
            "Incomplete mappings fail before any transfer or run."
        )
    return value.strip()
