"""Offline parser for gpu_verification.json. No GPU and no docker."""

from __future__ import annotations

import json
from pathlib import Path

from vcfd.gpu_verify import (
    CPU_BASELINE,
    build_report,
    main,
    offload_confirmed,
)

UTIL = """timestamp, utilization.gpu [%], utilization.memory [%], memory.used [MiB]
2026/12/21 12:00:01.000, 4 %, 1 %, 200 MiB
2026/12/21 12:00:02.000, 87 %, 40 %, 4096 MiB
2026/12/21 12:00:03.000, 12 %, 10 %, 1500 MiB
"""

APPS = """pid, process_name, used_gpu_memory [MiB]
4321, simpleFoam, 800 MiB
4321, simpleFoam, 4096 MiB
5000, nvidia-smi, 12 MiB
"""

BEFORE = """NVIDIA-SMI 580.196.07
Driver Version: 580.196.07    CUDA Version: 12.4
| Tesla T4                          On  |
# name, driver_version, memory.total
Tesla T4, 580.196.07, 15360 MiB
"""

# Live simpleFoam logs do not print MatType aijcusparse.
PETSC_LOG = """
Initializing PETSc
Time = 1
PETSc:  Solving for p, Initial residual = 0.2, Final residual = 0.01
PETSc:  Solving for Ux, Initial residual = 0.2, Final residual = 0.01
SIMPLE solution converged in 126 iterations
End
"""

ABORTED_GPU_LOG = """
Initializing PETSc
MatType aijcusparse
vec_type cuda
Time = 1
PETSc ERROR: This program was not compiled for SM 75
cudaErrorInvalidDevice: invalid device ordinal
FOAM aborting
"""

PETSC_METHOD_LOG = """
Initializing PETSc
Time = 1
PETSc-cg:  Solving for p, Initial residual = 1, Final residual = 0.01
PETSc-bicg:  Solving for Ux, Initial residual = 0.2, Final residual = 0.01
SIMPLE solution converged in 126 iterations
End
"""

ABORTED_METHOD_LOG = """
Initializing PETSc
MatType aijcusparse
Time = 1
PETSc-cg:  Solving for p, Initial residual = 1, Final residual = 12.685554
PETSc ERROR: FPE
FOAM aborting
"""

FALLBACK_LOG = """
PETSc options
mat_type aijcusparse
vec_type cuda
GAMG:  Solving for p, Initial residual = 0.2, Final residual = 0.1
PBiCG:  Solving for U, Initial residual = 0.2, Final residual = 0.1
"""


def test_offload_true_for_petsc_cuda_log() -> None:
    assert "aijcusparse" not in PETSC_LOG
    assert "aijcusparse" not in PETSC_METHOD_LOG
    assert offload_confirmed(PETSC_LOG, APPS) is True
    assert offload_confirmed(PETSC_METHOD_LOG, APPS) is True
    assert offload_confirmed(PETSC_METHOD_LOG) is False
    assert offload_confirmed(ABORTED_GPU_LOG, APPS) is False
    assert offload_confirmed(ABORTED_METHOD_LOG, APPS) is False
    dictionary_only = "Initializing PETSc\nEnd\n"
    assert offload_confirmed(dictionary_only, APPS) is False
    zero_memory = "pid, process_name, used_gpu_memory [MiB]\n1, simpleFoam, 0 MiB\n"
    assert offload_confirmed(PETSC_METHOD_LOG, zero_memory) is False


def test_offload_false_when_gamg_or_pbicg_runs() -> None:
    assert offload_confirmed(FALLBACK_LOG, APPS) is False
    assert offload_confirmed("GAMG: Solving for p\n", APPS) is False
    assert offload_confirmed("smoothSolver: Solving for U\npetsc\n", APPS) is False


def test_report_peaks_pids_and_baseline() -> None:
    report = build_report(
        log_text=PETSC_LOG,
        util_text=UTIL,
        apps_text=APPS,
        before_text=BEFORE,
        wall_time_sec=18.5,
        solver="simpleFoam",
    )
    assert report["peak_gpu_utilization_pct"] == 87
    assert report["peak_vram_mib"] == 4096
    assert report["compute_pids"] == [4321, 5000]
    assert report["offload_confirmed"] is True
    assert report["wall_time_sec"] == 18.5
    assert report["solver"] == "simpleFoam"
    assert report["gpu"]["name"] == "Tesla T4"
    assert report["gpu"]["driver"] == "580.196.07"
    assert report["gpu"]["cuda_version"] == "12.4"
    assert report["gpu"]["memory_total"] == "15360 MiB"
    assert report["cpu_baseline"]["iterations"] == CPU_BASELINE["iterations"] == 126
    assert report["cpu_baseline"]["centerline_m_s"] == 1.97272


def test_cli_writes_json(tmp_path: Path) -> None:
    log = tmp_path / "log.simpleFoam"
    util = tmp_path / "nvidia-smi-during-solve.csv"
    apps = tmp_path / "nvidia-smi-apps.csv"
    before = tmp_path / "nvidia-smi-before.txt"
    out = tmp_path / "gpu_verification.json"
    log.write_text(FALLBACK_LOG, encoding="utf-8")
    util.write_text(UTIL, encoding="utf-8")
    apps.write_text(APPS, encoding="utf-8")
    before.write_text(BEFORE, encoding="utf-8")
    code = main(
        [
            "--log",
            str(log),
            "--util",
            str(util),
            "--apps",
            str(apps),
            "--before",
            str(before),
            "--out",
            str(out),
            "--wall-time",
            "9",
            "--solver",
            "simpleFoam",
        ]
    )
    assert code == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["offload_confirmed"] is False
    assert data["peak_gpu_utilization_pct"] == 87.0
    assert data["cpu_baseline"]["centerline_m_s"] == 1.97272
