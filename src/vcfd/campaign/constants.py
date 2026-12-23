"""Approved campaign guardrails and host pricing."""

from __future__ import annotations

IMAGE = "vcfd-openfoam-cuda:v2506"
HOST_NAME = "openfoam-gpu"
INSTANCE_TYPE = "g4dn.xlarge"
INSTANCE_ID = "i-0747d14f4bef95206"
GPU_NAME = "Tesla T4"
VCPU_COUNT = 4

# Linux on-demand, us-east-1. Recorded 2026-12-23. Approximate, not a bill.
HOURLY_USD = 0.526
PRICE_AS_OF = "2026-12-23"
PRICE_REGION = "us-east-1"
PRICE_NOTE = (
    "g4dn.xlarge Linux on-demand in us-east-1, recorded 2026-12-23. "
    "Approximate list price, not a bill."
)

MAX_RUNTIME_SEC = 1200
TARGET_SOLVE_SEC = 600
ITERATION_CAP = 2000
CAMPAIGN_BUDGET_SEC = 7200
MIN_REPEATS = 3
RESIDUAL_RISE_FACTOR = 100.0
CONTINUITY_BLOWUP = 1.0
PARALLEL_RANKS = 4

MODES = ("cpu-serial", "cpu-parallel", "cpu-gpu")
HEADLINE_CPU_MODE = "cpu-parallel"
SERIAL_CPU_MODE = "cpu-serial"
GPU_MODE = "cpu-gpu"

PETSC_OPTIONS_DEFAULT = "-use_gpu_aware_mpi 0"

OPENFOAM_SOURCE = (
    "if [ -f /openfoam/bash.rc ]; then . /openfoam/bash.rc; "
    "elif [ -f /usr/lib/openfoam/openfoam2506/etc/bashrc ]; then "
    ". /usr/lib/openfoam/openfoam2506/etc/bashrc; "
    "elif [ -f /opt/vcfd-openfoam/etc/bashrc ]; then "
    ". /opt/vcfd-openfoam/etc/bashrc; fi; set -e; "
)
