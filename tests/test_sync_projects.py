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


def _normalize_tmp(line: str) -> str:
    parts = line.split()
    return " ".join("/tmp/tmp.XXXX" if part.startswith("/tmp/tmp.") else part for part in parts)


def test_upload_and_download_directions():
    up = _run("sync-projects-to-s3.sh", "--dry-run")
    down = _run("sync-projects-from-s3.sh", "--dry-run")
    ec2 = _run("sync-projects-ec2.sh", "--dry-run")
    assert up.returncode == 0, up.stderr
    assert down.returncode == 0, down.stderr
    assert ec2.returncode == 0, ec2.stderr
    up_lines = _aws_lines(up)
    down_lines = _aws_lines(down)
    assert up_lines
    assert down_lines
    assert any("cases/projects/laminar-pipe-flow-case2" in line for line in up_lines)
    assert any("s3://vcfd-projects/projects/laminar-pipe-flow-case2" in line for line in up_lines)
    assert any("s3://vcfd-projects/projects/laminar-pipe-flow-case2" in line for line in down_lines)
    assert any("cases/projects/laminar-pipe-flow-case2" in line for line in down_lines)
    assert any("s3://vcfd-projects/workspace/" in line for line in down_lines)
    assert "filter-downloaded-workspace" in down.stdout
    assert [_normalize_tmp(line) for line in _aws_lines(ec2)] == [
        _normalize_tmp(line) for line in down_lines
    ]
    for line in up_lines + down_lines:
        assert "--region us-east-1" in line
        assert "--delete" not in line
        assert "--exclude" in line
        assert "*.pem" in line
        assert "cases/projects " not in line
        assert "s3://vcfd-projects/projects/ " not in line


def test_profile_and_overrides():
    flagged = _run("sync-projects-to-s3.sh", "--profile", "demo", "--dry-run")
    from_env = _run("sync-projects-from-s3.sh", "--dry-run", env={"AWS_PROFILE": "demo"})
    custom = _run(
        "sync-projects-ec2.sh",
        "--dry-run",
        env={"VCFD_PROJECTS_BUCKET": "other-bucket", "AWS_REGION": "eu-west-1"},
    )
    assert flagged.returncode == 0, flagged.stderr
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
    assert "\nsource " not in text
    assert not text.startswith("source ")
    assert "--delete" not in text
    assert "sg-04e9e86b18199e18f" not in text
    assert "sg-052d8e33c3c5145a9" not in text
    assert "mapfile " not in text
    assert "readarray" not in text


def test_sync_fails_closed_without_allow_list(tmp_path: Path):
    env = os.environ.copy()
    env["VCFD_PUBLIC_DEMOS_FILE"] = str(tmp_path / "missing.json")
    # The helper prefers the repo allow-list, so hide it by pointing the
    # publication module at a missing sibling through a copied script root.
    fake = tmp_path / "repo"
    (fake / "scripts").mkdir(parents=True)
    (fake / "cases" / "projects").mkdir(parents=True)
    (fake / "cases" / "workspace").mkdir(parents=True)
    script = fake / "scripts" / "sync-projects-common.sh"
    script.write_text((SCRIPTS / "sync-projects-common.sh").read_text(encoding="utf-8"))
    script.chmod(0o755)
    result = subprocess.run(
        [str(script), "upload", "--dry-run"],
        cwd=fake,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert "failed closed" in result.stderr.lower() or "allow-list" in result.stderr.lower()
