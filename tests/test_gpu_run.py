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
        },
    )
    assert "__VCFD_" not in rendered
    assert "ami-0e0b252141e2c2dbf" in rendered
    assert 'export VCFD_REGION="us-east-1"' in rendered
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
    )
    for name in names:
        subprocess.run(["bash", "-n", str(SCRIPTS / name)], check=True)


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
    created = srv.create_case(name="tandem30", template="tandem_cylinders")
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
