"""Offline checks for the draft per-client CloudFormation template."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.validate_client_isolation import (  # noqa: E402
    PARAMS_PATH,
    TEMPLATE_PATH,
    load_example_params,
    load_template,
    validate_template,
)

DOCS = ROOT / "docs" / "client-aws-isolation.md"


def test_template_and_example_params_exist():
    assert TEMPLATE_PATH.is_file()
    assert PARAMS_PATH.is_file()
    assert DOCS.is_file()


def test_offline_validation_passes():
    assert validate_template() == []


def test_example_params_use_dummy_values_only():
    params = load_example_params()
    assert params["ClientId"] == "example-client"
    assert params["KeyName"] == "example-client-gpu"
    assert params["VpcId"].startswith("vpc-")
    assert params["AmiId"].startswith("ami-")
    blob = PARAMS_PATH.read_text(encoding="utf-8")
    assert "0.0.0.0/0" not in blob
    assert "openfoam-gpu" not in blob
    assert "vcfd-projects" not in blob


def test_template_does_not_create_compute_or_keys():
    template = load_template()
    types = {body["Type"] for body in template["Resources"].values()}
    assert "AWS::EC2::Instance" not in types
    assert "AWS::EC2::EIP" not in types
    assert "AWS::EC2::KeyPair" not in types


def test_docs_cover_validate_deploy_and_cloudtrail():
    text = DOCS.read_text(encoding="utf-8")
    assert "uv run python scripts/validate_client_isolation.py" in text
    assert "owner" in text.lower()
    assert "vcfd-management-trail" in text
    assert "vcfd-cloudtrail-102052607156" in text
    assert "put-event-selectors" in text
    assert "get-event-selectors" in text
    assert "hop limit" in text.lower()
    assert "MetadataHopLimit" in text
    assert "Do not deploy" in text or "do not deploy" in text.lower()


def test_clients_example_stays_dummy():
    example = json.loads((ROOT / "config" / "clients.example.json").read_text(encoding="utf-8"))
    client = example["clients"]["example-client"]
    assert client["s3_bucket"] == "example-client-vcfd"
