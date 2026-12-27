"""GPU worker staging. No AWS calls and no GPU container."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from vcfd.config import OpenFOAMMode, Settings
from vcfd.gpu_run import (
    enable_restart,
    estimate_cost,
    pack_case,
    render_user_data,
    run_prefix,
    stage_case,
    unpack_case,
)
from vcfd.mcp_server import server as srv

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "cases" / "templates"
SCRIPTS = REPO / "deploy" / "aws" / "gpu"


def test_cost_allow_list_and_hours() -> None:
    cost = estimate_cost("g6.xlarge", 2)
    assert cost["estimated_usd"] == 1.6096
    assert cost["hourly_usd"] == 0.8048
    assert cost["warnings"] == []
    assert "not a bill" in cost["note"].lower()
    with pytest.raises(ValueError, match="c7g.xlarge"):
        estimate_cost("c7g.xlarge", 1)
    with pytest.raises(ValueError):
        estimate_cost("g6.xlarge", 0)
    warned = estimate_cost("g5.xlarge", 9)
    assert warned["warnings"]
    assert warned["estimated_usd"] == 9.054


def test_run_prefix_layout() -> None:
    prefix = run_prefix("demo", "acme", "tandem30", "20261204T000000Z-abc123")
    assert prefix == "projects/demo/clients/acme/cases/tandem30/runs/20261204T000000Z-abc123"
    with pytest.raises(ValueError):
        run_prefix("../x", "acme", "tandem30", "run1")


def test_enable_restart_on_a_copy(tmp_path: Path) -> None:
    src = TEMPLATES / "tandem_cylinders"
    dest = tmp_path / "tandem30"
    shutil.copytree(src, dest)
    original = (src / "system" / "controlDict").read_text(encoding="utf-8")
    info = enable_restart(dest)
    assert info["start_from"] == "startTime"
    updated = (dest / "system" / "controlDict").read_text(encoding="utf-8")
    assert "purgeWrite      0;" in updated
    assert (src / "system" / "controlDict").read_text(encoding="utf-8") == original
    (dest / "0.05").mkdir()
    info = enable_restart(dest)
    assert info["start_from"] == "latestTime"
    assert "latestTime" in (dest / "system" / "controlDict").read_text(encoding="utf-8")


def test_pack_skips_processor_directories(tmp_path: Path) -> None:
    case = tmp_path / "box"
    (case / "system").mkdir(parents=True)
    (case / "system" / "controlDict").write_text("endTime 1;\n", encoding="utf-8")
    (case / "processor0").mkdir()
    (case / "processor0" / "note").write_text("skip", encoding="utf-8")
    archive = tmp_path / "case.tar.gz"
    pack_case(case, archive)
    restored = unpack_case(archive, tmp_path / "out")
    assert (restored / "system" / "controlDict").is_file()
    assert not (restored / "processor0").exists()


def test_stage_checkpoint_does_not_mutate_the_source(tmp_path: Path) -> None:
    case = tmp_path / "cyl1"
    shutil.copytree(TEMPLATES / "cylinder_aeroacoustic", case)
    before = (case / "system" / "controlDict").read_text(encoding="utf-8")
    manifest = stage_case(
        case,
        tmp_path / "records",
        project="demo",
        client="acme",
        checkpoint=True,
        bucket="example-bucket",
    )
    assert manifest["instance_started"] is False
    assert manifest["solver"] == "pimpleFoam"
    assert manifest["s3_prefix"].startswith("projects/demo/clients/acme/cases/cyl1/runs/")
    assert (case / "system" / "controlDict").read_text(encoding="utf-8") == before
    restored = unpack_case(
        tmp_path / "records" / manifest["run_id"] / "case.tar.gz",
        tmp_path / "back",
    )
    assert "purgeWrite      0;" in (restored / "system" / "controlDict").read_text(encoding="utf-8")


def test_user_data_placeholders_render(tmp_path: Path) -> None:
    template = (SCRIPTS / "user-data.sh").read_text(encoding="utf-8")
    rendered = render_user_data(
        template,
        {
            "VCFD_S3_BUCKET": "bucket",
            "VCFD_S3_PREFIX": "projects/demo/clients/acme/cases/tandem30/runs/run1",
            "VCFD_CASE_NAME": "tandem30",
            "VCFD_GPU_IMAGE": "",
            "VCFD_REGION": "us-east-1",
            "VCFD_SOLVER": "pimpleFoam",
            "VCFD_RUN_ID": "run1",
            "VCFD_RESTART": "0",
            "VCFD_GPU_MAX_RUNTIME_SEC": "3600",
        },
    )
    assert "__VCFD_" not in rendered
    assert "ami-0e0b252141e2c2dbf" in rendered
    assert 'export VCFD_REGION="us-east-1"' in rendered
    assert 'export VCFD_GPU_MAX_RUNTIME_SEC="3600"' in rendered
    assert "kill -TERM" in rendered
    script = tmp_path / "user-data.sh"
    script.write_text(rendered, encoding="utf-8")
    subprocess.run(["bash", "-n", str(script)], check=True)
    with pytest.raises(ValueError):
        render_user_data("echo __VCFD_REGION__\n", {"VCFD_REGION": "us-east-1\nrm"})


def test_gpu_scripts_parse() -> None:
    names = (
        "launch-gpu.sh",
        "user-data.sh",
        "run-worker.sh",
        "status-gpu.sh",
        "teardown-gpu.sh",
        "build-gpu-image.sh",
    )
    for name in names:
        subprocess.run(["bash", "-n", str(SCRIPTS / name)], check=True)
    verify = REPO / "scripts" / "verify-gpu-solve.sh"
    subprocess.run(["bash", "-n", str(verify)], check=True)
    launch = (SCRIPTS / "launch-gpu.sh").read_text(encoding="utf-8")
    assert "Refusing to launch voice AMI" in launch
    assert "ami-0e0b252141e2c2dbf" in launch


def test_launch_dry_run_does_not_call_aws() -> None:
    env = dict(os.environ)
    env["VCFD_PYTHON"] = sys.executable
    good = subprocess.run(
        ["bash", "deploy/aws/gpu/launch-gpu.sh", "--dry-run"],
        cwd=REPO,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert good.returncode == 0, good.stderr
    assert "No instance" in good.stdout
    assert "ami-0e0b252141e2c2dbf" in good.stdout
    g5 = subprocess.run(
        ["bash", "deploy/aws/gpu/launch-gpu.sh", "--dry-run", "--instance-type", "g5.xlarge"],
        cwd=REPO,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert g5.returncode == 0, g5.stderr
    assert "g5.xlarge" in g5.stdout
    assert "No instance" in g5.stdout
    bad = subprocess.run(
        ["bash", "deploy/aws/gpu/launch-gpu.sh", "--dry-run", "--instance-type", "c7g.xlarge"],
        cwd=REPO,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert bad.returncode != 0
    assert "c7g.xlarge" in bad.stderr


def test_max_runtime_clamp() -> None:
    from vcfd.gpu_run import max_runtime_sec

    assert max_runtime_sec(1) == 3600
    assert max_runtime_sec(0.01) == 60
    assert max_runtime_sec(30) == 86400


def test_stage_pipe_smoke_uses_simplefoam(tmp_path: Path) -> None:
    source = REPO / "cases" / "projects" / "laminar-pipe-flow-case2-3d-gpu"
    before = (source / "system" / "controlDict").read_text(encoding="utf-8")
    solution = (source / "system" / "fvSolution").read_text(encoding="utf-8")
    manifest = stage_case(source, tmp_path / "records")
    assert manifest["solver"] == "simpleFoam"
    assert manifest["max_runtime_sec"] == 3600
    assert manifest["instance_started"] is False
    assert (source / "system" / "controlDict").read_text(encoding="utf-8") == before
    assert "petscFoam" not in before
    assert "GAMG" in solution
    assert "aijcusparse" not in solution


def test_build_and_verify_scripts_dry_run() -> None:
    build = subprocess.run(
        ["bash", "deploy/aws/gpu/build-gpu-image.sh"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert build.returncode == 2
    dry = subprocess.run(
        ["bash", "deploy/aws/gpu/build-gpu-image.sh", "--dry-run"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert dry.returncode == 0, dry.stderr
    assert "docker build" in dry.stdout
    assert "Dockerfile.openfoam-cuda" in dry.stdout
    assert "vcfd-openfoam-cuda:v2506" in dry.stdout
    assert "was not executed" in dry.stdout
    command_line = dry.stdout.splitlines()[0].strip()
    assert command_line.endswith("deploy/aws/gpu")
    assert not command_line.rstrip().endswith(str(REPO))
    if "buildx" in command_line:
        assert "--load" in command_line
        assert "DOCKER_BUILDKIT=1" in command_line
    dockerfile = (SCRIPTS / "Dockerfile.openfoam-cuda").read_text(encoding="utf-8")
    assert "COPY vcfd-openfoam-bashrc /opt/vcfd-openfoam/etc/bashrc" in dockerfile
    assert "<<'EOF'" not in dockerfile
    assert "<<" not in dockerfile
    assert "https://dl.openfoam.com/source/v2506/OpenFOAM-v2506.tgz" in dockerfile
    assert "https://dl.openfoam.com/source/v2506/ThirdParty-v2506.tgz" in dockerfile
    assert "develop.openfoam.com" not in dockerfile
    assert "set -euo pipefail" not in dockerfile
    assert dockerfile.count("set +u") >= 2
    assert dockerfile.count("set +e") >= 2
    assert "libfl-dev" in dockerfile
    assert "petsc-cuda-gencode.sh" in dockerfile
    assert "check-petsc-sm75.sh" in dockerfile
    gencode = (SCRIPTS / "petsc-cuda-gencode.sh").read_text(encoding="utf-8")
    check = (SCRIPTS / "check-petsc-sm75.sh").read_text(encoding="utf-8")
    assert "-gencode arch=compute_75,code=sm_75" in gencode
    assert "-gencode arch=compute_86,code=sm_86" in gencode
    assert "-gencode arch=compute_89,code=sm_89" in gencode
    assert "sm_75" in check
    assert "cuobjdump -lelf" in check
    bashrc = (SCRIPTS / "vcfd-openfoam-bashrc").read_text(encoding="utf-8")
    assert "export PETSC_DIR=/opt/petsc" in bashrc
    assert "export PETSC_ARCH=arch-linux-cuda" in bashrc
    assert "unset PETSC_ARCH_PATH" in bashrc
    assert "export PETSC_ARCH_PATH" not in bashrc
    assert 'export PETSC_OPTIONS="${PETSC_OPTIONS:--use_gpu_aware_mpi 0}"' in bashrc
    worker = (SCRIPTS / "run-worker.sh").read_text(encoding="utf-8")
    assert "verify-gpu-solve.sh" in worker
    assert "set -e; if [ -f /openfoam/bash.rc ]" not in worker
    case = REPO / "cases" / "projects" / "laminar-pipe-flow-case2-3d-gpu"
    before = (case / "system" / "fvSolution").read_text(encoding="utf-8")
    verify = subprocess.run(
        [
            "bash",
            "scripts/verify-gpu-solve.sh",
            "--dry-run",
            "--case",
            str(case),
            "--image",
            "vcfd-openfoam-cuda:v2506",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert verify.returncode == 0, verify.stderr
    assert "blockMesh && checkMesh && simpleFoam" in verify.stdout
    assert "--gpus" in verify.stdout
    assert "vcfd-openfoam-cuda:v2506" in verify.stdout
    assert "was not executed" in verify.stdout
    assert "fi; set -e;" in verify.stdout
    assert "set -e; if" not in verify.stdout
    assert '-e PETSC_OPTIONS="-use_gpu_aware_mpi 0"' in verify.stdout
    script = (REPO / "scripts" / "verify-gpu-solve.sh").read_text(encoding="utf-8")
    assert 'sleep "${VCFD_GPU_POLL_INTERVAL:-0.2}"' in script
    assert "sleep 1" not in script
    assert (case / "system" / "fvSolution").read_text(encoding="utf-8") == before


def test_gpu_dicts_keep_cpu_parity() -> None:
    root = REPO / "cases" / "projects" / "laminar-pipe-flow-case2-3d-gpu" / "system"
    cpu_control = (root / "controlDict").read_text(encoding="utf-8")
    gpu_control = (root / "controlDict.gpu").read_text(encoding="utf-8")
    cpu_solution = (root / "fvSolution").read_text(encoding="utf-8")
    gpu_solution = (root / "fvSolution.gpu").read_text(encoding="utf-8")
    assert "application     simpleFoam;" in cpu_control
    assert "endTime         20;" in cpu_control
    assert "petscFoam" not in cpu_control
    assert "libs            (petscFoam);" in gpu_control
    assert "endTime         20;" in gpu_control
    assert "GAMG" in cpu_solution
    assert "PBiCG" in cpu_solution
    assert "aijcusparse" not in cpu_solution
    assert "solver          petsc;" in gpu_solution
    assert "mat_type        aijcusparse;" in gpu_solution
    assert "vec_type" not in gpu_solution
    assert "pc_type         gamg;" in gpu_solution
    assert "pc_type         jacobi;" in gpu_solution
    assert "bjacobi" not in gpu_solution


def test_mcp_stage_and_status(tmp_path: Path) -> None:
    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=TEMPLATES,
        jobs_root=tmp_path / "jobs",
        openfoam_mode=OpenFOAMMode.MOCK,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
        s3_bucket=None,
    )
    settings.ensure_dirs()
    srv._init(settings)
    created = srv.create_case(
        name="tandem30",
        template="tandem_cylinders",
        classification="public_demo",
    )
    assert created["success"] is True
    staged = srv.stage_gpu_run(case_name="tandem30", project="demo", client="acme")
    assert staged["success"] is True
    assert "No instance was started" in staged["summary"]
    assert "0.8048" in staged["summary"]
    assert staged["data"]["instance_started"] is False
    status = srv.get_gpu_run_status(run_id=staged["data"]["run_id"])
    assert status["success"] is True
    assert "staged" in status["summary"]
    assert "No new instance was started" in status["summary"]
    refused = srv.stage_gpu_run(case_name="tandem30", instance_type="c7g.xlarge")
    assert refused["success"] is False
