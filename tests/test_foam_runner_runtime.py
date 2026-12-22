"""Docker argv for the CPU voice image and a future GPU host."""

from pathlib import Path

import pytest

from vcfd.config import OpenFOAMMode, OpenFOAMRuntime, Settings
from vcfd.mcp_server.foam_runner import FoamRunner

CPU_IMAGE = "opencfd/openfoam-default:2506"


def _docker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "vcfd.mcp_server.foam_runner.shutil.which",
        lambda _name: "/usr/bin/docker",
    )


def test_cpu_argv_uses_stock_image_and_skips_gpus(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docker(monkeypatch)
    settings = Settings(
        openfoam_mode=OpenFOAMMode.DOCKER,
        openfoam_runtime=OpenFOAMRuntime.CPU,
        openfoam_docker_image=CPU_IMAGE,
        openfoam_gpu_image="example/openfoam-cuda:future",
        openfoam_gpus="all",
    )
    case = tmp_path / "pipe"
    case.mkdir()
    argv = FoamRunner(settings).build_command(case, ["simpleFoam"])
    assert CPU_IMAGE in argv
    assert "example/openfoam-cuda:future" not in argv
    assert "--gpus" not in argv
    assert "--platform" not in argv
    assert "PETSC_OPTIONS" not in argv
    shell = argv[-1]
    assert shell.startswith("set -e; if [ -f /openfoam/bash.rc ]")


def test_gpu_without_image_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _docker(monkeypatch)
    settings = Settings(
        openfoam_mode=OpenFOAMMode.DOCKER,
        openfoam_runtime=OpenFOAMRuntime.GPU,
        openfoam_gpu_image=None,
        openfoam_gpus="all",
    )
    case = tmp_path / "heavy"
    case.mkdir()
    with pytest.raises(RuntimeError, match="VCFD_OPENFOAM_GPU_IMAGE"):
        FoamRunner(settings).build_command(case, ["pimpleFoam"])


def test_gpu_argv_adds_image_platform_gpus_and_mount(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docker(monkeypatch)
    settings = Settings(
        openfoam_mode=OpenFOAMMode.DOCKER,
        openfoam_runtime=OpenFOAMRuntime.GPU,
        openfoam_gpu_image="example/openfoam-cuda:future",
        openfoam_gpus="all",
        openfoam_docker_platform="linux/amd64",
        docker_extra_mounts="/data/acoustic:/acoustic",
    )
    case = tmp_path / "aero"
    case.mkdir()
    argv = FoamRunner(settings).build_command(case, ["pimpleFoam"])
    assert argv[argv.index("--gpus") + 1] == "all"
    assert any("/opt/vcfd-openfoam/etc/bashrc" in part for part in argv)
    assert argv[argv.index("--platform") + 1] == "linux/amd64"
    assert "example/openfoam-cuda:future" in argv
    assert CPU_IMAGE not in argv
    assert "/data/acoustic:/acoustic" in argv
    assert f"{case.parent}:/work" in argv
    assert "PETSC_OPTIONS=-use_gpu_aware_mpi 0" in argv
    shell = argv[-1]
    assert "fi; set -e;" in shell
    assert not shell.startswith("set -e;")


def test_gpu_without_device_list_uses_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _docker(monkeypatch)
    settings = Settings(
        openfoam_mode=OpenFOAMMode.DOCKER,
        openfoam_runtime=OpenFOAMRuntime.GPU,
        openfoam_gpu_image="vcfd-openfoam-cuda:v2506",
        openfoam_gpus=None,
    )
    case = tmp_path / "pipe"
    case.mkdir()
    argv = FoamRunner(settings).build_command(case, ["simpleFoam"])
    assert argv[argv.index("--gpus") + 1] == "all"
    assert "vcfd-openfoam-cuda:v2506" in argv
    assert CPU_IMAGE not in argv


def test_blank_optional_strings_are_unset() -> None:
    settings = Settings(
        openfoam_gpu_image="",
        openfoam_docker_platform="  ",
        openfoam_gpus="",
        docker_extra_mounts="",
    )
    assert settings.openfoam_gpu_image is None
    assert settings.openfoam_docker_platform is None
    assert settings.openfoam_gpus is None
    assert settings.extra_mounts() == []


def test_extra_mount_without_colon_is_rejected() -> None:
    settings = Settings(docker_extra_mounts="nocolon")
    with pytest.raises(ValueError, match="host:container"):
        settings.extra_mounts()
