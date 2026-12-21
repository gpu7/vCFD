"""Stage a case for a separate Nvidia GPU worker. This module does not call RunInstances."""

from __future__ import annotations

import argparse
import json
import re
import secrets
import shutil
import sys
import tarfile
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from vcfd.mcp_server.case_spec import resolve_solver_name
from vcfd.mcp_server.paths import validate_case_name

VOICE_AMI_ID = "ami-0e0b252141e2c2dbf"
STOCK_CPU_IMAGE = "opencfd/openfoam-default:2506"
CUDA_PROBE_IMAGE = "nvidia/cuda:12.4.1-base-ubuntu22.04"
PRICE_AS_OF = "2026-12-04"
PRICE_REGION = "us-east-1"
DEFAULT_INSTANCE_TYPE = "g6.xlarge"
HOUR_WARN = 8
MIN_RUNTIME_SEC = 60
MAX_RUNTIME_SEC = 86400
# Linux on-demand, us-east-1. Approximate. Not a bill.
HOURLY_USD: dict[str, str] = {
    "g6.xlarge": "0.8048",
    "g6.2xlarge": "0.9776",
    "g5.xlarge": "1.006",
    "g5.2xlarge": "1.212",
}
STATUSES = ("staged", "launching", "running", "finished", "failed")
SOLVER_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,31}$")
_PLACEHOLDER = re.compile(r"__([A-Z0-9_]+)__")


def estimate_cost(instance_type: str, expected_hours: float) -> dict[str, Any]:
    """Approximate on-demand cost for an allow-listed GPU instance."""
    if instance_type not in HOURLY_USD:
        allowed = ", ".join(sorted(HOURLY_USD))
        raise ValueError(
            f"Instance type '{instance_type}' is not a GPU worker type. Use one of: {allowed}."
        )
    hours = _positive_hours(expected_hours)
    hourly = Decimal(HOURLY_USD[instance_type])
    total = (hourly * hours).quantize(Decimal("0.0001"))
    warnings: list[str] = []
    if hours > HOUR_WARN:
        warnings.append(
            f"Expected hours {hours} is above {HOUR_WARN}. "
            "Confirm the budget before launch-gpu.sh --confirm."
        )
    return {
        "instance_type": instance_type,
        "hourly_usd": float(hourly),
        "expected_hours": float(hours),
        "estimated_usd": float(total),
        "region": PRICE_REGION,
        "as_of": PRICE_AS_OF,
        "note": "Approximate Linux on-demand price. Not a bill.",
        "warnings": warnings,
    }


def max_runtime_sec(expected_hours: float) -> int:
    """Wall-clock cap for one ephemeral GPU worker, clamped to 60..86400."""
    hours = _positive_hours(expected_hours)
    seconds = int(hours * Decimal(3600))
    if seconds < MIN_RUNTIME_SEC:
        return MIN_RUNTIME_SEC
    if seconds > MAX_RUNTIME_SEC:
        return MAX_RUNTIME_SEC
    return seconds


def run_prefix(project: str, client: str, case_name: str, run_id: str) -> str:
    """S3 key prefix for one worker run. Separate from the paraview/ prefix."""
    parts = {
        "project": validate_case_name(project),
        "client": validate_case_name(client),
        "case": validate_case_name(case_name),
        "run_id": validate_case_name(run_id),
    }
    return (
        f"projects/{parts['project']}/clients/{parts['client']}"
        f"/cases/{parts['case']}/runs/{parts['run_id']}"
    )


def run_keys(prefix: str) -> dict[str, str]:
    return {
        "manifest": f"{prefix}/manifest.json",
        "case": f"{prefix}/case.tar.gz",
        "status": f"{prefix}/status.json",
        "log": f"{prefix}/worker.log",
        "results": f"{prefix}/results.tar.gz",
    }


def new_run_id() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{secrets.token_hex(3)}"


def enable_restart(case_dir: Path) -> dict[str, Any]:
    """Keep written time directories and continue from the latest one when present.

    The initial `0/` directory is not treated as a result. Committed templates are
    not modified; call this on a copy.
    """
    path = case_dir / "system" / "controlDict"
    text = path.read_text(encoding="utf-8")
    updated, count = re.subn(r"(purgeWrite\s+)\d+", r"\g<1>0", text, count=1)
    if count != 1:
        raise ValueError("controlDict is missing purgeWrite.")
    times = result_times(case_dir)
    start_from = "startTime"
    if times:
        updated, count = re.subn(
            r"(startFrom\s+)\w+",
            r"\g<1>latestTime",
            updated,
            count=1,
        )
        if count != 1:
            raise ValueError("controlDict is missing startFrom.")
        start_from = "latestTime"
    path.write_text(updated, encoding="utf-8")
    return {"purge_write": 0, "start_from": start_from, "result_times": times}


def result_times(case_dir: Path) -> list[str]:
    found: list[str] = []
    if not case_dir.is_dir():
        return found
    for child in case_dir.iterdir():
        if not child.is_dir():
            continue
        try:
            value = float(child.name)
        except ValueError:
            continue
        if value > 0:
            found.append(child.name)
    return sorted(found, key=float)


def pack_case(case_dir: Path, dest: Path) -> Path:
    """Tar the case. Skip reconstructed parallel dirs named processor*."""
    case_dir = case_dir.resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(dest, "w:gz") as tar:
        for path in sorted(case_dir.rglob("*")):
            rel = path.relative_to(case_dir)
            if _skips(rel):
                continue
            tar.add(path, arcname=str(Path(case_dir.name) / rel), recursive=False)
    return dest


def unpack_case(archive: Path, dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar.getmembers():
            parts = Path(member.name).parts
            if member.name.startswith("/") or ".." in parts or _skips(Path(member.name)):
                raise ValueError(f"Unsafe path in case archive: {member.name}")
        tar.extractall(dest_dir, filter="data")
    kids = [path for path in dest_dir.iterdir() if path.is_dir()]
    if len(kids) != 1:
        raise ValueError("Case archive must contain one case directory.")
    return kids[0]


def stage_case(
    case_dir: Path,
    record_root: Path,
    *,
    project: str = "default",
    client: str = "default",
    instance_type: str = DEFAULT_INSTANCE_TYPE,
    expected_hours: float = 1.0,
    checkpoint: bool = False,
    gpu_image: str | None = None,
    bucket: str | None = None,
    region: str | None = None,
    run_id: str | None = None,
    solver: str | None = None,
) -> dict[str, Any]:
    """Copy the case, optionally enable restart, and write a local run record.

    Does not upload and does not launch an instance.
    """
    case_dir = case_dir.resolve()
    if not case_dir.is_dir():
        raise FileNotFoundError(f"Case directory not found: {case_dir}")
    case_name = validate_case_name(case_dir.name)
    run_id = validate_case_name(run_id or new_run_id())
    meta = _read_meta(case_dir)
    meta_solver = str(meta["solver"]) if meta.get("solver") else None
    solver_name = resolve_solver_name(
        case_dir,
        explicit=solver,
        meta_solver=meta_solver,
    )
    if not SOLVER_RE.match(solver_name):
        raise ValueError(f"Solver name '{solver_name}' is not allowed.")
    image = (gpu_image or "").strip() or None
    cost = estimate_cost(instance_type, expected_hours)
    bucket_name = (bucket or "").strip() or None
    prefix = run_prefix(project, client, case_name, run_id) if bucket_name else None
    record = record_root / run_id
    if record.exists():
        raise FileExistsError(f"GPU run record '{run_id}' already exists.")
    work = record / "work" / case_name
    work.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(case_dir, work, ignore=shutil.ignore_patterns("processor*"))
    restart = enable_restart(work) if checkpoint else None
    pack_case(work, record / "case.tar.gz")
    shutil.rmtree(record / "work")
    manifest: dict[str, Any] = {
        "run_id": run_id,
        "status": "staged",
        "case_name": case_name,
        "template": meta.get("template"),
        "solver": solver_name,
        "parameters": meta.get("parameters") or {},
        "project": validate_case_name(project),
        "client": validate_case_name(client),
        "instance_type": instance_type,
        "expected_hours": cost["expected_hours"],
        "max_runtime_sec": max_runtime_sec(expected_hours),
        "cost": cost,
        "gpu_image": image,
        "checkpoint": checkpoint,
        "restart": restart,
        "region": region or PRICE_REGION,
        "s3_bucket": bucket_name,
        "s3_prefix": prefix,
        "keys": run_keys(prefix) if prefix else None,
        "voice_ami": VOICE_AMI_ID,
        "stock_cpu_image": STOCK_CPU_IMAGE,
        "cuda_probe_image": CUDA_PROBE_IMAGE,
        "instance_started": False,
    }
    _write_json(record / "manifest.json", manifest)
    _write_json(
        record / "status.json",
        {
            "run_id": run_id,
            "status": "staged",
            "message": "Waiting for launch-gpu.sh --confirm. No instance was started.",
            "instance_started": False,
        },
    )
    return manifest


def summary_for(manifest: dict[str, Any]) -> str:
    """Speakable staging result. States that no instance was started."""
    cost = manifest["cost"]
    hours = cost["expected_hours"]
    hour_word = "hour" if hours == 1 else "hours"
    text = (
        f"Staged GPU run {manifest['run_id']} for case '{manifest['case_name']}'. "
        f"Instance {manifest['instance_type']} at about {cost['hourly_usd']:.4f} dollars per hour, "
        f"about {cost['estimated_usd']:.4f} dollars for {hours:g} {hour_word}. "
        "This is an approximate on-demand price, not a bill. "
        "No instance was started. The voice host stays on the CPU image. "
        f"The worker stops itself after {manifest['max_runtime_sec']} seconds."
    )
    if not manifest.get("gpu_image"):
        text += (
            " VCFD_OPENFOAM_GPU_IMAGE is empty, so the worker checks nvidia-smi and stops "
            f"before the solver. {STOCK_CPU_IMAGE} has no CUDA."
        )
    if manifest.get("s3_bucket") and manifest.get("s3_prefix"):
        text += f" S3 prefix s3://{manifest['s3_bucket']}/{manifest['s3_prefix']}."
    else:
        text += " No S3 bucket is set, so a worker cannot pull this case yet."
    text += f" Start the worker with: {launch_command(manifest)}"
    warnings = list(cost.get("warnings") or [])
    if warnings:
        text += " " + " ".join(warnings)
    return text


def launch_command(manifest: dict[str, Any]) -> str:
    command = (
        "./deploy/aws/gpu/launch-gpu.sh"
        f" --run-id {manifest['run_id']}"
        f" --instance-type {manifest['instance_type']}"
        " --confirm"
    )
    if manifest.get("s3_bucket") and manifest.get("s3_prefix"):
        command += f" --s3-uri s3://{manifest['s3_bucket']}/{manifest['s3_prefix']}"
    else:
        command += f" --case-name {manifest['case_name']}"
    return command


def status_for_run(
    record_root: Path,
    run_id: str,
    *,
    bucket: str | None = None,
    region: str | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Local status, replaced by S3 when the staged manifest names that bucket."""
    status = load_local_status(record_root, run_id)
    warnings: list[str] = []
    if not bucket:
        return status, warnings
    manifest_path = record_root / validate_case_name(run_id) / "manifest.json"
    if not manifest_path.is_file():
        return status, warnings
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("s3_bucket") != bucket:
        return status, warnings
    key = (manifest.get("keys") or {}).get("status")
    if not key:
        return status, warnings
    try:
        status = fetch_remote_status(bucket, key, region or manifest.get("region"))
    except (RuntimeError, ValueError) as exc:
        warnings.append(str(exc))
    return status, warnings


def load_local_status(record_root: Path, run_id: str) -> dict[str, Any]:
    run_id = validate_case_name(run_id)
    record = record_root / run_id
    status_path = record / "status.json"
    manifest_path = record / "manifest.json"
    if status_path.is_file():
        data = json.loads(status_path.read_text(encoding="utf-8"))
    elif manifest_path.is_file():
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        raise FileNotFoundError(f"GPU run '{run_id}' was not found.")
    if not isinstance(data, dict):
        raise ValueError(f"GPU run '{run_id}' status is not a JSON object.")
    return data


def render_user_data(template: str, values: dict[str, str]) -> str:
    """Fill __PLACEHOLDERS__ in the worker user-data script."""

    def repl(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            raise ValueError(f"user-data placeholder {key} has no value.")
        value = values[key]
        if any(char in value for char in "\n\r\x00\"'`$\\"):
            raise ValueError(f"{key} must be a single line without shell metacharacters.")
        return value

    rendered = _PLACEHOLDER.sub(repl, template)
    leftover = _PLACEHOLDER.search(rendered)
    if leftover:
        raise ValueError(f"user-data still has placeholder {leftover.group(0)}.")
    return rendered


def upload_run(record_dir: Path, *, bucket: str, region: str | None) -> None:
    """Upload the staged manifest, case archive, and status. Used by the MCP tool."""
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError

    manifest = json.loads((record_dir / "manifest.json").read_text(encoding="utf-8"))
    keys = manifest.get("keys") or {}
    mapping = {
        "manifest.json": keys.get("manifest"),
        "case.tar.gz": keys.get("case"),
        "status.json": keys.get("status"),
    }
    if not all(mapping.values()):
        raise ValueError("Staged run has no S3 keys.")
    session_kwargs: dict[str, Any] = {}
    if region:
        session_kwargs["region_name"] = region
    client = boto3.session.Session(**session_kwargs).client("s3")
    try:
        for name, key in mapping.items():
            client.upload_file(str(record_dir / name), bucket, key)
    except (BotoCoreError, ClientError) as exc:
        raise RuntimeError(f"S3 upload failed: {exc}") from exc


def fetch_remote_status(bucket: str, key: str, region: str | None) -> dict[str, Any]:
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError

    session_kwargs: dict[str, Any] = {}
    if region:
        session_kwargs["region_name"] = region
    client = boto3.session.Session(**session_kwargs).client("s3")
    try:
        body = client.get_object(Bucket=bucket, Key=key)["Body"].read()
    except (BotoCoreError, ClientError) as exc:
        raise RuntimeError(f"S3 status read failed: {exc}") from exc
    data = json.loads(body.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("S3 status is not a JSON object.")
    return data


def _positive_hours(value: float) -> Decimal:
    try:
        hours = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("expected_hours must be a positive number.") from exc
    if not hours.is_finite() or hours <= 0:
        raise ValueError("expected_hours must be a positive number.")
    return hours


def _read_meta(case_dir: Path) -> dict[str, Any]:
    path = case_dir / "vcfd.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _skips(rel: Path) -> bool:
    return any(part.startswith("processor") for part in rel.parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage or price a vCFD GPU worker run.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    estimate = sub.add_parser("estimate")
    estimate.add_argument("--instance-type", default=DEFAULT_INSTANCE_TYPE)
    estimate.add_argument("--hours", type=float, default=1.0)

    stage = sub.add_parser("stage")
    stage.add_argument("--case-dir", type=Path, required=True)
    stage.add_argument("--record-root", type=Path, required=True)
    stage.add_argument("--project", default="default")
    stage.add_argument("--client", default="default")
    stage.add_argument("--instance-type", default=DEFAULT_INSTANCE_TYPE)
    stage.add_argument("--hours", type=float, default=1.0)
    stage.add_argument("--checkpoint", action="store_true")
    stage.add_argument("--gpu-image", default="")
    stage.add_argument("--bucket", default="")
    stage.add_argument("--region", default=PRICE_REGION)
    stage.add_argument("--run-id", default="")
    stage.add_argument("--solver", default="")

    restart = sub.add_parser("enable-restart")
    restart.add_argument("--case-dir", type=Path, required=True)

    args = parser.parse_args(argv)
    try:
        if args.cmd == "estimate":
            print(json.dumps(estimate_cost(args.instance_type, args.hours)))
            return 0
        if args.cmd == "enable-restart":
            print(json.dumps(enable_restart(args.case_dir)))
            return 0
        manifest = stage_case(
            args.case_dir,
            args.record_root,
            project=args.project,
            client=args.client,
            instance_type=args.instance_type,
            expected_hours=args.hours,
            checkpoint=args.checkpoint,
            gpu_image=args.gpu_image,
            bucket=args.bucket,
            region=args.region,
            run_id=args.run_id or None,
            solver=args.solver or None,
        )
    except (FileExistsError, FileNotFoundError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "run_id": manifest["run_id"],
                "s3_prefix": manifest["s3_prefix"],
                "s3_bucket": manifest["s3_bucket"],
                "record_dir": str(args.record_root / manifest["run_id"]),
                "solver": manifest["solver"],
                "summary": summary_for(manifest),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
