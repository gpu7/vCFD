"""The SSH security-group plan touches TCP 22 only and never calls AWS."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.sg_ssh_plan import SSH_DESCRIPTION, plan_ssh_update  # noqa: E402

SCRIPT = ROOT / "scripts" / "update-aws-sg-my-ip.sh"
EXAMPLE = {
    "IpProtocol": "tcp",
    "FromPort": 22,
    "ToPort": 22,
    "IpRanges": [{"CidrIp": "198.51.100.8/32", "Description": "operator SSH"}],
}


def test_replaces_other_ssh_cidr_and_ignores_other_ports():
    permissions = [
        EXAMPLE,
        {
            "IpProtocol": "tcp",
            "FromPort": 8000,
            "ToPort": 8000,
            "IpRanges": [{"CidrIp": "0.0.0.0/0", "Description": "MCP"}],
        },
        {
            "IpProtocol": "tcp",
            "FromPort": 80,
            "ToPort": 80,
            "IpRanges": [{"CidrIp": "0.0.0.0/0"}],
        },
        {
            "IpProtocol": "tcp",
            "FromPort": 20,
            "ToPort": 30,
            "IpRanges": [{"CidrIp": "203.0.113.9/32"}],
        },
    ]
    plan = plan_ssh_update(permissions, "203.0.113.10/32")
    assert plan["add"] is True
    assert plan["port"] == 22
    assert plan["description"] == SSH_DESCRIPTION
    assert plan["description"] == "operator SSH"
    assert plan["revoke"] == [{"port": 22, "cidr": "198.51.100.8/32"}]


def test_keeps_the_current_address():
    permissions = [
        {
            "IpProtocol": "tcp",
            "FromPort": 22,
            "ToPort": 22,
            "IpRanges": [{"CidrIp": "203.0.113.10/32", "Description": "operator SSH"}],
        }
    ]
    plan = plan_ssh_update(permissions, "203.0.113.10/32")
    assert plan["add"] is False
    assert plan["revoke"] == []


def test_leaves_other_descriptions_and_refuses_world_open():
    permissions = [
        {
            "IpProtocol": "tcp",
            "FromPort": 22,
            "ToPort": 22,
            "IpRanges": [
                {"CidrIp": "0.0.0.0/0"},
                {"CidrIp": "203.0.113.50/32", "Description": "break-glass"},
                {"CidrIp": "0.0.0.0/0", "Description": "operator SSH"},
            ],
        }
    ]
    plan = plan_ssh_update(permissions, "203.0.113.10/32")
    assert plan["add"] is True
    assert plan["revoke"] == []
    for bad in ("0.0.0.0/0", "0.0.0.0/32", "10.1.2.3/24", "not-an-ip"):
        try:
            plan_ssh_update(permissions, bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")


def test_script_refuses_non_ssh_ports():
    env = os.environ.copy()
    env["PORTS"] = "8000"
    env["MY_IP"] = "203.0.113.10"
    result = subprocess.run(
        [str(SCRIPT)],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert "8000" in result.stderr
    assert "22" in result.stderr


def test_script_refuses_world_open_address_without_calling_aws():
    env = os.environ.copy()
    env["MY_IP"] = "0.0.0.0"
    env["PATH"] = "/usr/bin:/bin"
    result = subprocess.run(
        [str(SCRIPT)],
        cwd=ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert "Refuse MY_IP" in result.stderr


def test_help_and_defaults_do_not_target_the_voice_or_wallet_group():
    result = subprocess.run(
        [str(SCRIPT), "--help"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0
    text = SCRIPT.read_text(encoding="utf-8")
    config = (ROOT / "deploy" / "aws" / "openfoam-gpu.env").read_text(encoding="utf-8")
    combined = text + config + result.stdout
    assert "sg-0941ac19f0a0f1eea" in combined
    assert "sg-052d8e33c3c5145a9" not in text
    assert "sg-04e9e86b18199e18f" not in text
    assert "latest.env" in text
    assert "source \"$ROOT/deploy/aws/out/latest.env\"" not in text
    assert "source deploy/aws/out/latest.env" not in text
    ssh = (ROOT / "ssh-gpu.sh").read_text(encoding="utf-8")
    assert "VCFD_GPU_IP:-44.206.48.112" in ssh
    wrapper = (ROOT / "update-aws-sg-my-ip.sh").read_text(encoding="utf-8")
    assert "scripts/update-aws-sg-my-ip.sh" in wrapper
    assert "sg_ingress_plan" not in text
