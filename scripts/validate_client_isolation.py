#!/usr/bin/env python3
"""Offline checks for the draft per-client CloudFormation template.

This script reads files in the repository. It does not call AWS, create a
stack, or launch an instance.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_PATH = ROOT / "deploy" / "aws" / "client" / "isolation.yaml"
PARAMS_PATH = ROOT / "deploy" / "aws" / "client" / "example-params.json"

FORBIDDEN_RESOURCE_TYPES = frozenset(
    {
        "AWS::EC2::Instance",
        "AWS::EC2::EIP",
        "AWS::EC2::EIPAssociation",
        "AWS::EC2::KeyPair",
    }
)
REQUIRED_RESOURCE_TYPES = frozenset(
    {
        "AWS::KMS::Key",
        "AWS::KMS::Alias",
        "AWS::S3::Bucket",
        "AWS::S3::BucketPolicy",
        "AWS::IAM::Role",
        "AWS::IAM::InstanceProfile",
        "AWS::EC2::SecurityGroup",
        "AWS::EC2::LaunchTemplate",
    }
)
FORBIDDEN_IAM_ACTIONS = frozenset(
    {
        "s3:DeleteObject",
        "s3:DeleteObjectVersion",
        "s3:DeleteBucket",
        "s3:PutBucketPolicy",
        "s3:PutBucketAcl",
        "s3:PutObjectAcl",
        "kms:ScheduleKeyDeletion",
        "kms:DisableKey",
        "kms:PutKeyPolicy",
        "kms:CreateGrant",
        "*",
        "s3:*",
        "kms:*",
    }
)
REQUIRED_OUTPUTS = frozenset(
    {
        "ClientId",
        "BucketName",
        "KmsKeyArn",
        "RoleArn",
        "InstanceProfileName",
        "SecurityGroupId",
        "LaunchTemplateId",
        "ClientsConfigHint",
        "SuggestedSshKey",
        "SuggestedCasesRoot",
        "GpuUser",
    }
)
DELETE_ACTION_RE = re.compile(r"(^|:)Delete", re.IGNORECASE)
WORLD_CIDRS = frozenset({"0.0.0.0/0", "::/0"})


class CfnLoader(yaml.SafeLoader):
    """Load CloudFormation YAML, including short intrinsic tags."""


def _cfn_value(loader: CfnLoader, node: yaml.Node) -> Any:
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_mapping(node, deep=True)


def _ref_constructor(loader: CfnLoader, node: yaml.Node) -> dict[str, Any]:
    return {"Ref": _cfn_value(loader, node)}


def _getatt_constructor(loader: CfnLoader, node: yaml.Node) -> dict[str, Any]:
    value = _cfn_value(loader, node)
    if isinstance(value, str) and "." in value:
        resource, attr = value.split(".", 1)
        value = [resource, attr]
    return {"Fn::GetAtt": value}


def _generic_constructor(loader: CfnLoader, tag_suffix: str, node: yaml.Node) -> dict[str, Any]:
    return {f"Fn::{tag_suffix}": _cfn_value(loader, node)}


CfnLoader.add_constructor("!Ref", _ref_constructor)
CfnLoader.add_constructor("!GetAtt", _getatt_constructor)
CfnLoader.add_multi_constructor("!", _generic_constructor)


def load_template(path: Path = TEMPLATE_PATH) -> dict[str, Any]:
    data = yaml.load(path.read_text(encoding="utf-8"), Loader=CfnLoader)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must be a CloudFormation mapping.")
    return data


def load_example_params(path: Path = PARAMS_PATH) -> dict[str, str]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"{path} must be a CloudFormation parameter list.")
    params: dict[str, str] = {}
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Each example parameter must be an object.")
        key = item.get("ParameterKey")
        value = item.get("ParameterValue")
        if not isinstance(key, str) or not isinstance(value, str):
            raise ValueError("Example parameters need string ParameterKey and ParameterValue.")
        params[key] = value
    return params


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _walk_actions(node: Any) -> list[str]:
    found: list[str] = []
    if isinstance(node, dict):
        if "Action" in node:
            found.extend(str(item) for item in _as_list(node["Action"]))
        for value in node.values():
            found.extend(_walk_actions(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_walk_actions(item))
    return found


def _resources_of_type(
    template: dict[str, Any], resource_type: str
) -> list[tuple[str, dict[str, Any]]]:
    resources = template.get("Resources") or {}
    matched: list[tuple[str, dict[str, Any]]] = []
    for name, body in resources.items():
        if isinstance(body, dict) and body.get("Type") == resource_type:
            matched.append((name, body))
    return matched


def validate_template(
    template: dict[str, Any] | None = None,
    params: dict[str, str] | None = None,
) -> list[str]:
    """Return a list of problems. An empty list means the draft passed."""
    errors: list[str] = []
    template = template if template is not None else load_template()
    params = params if params is not None else load_example_params()

    resources = template.get("Resources")
    if not isinstance(resources, dict) or not resources:
        return ["Template has no Resources."]

    types = {body.get("Type") for body in resources.values() if isinstance(body, dict)}
    missing = sorted(REQUIRED_RESOURCE_TYPES - types)
    if missing:
        errors.append(f"Missing resource types: {', '.join(missing)}")
    forbidden = sorted(types & FORBIDDEN_RESOURCE_TYPES)
    if forbidden:
        errors.append(f"Template must not create: {', '.join(forbidden)}")

    parameters = template.get("Parameters") or {}
    ssh = parameters.get("SshCidr") or {}
    pattern = ssh.get("AllowedPattern")
    if not isinstance(pattern, str):
        errors.append("SshCidr needs an AllowedPattern that rejects 0.0.0.0/0.")
    else:
        compiled = re.compile(pattern)
        if compiled.fullmatch("0.0.0.0/0") or compiled.fullmatch("10.0.0.0/0"):
            errors.append("SshCidr AllowedPattern must reject world-open CIDRs.")
        if not compiled.fullmatch("203.0.113.10/32"):
            errors.append("SshCidr AllowedPattern must accept a documentation /32.")
    if "Default" in ssh:
        errors.append("SshCidr must be required, with no default.")

    client_id = parameters.get("ClientId") or {}
    if client_id.get("AllowedPattern") != "^[a-z][a-z0-9-]{0,31}$":
        errors.append("ClientId must use the neutral vCFD client_id pattern.")

    hop = parameters.get("MetadataHopLimit") or {}
    if hop.get("Default") != 2:
        errors.append("MetadataHopLimit default must be 2 so Docker can use the instance role.")

    for name, body in _resources_of_type(template, "AWS::KMS::Key"):
        props = body.get("Properties") or {}
        if body.get("DeletionPolicy") != "Retain" or body.get("UpdateReplacePolicy") != "Retain":
            errors.append(f"{name} must retain the KMS key on delete and replace.")
        if props.get("EnableKeyRotation") is not True:
            errors.append(f"{name} must enable key rotation.")

    buckets = _resources_of_type(template, "AWS::S3::Bucket")
    if len(buckets) != 1:
        errors.append("Template must define exactly one client bucket.")
    for name, body in buckets:
        props = body.get("Properties") or {}
        if body.get("DeletionPolicy") != "Retain" or body.get("UpdateReplacePolicy") != "Retain":
            errors.append(f"{name} must retain the bucket on delete and replace.")
        public = props.get("PublicAccessBlockConfiguration") or {}
        for flag in (
            "BlockPublicAcls",
            "BlockPublicPolicy",
            "IgnorePublicAcls",
            "RestrictPublicBuckets",
        ):
            if public.get(flag) is not True:
                errors.append(f"{name} must set {flag}.")
        ownership = ((props.get("OwnershipControls") or {}).get("Rules") or [{}])[0]
        if ownership.get("ObjectOwnership") != "BucketOwnerEnforced":
            errors.append(f"{name} must disable ACLs with BucketOwnerEnforced.")
        versioning = (props.get("VersioningConfiguration") or {}).get("Status")
        if versioning != "Enabled":
            errors.append(f"{name} must enable versioning.")
        encryption_cfg = (props.get("BucketEncryption") or {}).get(
            "ServerSideEncryptionConfiguration"
        ) or [{}]
        encryption = encryption_cfg[0]
        default = encryption.get("ServerSideEncryptionByDefault") or {}
        if default.get("SSEAlgorithm") != "aws:kms":
            errors.append(f"{name} must use SSE-KMS default encryption.")
        if "LifecycleConfiguration" in props:
            errors.append(f"{name} must not define a lifecycle or Deep Archive transition.")
        dumped = json.dumps(props)
        if "DEEP_ARCHIVE" in dumped or "DeepArchive" in dumped:
            errors.append(f"{name} must not transition objects to Deep Archive.")

    tls_ok = False
    for _name, body in _resources_of_type(template, "AWS::S3::BucketPolicy"):
        policy = (body.get("Properties") or {}).get("PolicyDocument") or {}
        statements = policy.get("Statement") or []
        for statement in _as_list(statements):
            condition = ((statement.get("Condition") or {}).get("Bool") or {})
            if (
                statement.get("Effect") == "Deny"
                and condition.get("aws:SecureTransport") in (False, "false")
            ):
                tls_ok = True
    if not tls_ok:
        errors.append("Bucket policy must deny requests that do not use TLS.")

    for name, body in _resources_of_type(template, "AWS::IAM::Role"):
        actions = _walk_actions(body)
        for action in actions:
            if action in FORBIDDEN_IAM_ACTIONS or DELETE_ACTION_RE.search(action):
                errors.append(f"{name} must not allow {action}.")
        joined = set(actions)
        needed_actions = (
            "s3:GetObject",
            "s3:PutObject",
            "s3:ListBucket",
            "kms:Decrypt",
            "kms:GenerateDataKey",
        )
        for needed in needed_actions:
            if needed not in joined:
                errors.append(f"{name} is missing {needed}.")

    groups = _resources_of_type(template, "AWS::EC2::SecurityGroup")
    if len(groups) != 1:
        errors.append("Template must define exactly one client security group.")
    for name, body in groups:
        ingress = (body.get("Properties") or {}).get("SecurityGroupIngress") or []
        if len(ingress) != 1:
            errors.append(f"{name} must allow SSH only.")
            continue
        rule = ingress[0]
        ssh_only = (
            rule.get("FromPort") == 22
            and rule.get("ToPort") == 22
            and rule.get("IpProtocol") == "tcp"
        )
        if not ssh_only:
            errors.append(f"{name} ingress must be TCP 22 only.")
        cidr = rule.get("CidrIp")
        if isinstance(cidr, str) and cidr in WORLD_CIDRS:
            errors.append(f"{name} must not allow {cidr}.")
        if cidr != {"Ref": "SshCidr"}:
            errors.append(f"{name} must take SSH CIDR from the SshCidr parameter.")

    templates = _resources_of_type(template, "AWS::EC2::LaunchTemplate")
    if len(templates) != 1:
        errors.append("Template must define exactly one launch template.")
    for name, body in templates:
        data = (body.get("Properties") or {}).get("LaunchTemplateData") or {}
        if data.get("InstanceType") != "g4dn.xlarge":
            errors.append(f"{name} must use g4dn.xlarge.")
        if data.get("ImageId") != {"Ref": "AmiId"}:
            errors.append(f"{name} must take the AMI from AmiId.")
        if data.get("KeyName") != {"Ref": "KeyName"}:
            errors.append(f"{name} must take the SSH key from KeyName.")
        if data.get("DisableApiTermination") is not True:
            errors.append(f"{name} must enable termination protection.")
        metadata = data.get("MetadataOptions") or {}
        if metadata.get("HttpTokens") != "required":
            errors.append(f"{name} must require IMDSv2.")
        if metadata.get("HttpEndpoint") != "enabled":
            errors.append(f"{name} must keep the metadata endpoint enabled.")
        if metadata.get("HttpPutResponseHopLimit") != {"Ref": "MetadataHopLimit"}:
            errors.append(f"{name} hop limit must come from MetadataHopLimit.")
        mappings = data.get("BlockDeviceMappings") or []
        ebs = (mappings[0].get("Ebs") if mappings else {}) or {}
        if ebs.get("VolumeType") != "gp3" or ebs.get("Encrypted") is not True:
            errors.append(f"{name} must use an encrypted gp3 root volume.")

    outputs = template.get("Outputs") or {}
    missing_outputs = sorted(REQUIRED_OUTPUTS - set(outputs))
    if missing_outputs:
        errors.append(f"Missing outputs: {', '.join(missing_outputs)}")

    if params.get("ClientId") != "example-client":
        errors.append("Example parameters must use the dummy ClientId example-client.")
    if params.get("SshCidr") in WORLD_CIDRS:
        errors.append("Example parameters must not use a world-open SSH CIDR.")
    if params.get("SshCidr") != "203.0.113.10/32":
        errors.append("Example SshCidr must be the documentation address 203.0.113.10/32.")
    if "0.0.0.0/0" in json.dumps(params):
        errors.append("Example parameters must not contain 0.0.0.0/0.")

    text = TEMPLATE_PATH.read_text(encoding="utf-8")
    if "AWS::EC2::Instance" in text or "AWS::EC2::EIP" in text:
        errors.append("Template text must not declare an instance or Elastic IP.")
    if re.search(r"AKIA[0-9A-Z]{16}", text):
        errors.append("Template must not contain access keys.")

    return errors


def main() -> int:
    errors = validate_template()
    if errors:
        print("Client isolation template failed offline validation:", file=sys.stderr)
        for item in errors:
            print(f"- {item}", file=sys.stderr)
        return 1
    print("Client isolation template passed offline validation. No AWS calls were made.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
