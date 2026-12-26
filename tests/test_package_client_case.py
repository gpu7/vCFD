"""Client OpenFOAM case packager: includes, excludes, checksums, and formats."""

from __future__ import annotations

import io
import os
import stat
import subprocess
import tarfile
from pathlib import Path

import pytest

from vcfd.packager import (
    collect_package_files,
    package_client_case,
    zstd_available,
)

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "package_client_case.sh"


def _write_case(root: Path, name: str = "pipe_client") -> Path:
    case = root / name
    (case / "0").mkdir(parents=True)
    (case / "constant" / "polyMesh").mkdir(parents=True)
    (case / "system").mkdir()
    (case / "analysis").mkdir()
    (case / "renders").mkdir()
    (case / "0" / "U").write_text("internalField uniform (1 0 0);\n", encoding="utf-8")
    (case / "0" / "p").write_text("internalField uniform 0;\n", encoding="utf-8")
    (case / "constant" / "polyMesh" / "boundary").write_text("boundary\n", encoding="utf-8")
    (case / "constant" / "transportProperties").write_text("nu 0.01;\n", encoding="utf-8")
    (case / "system" / "controlDict").write_text("application     simpleFoam;\n", encoding="utf-8")
    (case / "system" / "fvSchemes").write_text("ddtSchemes {}\n", encoding="utf-8")
    (case / "Allrun").write_text("#!/bin/sh\nsimpleFoam\n", encoding="utf-8")
    (case / "README.md").write_text("Pipe case\n", encoding="utf-8")
    (case / "case.yaml").write_text("name: pipe_client\n", encoding="utf-8")
    (case / "log.checkMesh").write_text("Mesh OK.\n", encoding="utf-8")
    (case / "analysis" / "residuals.csv").write_text("iter,Ux\n1,1e-4\n", encoding="utf-8")
    (case / "renders" / "velocity_slice.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (case / "100").mkdir()
    (case / "100" / "U").write_text("solved U\n", encoding="utf-8")
    (case / f"{name}.foam").write_bytes(b"")
    return case


def _plant_forbidden(case: Path) -> None:
    (case / ".env").write_text("VCFD_AUTH_TOKEN=secret\n", encoding="utf-8")
    (case / "secret.pem").write_text("PRIVATE KEY\n", encoding="utf-8")
    (case / "id.key").write_text("key\n", encoding="utf-8")
    (case / "credentials.json").write_text("{}\n", encoding="utf-8")
    (case / ".git").mkdir()
    (case / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    (case / "processor0").mkdir()
    (case / "processor0" / "U").write_text("proc\n", encoding="utf-8")
    (case / "VTK").mkdir()
    (case / "VTK" / "case.vtu").write_text("vtk\n", encoding="utf-8")
    (case / "scripts").mkdir()
    (case / "scripts" / "adapt_case.py").write_text("print('no')\n", encoding="utf-8")
    (case / "prompts").mkdir()
    (case / "prompts" / "voice_agent_system.md").write_text("secret prompt\n", encoding="utf-8")
    (case / "src").mkdir()
    (case / "src" / "vcfd.py").write_text("internal\n", encoding="utf-8")
    (case / "__pycache__").mkdir()
    (case / "__pycache__" / "x.pyc").write_bytes(b"pyc")
    (case / ".DS_Store").write_bytes(b"ds")


def _archive_names(archive: Path) -> list[str]:
    if archive.name.endswith(".tar.gz"):
        with tarfile.open(archive, "r:gz") as tar:
            return tar.getnames()
    raw = subprocess.check_output(["zstd", "-d", "-c", str(archive)])
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tar:
        return tar.getnames()


def _extract(archive: Path, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    if archive.name.endswith(".tar.gz"):
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(dest, filter="data")
    else:
        raw = subprocess.check_output(["zstd", "-d", "-c", str(archive)])
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tar:
            tar.extractall(dest, filter="data")
    children = [path for path in dest.iterdir() if path.is_dir()]
    assert len(children) == 1
    return children[0]


def test_script_is_executable_and_documents_defaults() -> None:
    mode = SCRIPT.stat().st_mode
    assert mode & stat.S_IXUSR
    text = SCRIPT.read_text(encoding="utf-8")
    assert "set -euo pipefail" in text
    assert "--include-latest-time" in text
    help_proc = subprocess.run(
        [str(SCRIPT), "--help"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_proc.returncode == 2
    assert "include-latest-time" in help_proc.stdout


def test_collect_excludes_forbidden_and_solved_time(tmp_path: Path) -> None:
    case = _write_case(tmp_path)
    _plant_forbidden(case)
    files = collect_package_files(case, include_latest_time=False)
    relatives = {path.relative_to(case).as_posix() for path in files}
    assert "0/U" in relatives
    assert "constant/polyMesh/boundary" in relatives
    assert "system/controlDict" in relatives
    assert "analysis/residuals.csv" in relatives
    assert "renders/velocity_slice.png" in relatives
    assert "log.checkMesh" in relatives
    assert "100/U" not in relatives
    forbidden = {
        ".env",
        "secret.pem",
        "id.key",
        "credentials.json",
        ".git/config",
        "processor0/U",
        "VTK/case.vtu",
        "scripts/adapt_case.py",
        "prompts/voice_agent_system.md",
        "src/vcfd.py",
        "__pycache__/x.pyc",
        ".DS_Store",
    }
    assert relatives.isdisjoint(forbidden)


def test_include_latest_time(tmp_path: Path) -> None:
    case = _write_case(tmp_path)
    files = collect_package_files(case, include_latest_time=True)
    relatives = {path.relative_to(case).as_posix() for path in files}
    assert "100/U" in relatives


def test_tar_gz_archive_contents_and_excludes(tmp_path: Path) -> None:
    case = _write_case(tmp_path)
    _plant_forbidden(case)
    out = tmp_path / "out"
    result = package_client_case(case, output_dir=out, fmt="gz")
    archive = Path(result["archive_path"])
    assert archive.name == "pipe_client-client.tar.gz"
    assert archive.is_file()
    sidecar = Path(result["sha256_path"])
    assert sidecar.is_file()
    assert result["sha256"] in sidecar.read_text(encoding="utf-8")

    names = _archive_names(archive)
    joined = "\n".join(names)
    assert "pipe_client/0/U" in names
    assert "pipe_client/constant/polyMesh/boundary" in names
    assert "pipe_client/system/controlDict" in names
    assert "pipe_client/MANIFEST.txt" in names
    assert "pipe_client/SHA256SUMS" in names
    assert "pipe_client/CLIENT_README.txt" in names
    assert "pipe_client/analysis/residuals.csv" in names
    assert "pipe_client/renders/velocity_slice.png" in names
    assert "pipe_client/100/U" not in names
    for banned in (
        ".env",
        "secret.pem",
        "id.key",
        "credentials.json",
        ".git/config",
        "processor0",
        "scripts/adapt_case.py",
        "prompts/voice_agent_system.md",
        "src/vcfd.py",
        "VTK/case.vtu",
    ):
        assert banned not in joined

    extracted = _extract(archive, tmp_path / "extracted")
    readme = (extracted / "CLIENT_README.txt").read_text(encoding="utf-8")
    assert "OpenFOAM version: v2506" in readme
    assert "checkMesh" in readme
    assert "simpleFoam" in readme
    assert "professional" in readme.lower()
    assert "PE" in readme
    manifest = (extracted / "MANIFEST.txt").read_text(encoding="utf-8")
    sums = (extracted / "SHA256SUMS").read_text(encoding="utf-8")
    assert "0/U" in manifest
    assert "0/U" in sums
    assert ".env" not in manifest


@pytest.mark.skipif(not zstd_available(), reason="zstd is not installed")
def test_tar_zst_archive_when_zstd_installed(tmp_path: Path) -> None:
    case = _write_case(tmp_path, "zst_case")
    _plant_forbidden(case)
    result = package_client_case(case, output_dir=tmp_path / "out", fmt="zst")
    archive = Path(result["archive_path"])
    assert archive.name.endswith(".tar.zst")
    names = _archive_names(archive)
    assert "zst_case/system/controlDict" in names
    assert "zst_case/CLIENT_README.txt" in names
    joined = "\n".join(names)
    assert ".env" not in joined
    assert "processor0" not in joined


def test_shell_cli_creates_gz_archive(tmp_path: Path) -> None:
    case = _write_case(tmp_path, "shell_case")
    _plant_forbidden(case)
    out = tmp_path / "shell_out"
    proc = subprocess.run(
        [str(SCRIPT), str(case), "--output-dir", str(out), "--format", "gz"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PATH": os.environ.get("PATH", "")},
    )
    assert proc.returncode == 0, proc.stderr
    archive = out / "shell_case-client.tar.gz"
    assert archive.is_file()
    names = _archive_names(archive)
    joined = "\n".join(names)
    assert "shell_case/0/p" in names
    assert ".env" not in joined
    assert "prompts/" not in joined


def test_refuses_repo_root() -> None:
    with pytest.raises(Exception, match="repository root"):
        package_client_case(REPO, fmt="gz")


def test_default_format_prefers_zst_when_available() -> None:
    from vcfd.packager import default_format

    if zstd_available():
        assert default_format() == "zst"
    else:
        assert default_format() == "gz"
