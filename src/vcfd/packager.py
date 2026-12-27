"""Package a client-deliverable OpenFOAM case and mesh archive.

The archive is meant for paying clients after full payment. It includes
the reproducible case dictionaries and mesh, optional analysis/renders,
and never copies vCFD automation, secrets, processor directories, or VTK
bloat. Default format is ``.tar.zst`` when ``zstd`` is available, else
``.tar.gz``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

OPENFOAM_VERSION = "v2506"
TIME_DIR_RE = re.compile(r"^[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?$")
APPLICATION_RE = re.compile(r"^\s*application\s+([A-Za-z][A-Za-z0-9_]*)\s*;", re.MULTILINE)

INCLUDE_ROOT_FILES = (
    "Allrun",
    "Allclean",
    "README.md",
    "case.yaml",
    "RESULTS.md",
    "log.checkMesh",
)
INCLUDE_ROOT_DIRS = ("constant", "system", "analysis", "renders", "client_inputs")
OPTIONAL_TIME_DIRS = ("0", "0.orig")

EXCLUDE_DIR_NAMES = frozenset(
    {
        "src",
        "prompts",
        "deploy",
        "scripts",
        ".github",
        ".cursor",
        ".git",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        "vtk",
        "dynamiccode",
        ".vcfd",
    }
)
EXCLUDE_FILE_NAMES = frozenset({".ds_store", ".env"})
SECRET_SUFFIXES = (".pem", ".key", ".pyc")
SECRET_PREFIXES = (".env.", "credentials")


class PackagerError(ValueError):
    """Raised when a case cannot be packaged safely."""


def zstd_available() -> bool:
    return shutil.which("zstd") is not None


def default_format() -> str:
    return "zst" if zstd_available() else "gz"


def validate_format(fmt: str | None) -> str:
    if fmt is None or fmt == "":
        return default_format()
    cleaned = fmt.strip().lower().lstrip(".")
    if cleaned in {"zst", "zstd", "tar.zst"}:
        if not zstd_available():
            raise PackagerError("zstd is not installed. Use --format gz.")
        return "zst"
    if cleaned in {"gz", "gzip", "tar.gz", "tgz"}:
        return "gz"
    raise PackagerError("Invalid format. Use gz or zst.")


def archive_suffix(fmt: str) -> str:
    return ".tar.zst" if fmt == "zst" else ".tar.gz"


def is_forbidden_name(name: str) -> bool:
    lowered = name.lower()
    if lowered in EXCLUDE_FILE_NAMES or lowered in EXCLUDE_DIR_NAMES:
        return True
    if lowered.startswith("processor"):
        return True
    if any(lowered.endswith(suffix) for suffix in SECRET_SUFFIXES):
        return True
    if any(lowered.startswith(prefix) for prefix in SECRET_PREFIXES):
        return True
    if lowered.startswith("credentials"):
        return True
    return False


def is_forbidden_path(relative: Path) -> bool:
    return any(is_forbidden_name(part) for part in relative.parts)


def latest_solved_time_dir(case_dir: Path) -> Path | None:
    found: list[tuple[float, Path]] = []
    for child in case_dir.iterdir():
        if not child.is_dir() or child.name in {"0", "0.orig"}:
            continue
        if TIME_DIR_RE.match(child.name):
            try:
                found.append((float(child.name), child))
            except ValueError:
                continue
    if not found:
        return None
    found.sort(key=lambda item: item[0])
    return found[-1][1]


def read_solver_name(case_dir: Path) -> str:
    control = case_dir / "system" / "controlDict"
    if not control.is_file():
        return "the solver named in system/controlDict"
    text = control.read_text(encoding="utf-8", errors="replace")
    match = APPLICATION_RE.search(text)
    if match:
        return match.group(1)
    return "the solver named in system/controlDict"


def _looks_like_repo_root(path: Path) -> bool:
    return (path / "src" / "vcfd").is_dir() and (path / "pyproject.toml").is_file()


def _infer_repo_root(start: Path) -> Path | None:
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists():
            return candidate
        if (candidate / ".gitignore").is_file() and (candidate / "cases").is_dir():
            return candidate
    return None


def _refuse_client_archive_inside_repo(case_dir: Path, dest_root: Path) -> None:
    """Client cases live outside git. Their archives must not land in the repo."""
    repo = _infer_repo_root(case_dir) or _infer_repo_root(Path.cwd().resolve())
    if repo is None:
        return
    repo = repo.resolve()
    case_outside = case_dir != repo and not case_dir.is_relative_to(repo)
    dest_inside = dest_root == repo or dest_root.is_relative_to(repo)
    if case_outside and dest_inside:
        raise PackagerError(
            "Refusing to write a client case archive into the repository. "
            "Keep the archive in the client working directory or upload it with "
            "the client S3 path."
        )


def resolve_case_dir(case_dir: str | Path) -> Path:
    raw = Path(case_dir).expanduser()
    if "\x00" in str(raw):
        raise PackagerError("case_dir contains an illegal character.")
    resolved = raw.resolve()
    if not resolved.is_dir():
        raise PackagerError(f"Case directory '{case_dir}' was not found.")
    if _looks_like_repo_root(resolved):
        raise PackagerError(
            "Refusing to package the vCFD repository root. Pass an OpenFOAM case directory."
        )
    return resolved


def _iter_files(root: Path) -> Iterable[Path]:
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            yield path


def collect_package_files(
    case_dir: Path,
    *,
    include_latest_time: bool = False,
) -> list[Path]:
    """Return case files that belong in the client archive."""
    selected: list[Path] = []
    seen: set[Path] = set()

    def add_file(path: Path) -> None:
        if not path.is_file() or path.is_symlink():
            return
        rel = path.relative_to(case_dir)
        if is_forbidden_path(rel):
            return
        resolved = path.resolve()
        if resolved in seen:
            return
        seen.add(resolved)
        selected.append(path)

    def add_tree(root: Path) -> None:
        if not root.is_dir() or root.is_symlink():
            return
        rel_root = root.relative_to(case_dir)
        if is_forbidden_path(rel_root):
            return
        for path in _iter_files(root):
            add_file(path)

    for name in OPTIONAL_TIME_DIRS:
        add_tree(case_dir / name)
    for name in INCLUDE_ROOT_DIRS:
        add_tree(case_dir / name)
    for name in INCLUDE_ROOT_FILES:
        add_file(case_dir / name)

    foam = case_dir / f"{case_dir.name}.foam"
    if foam.is_file():
        add_file(foam)

    if include_latest_time:
        latest = latest_solved_time_dir(case_dir)
        if latest is not None:
            add_tree(latest)

    selected.sort(key=lambda path: str(path.relative_to(case_dir)))
    return selected


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def render_client_readme(
    case_dir: Path,
    included: list[str],
    *,
    include_latest_time: bool,
) -> str:
    solver = read_solver_name(case_dir)
    latest_note = (
        "The latest solved time directory is included."
        if include_latest_time
        else "Solved time directories after 0/ are omitted unless requested."
    )
    lines = [
        "OpenFOAM case and mesh archive",
        f"OpenFOAM version: {OPENFOAM_VERSION}",
        "",
        "This archive contains a reproducible OpenFOAM case and mesh for",
        "CFD simulation and modeling. It is not a licensed professional",
        "engineering (PE) design or stamp.",
        "",
        latest_note,
        "",
        "Included contents:",
    ]
    for name in included:
        lines.append(f"  {name}")
    lines.extend(
        [
            "",
            "Reproduce the mesh check and solve from the unpacked case directory:",
            "  checkMesh",
            f"  {solver}",
            "",
            "Open the empty .foam marker in ParaView to inspect the mesh and fields.",
            "",
        ]
    )
    return "\n".join(lines)


def _copy_into_staging(case_dir: Path, staging: Path, files: list[Path]) -> list[str]:
    relatives: list[str] = []
    for source in files:
        rel = source.relative_to(case_dir)
        dest = staging / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        relatives.append(rel.as_posix())
    foam_name = f"{case_dir.name}.foam"
    foam_dest = staging / foam_name
    if not foam_dest.exists():
        foam_dest.write_bytes(b"")
        relatives.append(foam_name)
    relatives.sort()
    return relatives


def _write_manifest_and_sums(staging: Path, relatives: list[str]) -> None:
    manifest_lines = ["Client OpenFOAM case archive", ""]
    sum_lines: list[str] = []
    for rel in relatives:
        path = staging / rel
        digest = sha256_file(path)
        size = path.stat().st_size
        manifest_lines.append(f"{rel}\t{size}\t{digest}")
        sum_lines.append(f"{digest}  {rel}")
    (staging / "MANIFEST.txt").write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
    (staging / "SHA256SUMS").write_text("\n".join(sum_lines) + "\n", encoding="utf-8")


def _write_tar_gz(staging: Path, archive_path: Path, arcname: str) -> None:
    with tarfile.open(archive_path, "w:gz") as tar:
        tar.add(staging, arcname=arcname)


def _write_tar_zst(staging: Path, archive_path: Path, arcname: str) -> None:
    zstd = shutil.which("zstd")
    if zstd is None:
        raise PackagerError("zstd is not installed. Use --format gz.")
    with tempfile.TemporaryDirectory(prefix="vcfd-pack-") as tmp:
        tar_path = Path(tmp) / "case.tar"
        with tarfile.open(tar_path, "w") as tar:
            tar.add(staging, arcname=arcname)
        proc = subprocess.run(
            [zstd, "-f", "-q", "-o", str(archive_path), str(tar_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "zstd failed").strip()
            raise PackagerError(f"Could not write .tar.zst archive ({detail}).")


def package_client_case(
    case_dir: str | Path,
    *,
    output_dir: str | Path | None = None,
    fmt: str | None = None,
    include_latest_time: bool = False,
    archive_name: str | None = None,
) -> dict[str, Any]:
    """Write a client archive plus a SHA-256 sidecar. Returns structured paths."""
    resolved = resolve_case_dir(case_dir)
    chosen_format = validate_format(fmt)
    files = collect_package_files(resolved, include_latest_time=include_latest_time)
    if not files:
        raise PackagerError(
            f"No packable OpenFOAM files were found in '{resolved}'. "
            "Expected 0/ or 0.orig/, constant/, and system/."
        )
    required_dirs = [resolved / "constant", resolved / "system"]
    missing = [path.name for path in required_dirs if not path.is_dir()]
    if missing:
        raise PackagerError(
            f"Case '{resolved.name}' is missing required directories: {', '.join(missing)}."
        )
    if not (resolved / "0").is_dir() and not (resolved / "0.orig").is_dir():
        raise PackagerError(f"Case '{resolved.name}' is missing 0/ or 0.orig/.")

    dest_root = Path(output_dir).expanduser().resolve() if output_dir else resolved.parent
    _refuse_client_archive_inside_repo(resolved, dest_root)
    dest_root.mkdir(parents=True, exist_ok=True)
    stem = archive_name or f"{resolved.name}-client"
    archive_path = dest_root / f"{stem}{archive_suffix(chosen_format)}"
    sidecar_path = dest_root / f"{archive_path.name}.sha256"

    with tempfile.TemporaryDirectory(prefix="vcfd-client-") as tmp:
        staging = Path(tmp) / resolved.name
        staging.mkdir()
        relatives = _copy_into_staging(resolved, staging, files)
        readme = render_client_readme(
            resolved,
            relatives,
            include_latest_time=include_latest_time,
        )
        (staging / "CLIENT_README.txt").write_text(readme, encoding="utf-8")
        relatives_with_docs = relatives + ["CLIENT_README.txt"]
        _write_manifest_and_sums(staging, relatives_with_docs)
        if chosen_format == "zst":
            _write_tar_zst(staging, archive_path, resolved.name)
        else:
            _write_tar_gz(staging, archive_path, resolved.name)

    digest = sha256_file(archive_path)
    sidecar_path.write_text(f"{digest}  {archive_path.name}\n", encoding="utf-8")
    return {
        "case_dir": str(resolved),
        "archive_path": str(archive_path),
        "sha256_path": str(sidecar_path),
        "sha256": digest,
        "format": chosen_format,
        "include_latest_time": include_latest_time,
        "file_count": len(files),
        "openfoam_version": OPENFOAM_VERSION,
    }


def cli_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Package a client-deliverable OpenFOAM case and mesh archive. "
            "Default format is .tar.zst when zstd is installed, otherwise .tar.gz. "
            "By default the archive includes 0/ (or 0.orig/), constant/, system/, "
            "and optional analysis/, renders/, logs, and case notes. "
            "Pass --include-latest-time to add the latest solved time directory."
        )
    )
    parser.add_argument("case_dir", help="OpenFOAM case directory")
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Directory for the archive (default: parent of the case directory)",
    )
    parser.add_argument(
        "--format",
        dest="fmt",
        choices=("gz", "zst"),
        default=None,
        help="Archive format. Default: zst if zstd is available, else gz.",
    )
    parser.add_argument(
        "--include-latest-time",
        action="store_true",
        help="Include the latest numeric solved time directory.",
    )
    parser.add_argument(
        "--archive-name",
        default=None,
        help="Archive basename without suffix (default: <case>-client).",
    )
    parser.add_argument("--json", action="store_true", help="Print structured JSON.")
    args = parser.parse_args(argv)
    try:
        result = package_client_case(
            args.case_dir,
            output_dir=args.output_dir,
            fmt=args.fmt,
            include_latest_time=args.include_latest_time,
            archive_name=args.archive_name,
        )
    except PackagerError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(result["archive_path"])
        print(result["sha256_path"])
    return 0


if __name__ == "__main__":
    raise SystemExit(cli_main())
