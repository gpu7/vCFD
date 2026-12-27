"""S3-only path for private client inputs, results, and deliverables.

Client files stay in that client's mapped bucket and working directory.
This module never calls git or gh, never writes into the repository, and
never uses the shared vcfd-projects bucket or another client's bucket.
Uploads preview by default. Local working files are left in place.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from vcfd.archive import (
    ArchivePlan,
    collect_bundle_files,
    render_results_md,
    validate_run_date,
    validate_run_label,
)
from vcfd.case_access import (
    classify_working_case,
    mapping_for_client,
    repo_root_for,
    resolve_working_case,
)
from vcfd.classification import PRIVATE_CLIENT, ClassificationError, validate_client_id
from vcfd.clients import (
    SHARED_BUCKETS,
    ClientConfigError,
    ClientMapping,
    assert_outside_repo,
    client_id_for_bucket,
)
from vcfd.config import Settings, get_settings
from vcfd.deliverables import write_client_deliverables
from vcfd.mcp_server.paths import validate_case_name
from vcfd.mcp_server.responses import fail, ok
from vcfd.packager import PackagerError, is_forbidden_name, package_client_case, sha256_file

INPUTS_PREFIX = "inputs"
RESULTS_PREFIX = "results"
LOCAL_INPUTS_DIR = ".inputs"
CASE_INPUTS_DIR = "client_inputs"
VERIFIED_MANIFEST = ".vcfd-verified.json"
SECRET_NAMES = frozenset(
    {
        ".env",
        "credentials",
        "credentials.json",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "authorized_keys",
    }
)
SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".crt")
SECRET_PREFIXES = (".env.", "credentials")


class ClientS3Error(ValueError):
    """Raised when a client S3 transfer cannot proceed safely."""


class ObjectStore(Protocol):
    def upload_file(
        self,
        path: Path,
        bucket: str,
        key: str,
        *,
        metadata: dict[str, str] | None = None,
    ) -> None: ...

    def download_file(self, bucket: str, key: str, dest: Path) -> None: ...

    def get_bytes(self, bucket: str, key: str) -> bytes: ...

    def get_metadata(self, bucket: str, key: str) -> dict[str, str]: ...

    def list_keys(self, bucket: str, prefix: str) -> list[str]: ...


@dataclass
class MemoryObjectStore:
    """In-memory S3 stand-in for tests. Dummy data only."""

    objects: dict[tuple[str, str], bytes] = field(default_factory=dict)
    metadata: dict[tuple[str, str], dict[str, str]] = field(default_factory=dict)
    fail_keys: set[str] = field(default_factory=set)
    buckets_touched: set[str] = field(default_factory=set)

    def upload_file(
        self,
        path: Path,
        bucket: str,
        key: str,
        *,
        metadata: dict[str, str] | None = None,
    ) -> None:
        self.buckets_touched.add(bucket)
        if key in self.fail_keys or Path(key).name in self.fail_keys:
            raise ClientS3Error(f"Simulated upload failure for {key}")
        self.objects[(bucket, key)] = path.read_bytes()
        self.metadata[(bucket, key)] = dict(metadata or {})

    def download_file(self, bucket: str, key: str, dest: Path) -> None:
        self.buckets_touched.add(bucket)
        payload = self.objects.get((bucket, key))
        if payload is None:
            raise ClientS3Error(f"s3://{bucket}/{key} was not found.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(payload)

    def get_bytes(self, bucket: str, key: str) -> bytes:
        self.buckets_touched.add(bucket)
        payload = self.objects.get((bucket, key))
        if payload is None:
            raise ClientS3Error(f"s3://{bucket}/{key} was not found.")
        return payload

    def get_metadata(self, bucket: str, key: str) -> dict[str, str]:
        self.buckets_touched.add(bucket)
        if (bucket, key) not in self.objects:
            raise ClientS3Error(f"s3://{bucket}/{key} was not found.")
        return dict(self.metadata.get((bucket, key), {}))

    def list_keys(self, bucket: str, prefix: str) -> list[str]:
        self.buckets_touched.add(bucket)
        cleaned = prefix.lstrip("/")
        matched = [
            key
            for (stored_bucket, key) in self.objects
            if stored_bucket == bucket and key.startswith(cleaned)
        ]
        return sorted(matched)


class BotoObjectStore:
    """Upload and download through the default boto3 credential chain."""

    def __init__(self, region: str | None = None) -> None:
        import boto3

        session_kwargs: dict[str, Any] = {}
        if region:
            session_kwargs["region_name"] = region
        self._client = boto3.session.Session(**session_kwargs).client("s3")

    def upload_file(
        self,
        path: Path,
        bucket: str,
        key: str,
        *,
        metadata: dict[str, str] | None = None,
    ) -> None:
        from botocore.exceptions import BotoCoreError, ClientError

        extra: dict[str, Any] = {}
        if metadata:
            extra["Metadata"] = metadata
        try:
            self._client.upload_file(str(path), bucket, key, ExtraArgs=extra or None)
        except (BotoCoreError, ClientError) as exc:
            raise ClientS3Error(f"S3 upload failed for {key}: {exc}") from exc

    def download_file(self, bucket: str, key: str, dest: Path) -> None:
        from botocore.exceptions import BotoCoreError, ClientError

        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._client.download_file(bucket, key, str(dest))
        except (BotoCoreError, ClientError) as exc:
            raise ClientS3Error(f"S3 download failed for {key}: {exc}") from exc

    def get_bytes(self, bucket: str, key: str) -> bytes:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            return self._client.get_object(Bucket=bucket, Key=key)["Body"].read()
        except (BotoCoreError, ClientError) as exc:
            raise ClientS3Error(f"S3 read failed for {key}: {exc}") from exc

    def get_metadata(self, bucket: str, key: str) -> dict[str, str]:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            head = self._client.head_object(Bucket=bucket, Key=key)
        except (BotoCoreError, ClientError) as exc:
            raise ClientS3Error(f"S3 metadata read failed for {key}: {exc}") from exc
        raw = head.get("Metadata") or {}
        return {str(name).lower(): str(value) for name, value in raw.items()}

    def list_keys(self, bucket: str, prefix: str) -> list[str]:
        from botocore.exceptions import BotoCoreError, ClientError

        keys: list[str] = []
        token: str | None = None
        try:
            while True:
                kwargs: dict[str, Any] = {"Bucket": bucket, "Prefix": prefix}
                if token:
                    kwargs["ContinuationToken"] = token
                page = self._client.list_objects_v2(**kwargs)
                for item in page.get("Contents") or []:
                    key = item.get("Key")
                    if isinstance(key, str):
                        keys.append(key)
                if not page.get("IsTruncated"):
                    break
                token = page.get("NextContinuationToken")
        except (BotoCoreError, ClientError) as exc:
            raise ClientS3Error(f"S3 list failed for s3://{bucket}/{prefix}: {exc}") from exc
        return keys


_STORE: ObjectStore | None = None


def set_object_store(store: ObjectStore | None) -> None:
    """Test hook. Production uses boto3."""
    global _STORE
    _STORE = store


def object_store_for(settings: Settings) -> ObjectStore:
    if _STORE is not None:
        return _STORE
    return BotoObjectStore(region=settings.s3_region)


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def is_secret_name(name: str) -> bool:
    lowered = name.lower()
    if lowered in SECRET_NAMES or is_forbidden_name(name):
        return True
    if any(lowered.endswith(suffix) for suffix in SECRET_SUFFIXES):
        return True
    if any(lowered.startswith(prefix) for prefix in SECRET_PREFIXES):
        return True
    return False


def is_secret_path(relative: Path) -> bool:
    return any(is_secret_name(part) for part in relative.parts)


def safe_relative_key(value: str) -> str:
    raw = value.strip().replace("\\", "/")
    if not raw or raw.startswith("/") or "\x00" in raw:
        raise ClientS3Error("S3 key is empty or absolute.")
    parts = [part for part in raw.split("/") if part not in {"", "."}]
    if any(part == ".." for part in parts):
        raise ClientS3Error("Path traversal is not allowed in client S3 keys.")
    if not parts:
        raise ClientS3Error("S3 key is empty.")
    return "/".join(parts)


def assert_client_bucket(mapping: ClientMapping, bucket: str, settings: Settings) -> str:
    name = bucket.strip()
    if not name:
        raise ClientS3Error("Client S3 bucket is empty.")
    if name in SHARED_BUCKETS or (settings.s3_bucket and name == settings.s3_bucket.strip()):
        raise ClientS3Error(
            f"Client transfers cannot use the shared bucket '{name}'. "
            "Use the client's mapped private bucket."
        )
    if name != mapping.s3_bucket:
        raise ClientS3Error(
            f"Refusing bucket '{name}'. Client '{mapping.client_id}' is mapped to "
            f"'{mapping.s3_bucket}'."
        )
    other = client_id_for_bucket(settings.clients_config, name)
    if other and other != mapping.client_id:
        raise ClientS3Error(
            f"Bucket '{name}' belongs to client '{other}', not '{mapping.client_id}'."
        )
    return name


def require_private_client_case(
    settings: Settings,
    *,
    case_name: str,
    client_id: str,
) -> tuple[Path, ClientMapping]:
    """Resolve a marked private case that matches the mapped client. Fail closed."""
    wanted = validate_client_id(client_id)
    name = validate_case_name(case_name)
    mapping = mapping_for_client(settings, wanted)
    assert_client_bucket(mapping, mapping.s3_bucket, settings)
    try:
        case_dir = resolve_working_case(settings, name, must_exist=True)
    except FileNotFoundError as exc:
        raise ClientS3Error(str(exc)) from exc
    repo = repo_root_for(settings)
    resolved = case_dir.resolve()
    if resolved == repo or resolved.is_relative_to(repo):
        raise ClientS3Error(
            "Client cases must stay outside the repository. "
            "Refusing to transfer a case stored in git working files."
        )
    if not resolved.is_relative_to(mapping.cases_root.resolve()):
        raise ClientS3Error(
            f"Case '{name}' is not in client '{wanted}' working directory."
        )
    classified = classify_working_case(settings, resolved)
    if classified.source == "unmarked" or not classified.client_id:
        raise ClientS3Error(
            "Unmarked cases cannot use the client S3 path. "
            "Create the case with classification='private_client' and client_id."
        )
    if classified.classification != PRIVATE_CLIENT:
        raise ClientS3Error("Public demo cases cannot use the client S3 path.")
    if classified.client_id != wanted:
        raise ClientS3Error(
            f"Case '{name}' belongs to client '{classified.client_id}', not '{wanted}'."
        )
    _assert_tree_safe(resolved, mapping.cases_root, repo)
    return resolved, mapping


def _assert_existing_case_matches_client(
    settings: Settings, case_name: str, mapping: ClientMapping
) -> None:
    try:
        case_dir = resolve_working_case(settings, case_name, must_exist=True)
    except FileNotFoundError:
        return
    classified = classify_working_case(settings, case_dir)
    if classified.classification != PRIVATE_CLIENT or classified.client_id != mapping.client_id:
        raise ClientS3Error(
            f"Case '{case_name}' does not match client '{mapping.client_id}'. "
            "Refusing the transfer."
        )
    repo = repo_root_for(settings)
    resolved = case_dir.resolve()
    if resolved == repo or resolved.is_relative_to(repo):
        raise ClientS3Error("Client cases must stay outside the repository.")


def require_mapped_client(settings: Settings, client_id: str) -> ClientMapping:
    mapping = mapping_for_client(settings, client_id)
    assert_client_bucket(mapping, mapping.s3_bucket, settings)
    assert_outside_repo(mapping.cases_root, repo_root_for(settings), what="client cases_root")
    return mapping


def upload_client_inputs(
    settings: Settings,
    *,
    client_id: str,
    case_name: str,
    source_dir: str,
    confirm: bool = False,
    store: ObjectStore | None = None,
) -> dict[str, Any]:
    if not isinstance(confirm, bool):
        return fail("confirm must be true or false.")
    try:
        mapping = require_mapped_client(settings, client_id)
        name = validate_case_name(case_name)
        source = _resolve_input_source(settings, source_dir)
        files, skipped = _collect_transfer_files(
            source, mapping.cases_root, repo_root_for(settings)
        )
        prefix = f"{INPUTS_PREFIX}/{name}"
        _assert_existing_case_matches_client(settings, name, mapping)
        planned = [
            {
                "path": item["relative"],
                "key": f"{prefix}/{item['relative']}",
                "bytes": item["size"],
                "sha256": item["sha256"],
                "source": item["source"],
                "local_path": item["local_path"],
            }
            for item in files
        ]
    except (ClientS3Error, ClientConfigError, ClassificationError, ValueError) as exc:
        return fail(str(exc))
    preview = {
        "dry_run": not confirm,
        "client_id": mapping.client_id,
        "bucket": mapping.s3_bucket,
        "prefix": prefix,
        "files": planned,
        "skipped": skipped,
        "destination": f"s3://{mapping.s3_bucket}/{prefix}/",
    }
    if not confirm:
        return ok(
            (
                f"Preview for uploading {len(planned)} input file(s) for client "
                f"'{mapping.client_id}' case '{name}' to {preview['destination']}. "
                "Call again with confirm=true to upload. Dry-run writes nothing."
            ),
            data=preview,
        )
    return _upload_planned(
        settings,
        mapping=mapping,
        planned=planned,
        skipped=skipped,
        store=store,
        summary_ok=(
            f"Uploaded {len(planned)} input file(s) for client '{mapping.client_id}' "
            f"case '{name}' to {preview['destination']}."
        ),
        extra=preview,
    )


def fetch_client_inputs(
    settings: Settings,
    *,
    client_id: str,
    case_name: str,
    confirm: bool = False,
    store: ObjectStore | None = None,
) -> dict[str, Any]:
    if not isinstance(confirm, bool):
        return fail("confirm must be true or false.")
    try:
        mapping = require_mapped_client(settings, client_id)
        name = validate_case_name(case_name)
        prefix = f"{INPUTS_PREFIX}/{name}/"
        dest_root = mapping.cases_root / LOCAL_INPUTS_DIR / name
        _assert_local_dest(dest_root, mapping, settings)
        _assert_existing_case_matches_client(settings, name, mapping)
        backend = store or object_store_for(settings)
        keys = [safe_relative_key(key) for key in backend.list_keys(mapping.s3_bucket, prefix)]
        keys = [key for key in keys if key.startswith(prefix) and not key.endswith("/")]
        planned = []
        for key in keys:
            relative = safe_relative_key(key[len(prefix) :])
            if is_secret_path(Path(relative)):
                continue
            planned.append({"key": key, "path": relative})
    except (ClientS3Error, ClientConfigError, ClassificationError, ValueError) as exc:
        return fail(str(exc))
    preview = {
        "dry_run": not confirm,
        "client_id": mapping.client_id,
        "bucket": mapping.s3_bucket,
        "prefix": prefix,
        "destination": str(dest_root),
        "files": planned,
    }
    if not confirm:
        return ok(
            (
                f"Preview for fetching {len(planned)} input file(s) for client "
                f"'{mapping.client_id}' case '{name}' into {dest_root}. "
                "Call again with confirm=true to download. Dry-run writes nothing."
            ),
            data=preview,
        )
    downloaded: list[dict[str, str]] = []
    failed: list[dict[str, str]] = []
    dest_root.mkdir(parents=True, exist_ok=True)
    verified = _read_verified_manifest(dest_root)
    for item in planned:
        target = dest_root / item["path"]
        try:
            _assert_under(target, dest_root)
            backend.download_file(mapping.s3_bucket, item["key"], target)
            digest = _verify_downloaded_checksum(
                backend, mapping.s3_bucket, item["key"], target
            )
            downloaded.append({"path": item["path"], "sha256": digest})
            verified[item["path"]] = digest
        except (ClientS3Error, OSError, ValueError) as exc:
            _discard_unverified(target)
            verified.pop(item["path"], None)
            failed.append({"path": item["path"], "error": str(exc)})
    _write_verified_manifest(dest_root, verified)
    data = {
        **preview,
        "dry_run": False,
        "downloaded": downloaded,
        "failed": failed,
        "local_files_kept": True,
    }
    if failed:
        return fail(
            (
                f"Fetched {len(downloaded)} input file(s) for '{name}', "
                f"but {len(failed)} failed. Local working files were left in place."
            ),
            data=data,
        )
    applied = None
    try:
        case_dir = resolve_working_case(settings, name, must_exist=True)
    except FileNotFoundError:
        case_dir = None
    if case_dir is not None:
        applied = apply_client_inputs(
            settings,
            client_id=mapping.client_id,
            case_name=name,
            confirm=True,
        )
        data["applied"] = applied.get("data")
        if not applied.get("success"):
            return fail(
                (
                    f"Fetched {len(downloaded)} input file(s) for '{name}', "
                    f"but applying them to the case failed: {applied.get('summary')}"
                ),
                data=data,
            )
    summary = (
        f"Fetched {len(downloaded)} input file(s) for client '{mapping.client_id}' "
        f"case '{name}' into {dest_root}."
    )
    if applied:
        summary += f" Applied them into {case_dir / CASE_INPUTS_DIR}."
    else:
        summary += (
            " Create the private client case, then call apply_client_inputs "
            "to copy these files into the case."
        )
    return ok(summary, data=data)


def apply_client_inputs(
    settings: Settings,
    *,
    client_id: str,
    case_name: str,
    confirm: bool = False,
) -> dict[str, Any]:
    """Copy fetched inputs into <case>/client_inputs/. Preview by default."""
    if not isinstance(confirm, bool):
        return fail("confirm must be true or false.")
    try:
        case_dir, mapping = require_private_client_case(
            settings, case_name=case_name, client_id=client_id
        )
        source = mapping.cases_root / LOCAL_INPUTS_DIR / case_dir.name
        dest = case_dir / CASE_INPUTS_DIR
        _assert_local_dest(source, mapping, settings)
        if not source.is_dir():
            raise ClientS3Error(
                f"No fetched inputs for '{case_dir.name}'. "
                "Call fetch_client_inputs with confirm=true first."
            )
        files, skipped = _collect_transfer_files(
            source, mapping.cases_root, repo_root_for(settings)
        )
        files = [item for item in files if item["relative"] != VERIFIED_MANIFEST]
        _require_verified_inputs(source, files)
        planned = [
            {
                "path": item["relative"],
                "source": item["source"],
                "bytes": item["size"],
                "sha256": item["sha256"],
            }
            for item in files
        ]
    except (ClientS3Error, ClientConfigError, ClassificationError, ValueError) as exc:
        return fail(str(exc))
    preview = {
        "dry_run": not confirm,
        "client_id": mapping.client_id,
        "case_name": case_dir.name,
        "source": str(source),
        "destination": str(dest),
        "files": planned,
        "skipped": skipped,
    }
    if not confirm:
        return ok(
            (
                f"Preview for applying {len(planned)} input file(s) to client case "
                f"'{case_dir.name}' under {CASE_INPUTS_DIR}/. "
                "Call again with confirm=true to copy. Dry-run writes nothing."
            ),
            data=preview,
        )
    copied: list[dict[str, str]] = []
    failed: list[dict[str, str]] = []
    dest.mkdir(parents=True, exist_ok=True)
    for item in planned:
        target = dest / item["path"]
        try:
            _assert_under(target, dest)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item["source"], target)
            digest = sha256_file(target)
            if digest != item["sha256"]:
                raise ClientS3Error(
                    f"Checksum mismatch after copy for {item['path']}: "
                    f"source {item['sha256']}, copy {digest}."
                )
            copied.append({"path": item["path"], "sha256": digest})
        except (ClientS3Error, OSError, ValueError) as exc:
            failed.append({"path": item["path"], "error": str(exc)})
    classified = classify_working_case(settings, case_dir)
    data = {
        **preview,
        "dry_run": False,
        "copied": copied,
        "failed": failed,
        "classification": classified.classification,
        "client_id": classified.client_id,
        "local_files_kept": True,
    }
    if classified.classification != PRIVATE_CLIENT or classified.client_id != mapping.client_id:
        return fail(
            "Applying inputs changed case classification. Refusing to continue.",
            data=data,
        )
    if failed:
        return fail(
            (
                f"Copied {len(copied)} input file(s) into '{case_dir.name}', "
                f"but {len(failed)} failed. Local working files were left in place."
            ),
            data=data,
        )
    return ok(
        (
            f"Applied {len(copied)} input file(s) to client case '{case_dir.name}' "
            f"under {CASE_INPUTS_DIR}/. Classification remains private_client."
        ),
        data=data,
    )


def _discard_unverified(path: Path) -> None:
    try:
        if path.is_symlink() or path.is_file():
            path.unlink()
    except OSError:
        return


def _manifest_path(dest_root: Path) -> Path:
    return dest_root / VERIFIED_MANIFEST


def _read_verified_manifest(dest_root: Path) -> dict[str, str]:
    path = _manifest_path(dest_root)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, dict):
        return {}
    verified: dict[str, str] = {}
    for name, digest in files.items():
        if isinstance(name, str) and isinstance(digest, str) and name and digest:
            verified[name] = digest
    return verified


def _write_verified_manifest(dest_root: Path, verified: dict[str, str]) -> None:
    dest_root.mkdir(parents=True, exist_ok=True)
    payload = {"files": dict(sorted(verified.items()))}
    path = _manifest_path(dest_root)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _require_verified_inputs(source: Path, files: list[dict[str, Any]]) -> None:
    verified = _read_verified_manifest(source)
    if not verified:
        raise ClientS3Error(
            "Fetched inputs are not verified. Call fetch_client_inputs with "
            "confirm=true and retry after a successful checksum check."
        )
    for item in files:
        relative = item["relative"]
        expected = verified.get(relative)
        if not expected:
            raise ClientS3Error(
                f"Refusing to apply unverified input '{relative}'. "
                "Fetch the file again so its checksum can be verified."
            )
        if item["sha256"] != expected:
            raise ClientS3Error(
                f"Refusing to apply '{relative}' because the local file no longer "
                "matches the verified checksum."
            )


def _verify_downloaded_checksum(
    backend: ObjectStore, bucket: str, key: str, path: Path
) -> str:
    digest = sha256_file(path)
    metadata = backend.get_metadata(bucket, key)
    stored = (metadata.get("vcfd-sha256") or metadata.get("Vcfd-Sha256") or "").strip()
    if not stored:
        raise ClientS3Error(
            f"s3://{bucket}/{key} has no stored SHA-256 checksum. Refusing the download."
        )
    if digest != stored:
        raise ClientS3Error(
            f"Checksum mismatch for {key}: stored {stored}, downloaded {digest}."
        )
    return digest


def archive_client_results(
    settings: Settings,
    *,
    case_name: str,
    client_id: str,
    run_label: str = "client_run",
    run_date: str | None = None,
    summary_notes: str = "",
    deliverables: bool = True,
    include_latest_time: bool = False,
    confirm: bool = False,
    store: ObjectStore | None = None,
) -> dict[str, Any]:
    if not isinstance(confirm, bool):
        return fail("confirm must be true or false.")
    if not isinstance(deliverables, bool):
        return fail("deliverables must be true or false.")
    try:
        case_dir, mapping = require_private_client_case(
            settings, case_name=case_name, client_id=client_id
        )
        label = validate_run_label(run_label)
        day = validate_run_date(run_date)
        notes = summary_notes or ""
        files, skipped = collect_bundle_files(case_dir)
        secret_skipped = []
        kept = []
        for item in files:
            if is_secret_path(Path(item.relative)):
                secret_skipped.append(
                    {"path": item.relative, "reason": "secret or credential file"}
                )
            else:
                kept.append(item)
        folder = f"{day}_{label}"
        prefix = f"{RESULTS_PREFIX}/{case_dir.name}/{folder}"
        staging = mapping.cases_root / ".archives" / case_dir.name / folder
        _assert_local_dest(staging, mapping, settings)
        planned_names = [item.dest_relative for item in kept] + ["RESULTS.md"]
        if deliverables:
            planned_names.extend(["HANDOFF.md", "REPORT.pdf"])
        planned_names.append("client-case-archive")
    except (
        ClientS3Error,
        ClientConfigError,
        ClassificationError,
        FileNotFoundError,
        ValueError,
    ) as exc:
        return fail(str(exc))
    preview = {
        "dry_run": not confirm,
        "client_id": mapping.client_id,
        "bucket": mapping.s3_bucket,
        "prefix": prefix,
        "destination": f"s3://{mapping.s3_bucket}/{prefix}/",
        "staging_dir": str(staging),
        "files_to_copy": [item.dest_relative for item in kept],
        "generated_files": planned_names,
        "skipped": [
            {"path": item.path, "reason": item.reason, "bytes": item.size} for item in skipped
        ]
        + secret_skipped,
        "deliverables": deliverables,
        "git": False,
        "gh": False,
    }
    if not confirm:
        return ok(
            (
                f"Preview for archiving client case '{case_dir.name}' to "
                f"{preview['destination']}. {len(kept)} result file(s) would be copied. "
                "Call again with confirm=true to write the local bundle and upload. "
                "Dry-run writes nothing and does not call git or gh."
            ),
            data=preview,
        )
    try:
        written = _write_client_bundle(
            settings,
            case_dir=case_dir,
            mapping=mapping,
            staging=staging,
            files=kept,
            skipped=skipped,
            run_label=label,
            run_date=day,
            summary_notes=notes,
            deliverables=deliverables,
            include_latest_time=include_latest_time,
        )
        transfer_files, extra_skipped = _collect_transfer_files(
            staging, mapping.cases_root, repo_root_for(settings)
        )
    except (ClientS3Error, PackagerError, OSError, ValueError) as exc:
        return fail(str(exc), data={**preview, "dry_run": False, "local_files_kept": True})
    planned = [
        {
            "path": item["relative"],
            "key": f"{prefix}/{item['relative']}",
            "bytes": item["size"],
            "sha256": item["sha256"],
            "source": str(staging / item["relative"]),
        }
        for item in transfer_files
    ]
    uploaded = _upload_planned(
        settings,
        mapping=mapping,
        planned=planned,
        skipped=preview["skipped"] + extra_skipped,
        store=store,
        summary_ok=(
            f"Archived client case '{case_dir.name}' to {preview['destination']}. "
            "Local working files were left in place. No git branch or pull request was created."
        ),
        extra={
            **preview,
            "written": written,
            "staging_dir": str(staging),
        },
    )
    return uploaded


def refuse_client_bucket_into_repo(
    settings: Settings,
    *,
    bucket: str,
    dest: Path,
) -> None:
    """Public ParaView helpers must not pull a client bucket into the repository."""
    name = (bucket or "").strip()
    if not name:
        return
    mapped = client_id_for_bucket(settings.clients_config, name)
    repo = repo_root_for(settings)
    dest_resolved = dest.expanduser().resolve()
    inside_repo = dest_resolved == repo or dest_resolved.is_relative_to(repo)
    if mapped:
        raise ClientS3Error(
            f"Bucket '{name}' is mapped to client '{mapped}'. "
            "Client objects cannot be downloaded into the public repository. "
            "Use fetch_client_inputs or the client working directory."
        )
    if name in SHARED_BUCKETS:
        return
    if inside_repo and settings.s3_bucket and name != settings.s3_bucket.strip():
        # Custom public buckets remain allowed when they are not client-mapped.
        return


def _upload_planned(
    settings: Settings,
    *,
    mapping: ClientMapping,
    planned: list[dict[str, Any]],
    skipped: list[Any],
    store: ObjectStore | None,
    summary_ok: str,
    extra: dict[str, Any],
) -> dict[str, Any]:
    backend = store or object_store_for(settings)
    uploaded: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []
    bucket = assert_client_bucket(mapping, mapping.s3_bucket, settings)
    for item in planned:
        source = Path(item.get("source") or item.get("local_path") or "")
        if not source.is_file():
            failed.append({"path": item["path"], "error": "local file is missing"})
            continue
        key = safe_relative_key(item["key"])
        digest = item.get("sha256") or sha256_file(source)
        try:
            backend.upload_file(
                source,
                bucket,
                key,
                metadata={"vcfd-sha256": digest, "vcfd-client": mapping.client_id},
            )
            remote = backend.get_bytes(bucket, key)
            remote_digest = sha256_bytes(remote)
            if remote_digest != digest:
                raise ClientS3Error(
                    f"Checksum mismatch for {key}: local {digest}, remote {remote_digest}."
                )
            uploaded.append({"path": item["path"], "key": key, "sha256": digest})
        except (ClientS3Error, OSError) as exc:
            failed.append({"path": item["path"], "key": key, "error": str(exc)})
    data = {
        **extra,
        "dry_run": False,
        "uploaded": uploaded,
        "failed": failed,
        "skipped": skipped,
        "local_files_kept": True,
        "bucket": bucket,
    }
    if failed:
        return fail(
            (
                f"Uploaded {len(uploaded)} file(s) to s3://{bucket}/, "
                f"but {len(failed)} failed. Local working files were left in place."
            ),
            data=data,
        )
    return ok(summary_ok, data=data)


def _write_client_bundle(
    settings: Settings,
    *,
    case_dir: Path,
    mapping: ClientMapping,
    staging: Path,
    files: list[Any],
    skipped: list[Any],
    run_label: str,
    run_date: str,
    summary_notes: str,
    deliverables: bool,
    include_latest_time: bool,
) -> list[str]:
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for item in files:
        target = staging / item.dest_relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if item.action == "tail":
            from vcfd.archive import _write_tailed_log

            _write_tailed_log(item.source, target)
        else:
            shutil.copy2(item.source, target)
        written.append(item.dest_relative)
    plan = ArchivePlan(
        case_dir=case_dir,
        case_name=case_dir.name,
        project_name=mapping.client_id,
        run_label=run_label,
        run_date=run_date,
        folder_name=f"{run_date}_{run_label}",
        dest_dir=staging,
        dest_rel=str(staging),
        repo_root=repo_root_for(settings),
        files=files,
        skipped=skipped,
        summary_notes=summary_notes,
        open_pr=False,
        deliverables=deliverables,
        total_bytes=sum(item.size for item in files),
    )
    (staging / "RESULTS.md").write_text(render_results_md(plan), encoding="utf-8")
    written.append("RESULTS.md")
    archive_name = f"{case_dir.name}-client"
    if deliverables:
        write_client_deliverables(
            staging,
            case_dir=case_dir,
            project_name=mapping.client_id,
            case_name=case_dir.name,
            run_label=run_label,
            run_date=run_date,
            summary_notes=summary_notes,
            included_files=written,
            package_command=(
                f"uv run python -m vcfd.client_s3 archive --case-name {case_dir.name} "
                f"--client-id {mapping.client_id} --confirm"
            ),
        )
        written.extend(["HANDOFF.md", "REPORT.pdf"])
    inputs_dir = case_dir / CASE_INPUTS_DIR
    if inputs_dir.is_dir():
        dest_inputs = staging / CASE_INPUTS_DIR
        if dest_inputs.exists():
            shutil.rmtree(dest_inputs)
        shutil.copytree(inputs_dir, dest_inputs, symlinks=False)
        for path in sorted(dest_inputs.rglob("*")):
            if path.is_file():
                written.append(path.relative_to(staging).as_posix())
    packaged = package_client_case(
        case_dir,
        output_dir=staging,
        fmt="gz",
        include_latest_time=include_latest_time,
        archive_name=archive_name,
    )
    written.append(Path(packaged["archive_path"]).name)
    written.append(Path(packaged["sha256_path"]).name)
    manifest = {
        "client_id": mapping.client_id,
        "case_name": case_dir.name,
        "run_label": run_label,
        "run_date": run_date,
        "files": written,
        "package_sha256": packaged["sha256"],
    }
    (staging / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    written.append("manifest.json")
    sums = []
    for name in written:
        path = staging / name
        if path.is_file():
            sums.append(f"{sha256_file(path)}  {name}")
    (staging / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    written.append("SHA256SUMS")
    _ = settings
    return written


def _collect_transfer_files(
    root: Path, client_root: Path, repo: Path
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    files: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    if not root.is_dir():
        raise ClientS3Error(f"Directory '{root}' was not found.")
    allowed = client_root if root.resolve().is_relative_to(client_root.resolve()) else root
    _assert_tree_safe(root, allowed, repo)
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            continue
        rel = path.relative_to(root)
        if path.is_symlink():
            skipped.append({"path": rel.as_posix(), "reason": "symlink"})
            continue
        if is_secret_path(rel):
            skipped.append({"path": rel.as_posix(), "reason": "secret or credential file"})
            continue
        if not path.is_file():
            skipped.append({"path": rel.as_posix(), "reason": "not a regular file"})
            continue
        files.append(
            {
                "relative": rel.as_posix(),
                "size": path.stat().st_size,
                "sha256": sha256_file(path),
                "source": str(path),
                "local_path": str(path),
            }
        )
    return files, skipped


def _resolve_input_source(settings: Settings, source_dir: str) -> Path:
    if not isinstance(source_dir, str) or not source_dir.strip():
        raise ClientS3Error("source_dir is required.")
    raw = source_dir.strip()
    if "\x00" in raw or ".." in Path(raw).parts:
        raise ClientS3Error("source_dir contains path traversal.")
    source = Path(raw).expanduser()
    if not source.is_absolute():
        source = (Path.cwd() / source).resolve()
    else:
        source = source.resolve()
    if not source.is_dir():
        raise ClientS3Error(f"Input directory '{source_dir}' was not found.")
    repo = repo_root_for(settings)
    if source == repo or source.is_relative_to(repo):
        raise ClientS3Error(
            "Client input files cannot be read from the repository. "
            "Keep them in the client working directory or another path outside git."
        )
    if source.is_symlink():
        raise ClientS3Error("source_dir is a symlink.")
    return source


def _assert_local_dest(dest: Path, mapping: ClientMapping, settings: Settings) -> Path:
    repo = repo_root_for(settings)
    resolved_parent = dest if dest.exists() else dest.parent
    assert_outside_repo(mapping.cases_root, repo, what="client cases_root")
    try:
        dest.resolve().relative_to(mapping.cases_root.resolve())
    except ValueError as exc:
        raise ClientS3Error("Client destination escapes the client working directory.") from exc
    if dest.exists() and dest.is_symlink():
        target = dest.resolve()
        if target == repo or target.is_relative_to(repo):
            raise ClientS3Error("Client destination is a symlink into the repository.")
        if not target.is_relative_to(mapping.cases_root.resolve()):
            raise ClientS3Error("Client destination symlink escapes the client working directory.")
    _ = resolved_parent
    return dest


def _assert_tree_safe(root: Path, allowed_root: Path, repo: Path | None) -> None:
    base = allowed_root.resolve()
    for path in [root, *root.rglob("*")]:
        if not path.is_symlink():
            continue
        try:
            target = path.resolve()
        except OSError as exc:
            raise ClientS3Error(f"Could not resolve symlink {path}: {exc}") from exc
        if repo is not None and (target == repo or target.is_relative_to(repo)):
            raise ClientS3Error(f"Symlink '{path}' points into the repository.")
        if not target.is_relative_to(base) and not target.is_relative_to(root.resolve()):
            raise ClientS3Error(f"Symlink '{path}' escapes the allowed directory.")


def _assert_under(path: Path, root: Path) -> None:
    resolved = path.resolve() if path.exists() else (path.parent.resolve() / path.name)
    if not resolved.is_relative_to(root.resolve()) and path.parent.resolve() != root.resolve():
        if ".." in path.parts:
            raise ClientS3Error("Path traversal is not allowed.")
        try:
            path.parent.resolve().relative_to(root.resolve())
        except ValueError as exc:
            raise ClientS3Error("Path escapes the client working directory.") from exc


def _json_result(payload: dict[str, Any]) -> int:
    print(json.dumps(payload, indent=2))
    return 0 if payload.get("success") else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="vcfd-client-s3",
        description=(
            "Upload or fetch private client files through the mapped S3 bucket. "
            "Uploads preview unless --confirm is set. Never writes into the repository."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    upload = sub.add_parser("upload-inputs", help="Preview or upload client input files")
    upload.add_argument("--client-id", required=True)
    upload.add_argument("--case-name", required=True)
    upload.add_argument("--source-dir", required=True)
    upload.add_argument("--confirm", action="store_true")

    fetch = sub.add_parser("fetch-inputs", help="Preview or download client input files")
    fetch.add_argument("--client-id", required=True)
    fetch.add_argument("--case-name", required=True)
    fetch.add_argument("--confirm", action="store_true")

    apply = sub.add_parser(
        "apply-inputs",
        help="Preview or copy fetched inputs into the private client case",
    )
    apply.add_argument("--client-id", required=True)
    apply.add_argument("--case-name", required=True)
    apply.add_argument("--confirm", action="store_true")

    archive = sub.add_parser("archive", help="Preview or archive client results to S3")
    archive.add_argument("--case-name", required=True)
    archive.add_argument("--client-id", required=True)
    archive.add_argument("--run-label", default="client_run")
    archive.add_argument("--run-date", default=None)
    archive.add_argument("--summary-notes", default="")
    archive.add_argument("--no-deliverables", action="store_true")
    archive.add_argument("--include-latest-time", action="store_true")
    archive.add_argument("--confirm", action="store_true")

    guard = sub.add_parser(
        "refuse-public-download",
        help="Fail if a public ParaView helper would pull a client bucket into the repo",
    )
    guard.add_argument("--bucket", required=True)
    guard.add_argument("--dest", required=True)

    args = parser.parse_args(argv)
    settings = get_settings()
    try:
        if args.command == "upload-inputs":
            return _json_result(
                upload_client_inputs(
                    settings,
                    client_id=args.client_id,
                    case_name=args.case_name,
                    source_dir=args.source_dir,
                    confirm=bool(args.confirm),
                )
            )
        if args.command == "fetch-inputs":
            return _json_result(
                fetch_client_inputs(
                    settings,
                    client_id=args.client_id,
                    case_name=args.case_name,
                    confirm=bool(args.confirm),
                )
            )
        if args.command == "apply-inputs":
            return _json_result(
                apply_client_inputs(
                    settings,
                    client_id=args.client_id,
                    case_name=args.case_name,
                    confirm=bool(args.confirm),
                )
            )
        if args.command == "archive":
            return _json_result(
                archive_client_results(
                    settings,
                    case_name=args.case_name,
                    client_id=args.client_id,
                    run_label=args.run_label,
                    run_date=args.run_date,
                    summary_notes=args.summary_notes,
                    deliverables=not args.no_deliverables,
                    include_latest_time=bool(args.include_latest_time),
                    confirm=bool(args.confirm),
                )
            )
        refuse_client_bucket_into_repo(
            settings, bucket=args.bucket, dest=Path(args.dest)
        )
        print("Bucket is allowed for the public ParaView download path.")
        return 0
    except (ClientS3Error, ClientConfigError, ClassificationError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
