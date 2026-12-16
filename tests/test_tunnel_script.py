"""tunnel.sh refuses an empty token and stops cleanly. It does not start ngrok."""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "tunnel.sh"


def _run(args: list[str], tmp_path: Path, token: str = "") -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["VCFD_AUTH_TOKEN"] = token
    env["VCFD_TUNNEL_PID"] = str(tmp_path / "tunnel.pid")
    env.pop("NGROK_URL", None)
    return subprocess.run(
        [str(SCRIPT), *args],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_start_refuses_empty_token(tmp_path: Path):
    result = _run(["start"], tmp_path, token="")
    assert result.returncode != 0
    assert "VCFD_AUTH_TOKEN" in result.stderr
    assert not (tmp_path / "tunnel.pid").exists()


def test_stop_when_not_running(tmp_path: Path):
    result = _run(["stop"], tmp_path)
    assert result.returncode == 0
    assert "stopped" in result.stdout.lower()


def test_script_has_no_home_path_or_authtoken():
    text = SCRIPT.read_text()
    assert "/Users/" not in text
    assert "authtoken" not in text.lower()
