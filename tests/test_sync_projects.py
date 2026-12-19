"""Project sync scripts print aws s3 sync commands and do not call AWS."""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def _run(name: str, *args: str, env: dict | None = None) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    merged.pop("AWS_PROFILE", None)
    merged.pop("VCFD_PROJECTS_BUCKET", None)
    merged.pop("AWS_REGION", None)
    if env:
        merged.update(env)
    return subprocess.run(
        [str(SCRIPTS / name), *args],
        cwd=ROOT,
        env=merged,
        text=True,
        capture_output=True,
        check=False,
    )


def _aws_lines(result: subprocess.CompletedProcess[str]) -> list[str]:
    return [line for line in result.stdout.splitlines() if line.startswith("aws ")]


def test_upload_and_download_directions():
    up = _run("sync-projects-to-s3.sh", "--dry-run")
    down = _run("sync-projects-from-s3.sh", "--dry-run")
    ec2 = _run("sync-projects-ec2.sh", "--dry-run")
    assert up.returncode == 0
    assert down.returncode == 0
    assert ec2.returncode == 0
    up_lines = _aws_lines(up)
    down_lines = _aws_lines(down)
    assert len(up_lines) == 2
    assert len(down_lines) == 2
    assert "cases/projects" in up_lines[0] and "s3://vcfd-projects/projects/" in up_lines[0]
    assert up_lines[0].index("cases/projects") < up_lines[0].index("s3://")
    assert "cases/workspace" in up_lines[1] and "s3://vcfd-projects/workspace/" in up_lines[1]
    projects = down_lines[0]
    workspace = down_lines[1]
    assert projects.index("s3://vcfd-projects/projects/") < projects.index("cases/projects")
    assert workspace.index("s3://vcfd-projects/workspace/") < workspace.index("cases/workspace")
    assert _aws_lines(ec2) == down_lines
    for line in up_lines + down_lines:
        assert "--region us-east-1" in line
        assert "--delete" not in line
        assert "--exclude" in line
        assert "*.pem" in line


def test_profile_and_overrides():
    flagged = _run("sync-projects-to-s3.sh", "--profile", "demo", "--dry-run")
    from_env = _run("sync-projects-from-s3.sh", "--dry-run", env={"AWS_PROFILE": "demo"})
    custom = _run(
        "sync-projects-ec2.sh",
        "--dry-run",
        env={"VCFD_PROJECTS_BUCKET": "other-bucket", "AWS_REGION": "eu-west-1"},
    )
    assert flagged.returncode == 0
    assert "--profile demo" in _aws_lines(flagged)[0]
    assert "--profile demo" in _aws_lines(from_env)[0]
    assert "s3://other-bucket/projects/" in custom.stdout
    assert "--region eu-west-1" in custom.stdout


def test_help_and_no_voice_env():
    result = _run("sync-projects-to-s3.sh", "--help")
    assert result.returncode == 0
    assert "vcfd-projects" in result.stdout
    text = "\n".join(path.read_text(encoding="utf-8") for path in SCRIPTS.glob("sync-projects*.sh"))
    assert "latest.env" in text
    assert "source " not in text
    assert "--delete" not in text
    assert "sg-04e9e86b18199e18f" not in text
    assert "sg-052d8e33c3c5145a9" not in text
