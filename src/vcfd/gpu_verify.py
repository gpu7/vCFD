"""Parse nvidia-smi samples and a solver log into gpu_verification.json.

Runnable as ``python3 src/vcfd/gpu_verify.py`` on a worker that has not
installed the package, and importable as ``vcfd.gpu_verify`` in pytest.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

CPU_BASELINE: dict[str, Any] = {
    "iterations": 126,
    "centerline_m_s": 1.97272,
    "note": (
        "Mac Docker CPU simpleFoam on the 3D pipe. "
        "The smoke case stops at endTime 20 and is not expected to reach "
        "126 iterations. This baseline is a reference, not a pass/fail gate."
    ),
}

_UTIL = re.compile(
    r"^\s*(?P<ts>[^,]+),\s*(?P<gpu>[-0-9.]+)\s*%?\s*,"
    r"\s*(?P<memu>[-0-9.]+)\s*%?\s*,\s*(?P<mem>[-0-9.]+)\s*(?:MiB)?\s*$"
)
_APP = re.compile(r"^\s*(?P<pid>\d+)\s*,\s*(?P<name>[^,]*?)\s*,\s*(?P<mem>[-0-9.]+)")
_FALLBACK_P = re.compile(r"GAMG:\s+Solving for p\b")
_FALLBACK_U = re.compile(r"PBiCG:\s+Solving for U\b")
_PETSC = re.compile(r"petsc", re.IGNORECASE)
_SOLVER_APP = re.compile(r"simplefoam", re.IGNORECASE)
_ABORT = re.compile(
    r"PETSc ERROR|FOAM FATAL|cudaError|FOAM aborting|This program was not compiled",
    re.IGNORECASE,
)
# petsc4Foam prints either "PETSc: Solving for p" or the method form
# "PETSc-cg: Solving for p" / "PETSc-bicg: Solving for Ux".
_PETSC_SOLVE = re.compile(
    r"PETSc(?:-[A-Za-z0-9_]+)?:\s+Solving for",
    re.IGNORECASE,
)
_CUDA_VER = re.compile(r"CUDA Version:\s*([0-9.]+)")
_DRIVER = re.compile(r"Driver Version:\s*([0-9.]+)")
_GPU_ROW = re.compile(
    r"\|\s*((?:Tesla|NVIDIA|Quadro|GeForce)\s+[^|]{1,40}?)\s+(?:On|Off)\s+\|"
)


def parse_util_csv(text: str) -> dict[str, float | None]:
    """Peak GPU utilization percent and peak used memory in MiB."""
    peak_util: float | None = None
    peak_mem: float | None = None
    for line in text.splitlines():
        lowered = line.lower()
        if "utilization" in lowered and "timestamp" in lowered:
            continue
        match = _UTIL.match(line)
        if not match:
            continue
        util = float(match.group("gpu"))
        mem = float(match.group("mem"))
        peak_util = util if peak_util is None else max(peak_util, util)
        peak_mem = mem if peak_mem is None else max(peak_mem, mem)
    return {"peak_gpu_utilization_pct": peak_util, "peak_vram_mib": peak_mem}


def parse_apps_csv(text: str) -> list[dict[str, Any]]:
    """Unique compute PIDs. Memory is the highest sample for that PID."""
    seen: dict[int, dict[str, Any]] = {}
    for line in text.splitlines():
        if line.lower().startswith("pid"):
            continue
        match = _APP.match(line)
        if not match:
            continue
        pid = int(match.group("pid"))
        mem = float(match.group("mem"))
        name = match.group("name").strip()
        prev = seen.get(pid)
        if prev is None or mem > float(prev["used_memory_mib"]):
            seen[pid] = {
                "pid": pid,
                "process_name": name,
                "used_memory_mib": mem,
            }
    return [seen[pid] for pid in sorted(seen)]


def solver_used_gpu(apps_text: str) -> bool:
    """True when nvidia-smi listed simpleFoam with nonzero GPU memory."""
    for row in parse_apps_csv(apps_text):
        name = str(row.get("process_name") or "")
        memory = float(row.get("used_memory_mib") or 0.0)
        if _SOLVER_APP.search(name) and memory > 0:
            return True
    return False


def offload_confirmed(log: str, apps_text: str = "") -> bool:
    """True when a GPU solve actually ran on the PETSc CUDA path.

    Fallback is only ``GAMG: Solving for p`` or ``PBiCG: Solving for U``.
    A live simpleFoam log does not print the CUDA matrix type, so GPU use
    is taken from nvidia-smi: simpleFoam must appear as a compute process
    with nonzero GPU memory. The log must also show a PETSc linear solve,
    with or without the KSP method in the label. An aborted or fatal solve
    is not confirmed.
    """
    if _FALLBACK_P.search(log) or _FALLBACK_U.search(log):
        return False
    if _ABORT.search(log):
        return False
    if not _PETSC.search(log) or not _PETSC_SOLVE.search(log):
        return False
    return solver_used_gpu(apps_text)


def parse_nvidia_smi_before(text: str) -> dict[str, str | None]:
    """Name, driver, CUDA version, and total memory from a pre-solve dump."""
    name: str | None = None
    driver: str | None = None
    memory: str | None = None
    for line in text.splitlines():
        if line.startswith("#") or "utilization" in line.lower():
            continue
        parts = [part.strip() for part in line.split(",")]
        if len(parts) >= 3 and parts[2].endswith("MiB") and " " not in parts[1]:
            name, driver, memory = parts[0], parts[1], parts[2]
            break
    if name is None:
        row = _GPU_ROW.search(text)
        if row:
            name = " ".join(row.group(1).split())
    if driver is None:
        found = _DRIVER.search(text)
        driver = found.group(1) if found else None
    cuda = _CUDA_VER.search(text)
    return {
        "name": name,
        "driver": driver,
        "cuda_version": cuda.group(1) if cuda else None,
        "memory_total": memory,
    }


def build_report(
    *,
    log_text: str,
    util_text: str,
    apps_text: str,
    before_text: str,
    wall_time_sec: float | None,
    solver: str | None,
) -> dict[str, Any]:
    util = parse_util_csv(util_text)
    apps = parse_apps_csv(apps_text)
    return {
        "peak_gpu_utilization_pct": util["peak_gpu_utilization_pct"],
        "peak_vram_mib": util["peak_vram_mib"],
        "compute_pids": [row["pid"] for row in apps],
        "compute_apps": apps,
        "offload_confirmed": offload_confirmed(log_text, apps_text),
        "wall_time_sec": wall_time_sec,
        "solver": solver,
        "gpu": parse_nvidia_smi_before(before_text),
        "cpu_baseline": CPU_BASELINE,
    }


def _read(path: str | None) -> str:
    if not path:
        return ""
    file = Path(path)
    if not file.is_file():
        return ""
    return file.read_text(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write gpu_verification.json.")
    parser.add_argument("--log", default="")
    parser.add_argument("--util", default="")
    parser.add_argument("--apps", default="")
    parser.add_argument("--before", default="")
    parser.add_argument("--out", required=True)
    parser.add_argument("--wall-time", type=float, default=None)
    parser.add_argument("--solver", default="")
    args = parser.parse_args(argv)
    report = build_report(
        log_text=_read(args.log),
        util_text=_read(args.util),
        apps_text=_read(args.apps),
        before_text=_read(args.before),
        wall_time_sec=args.wall_time,
        solver=args.solver or None,
    )
    dest = Path(args.out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"offload_confirmed": report["offload_confirmed"], "out": str(dest)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
