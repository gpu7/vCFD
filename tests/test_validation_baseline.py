"""The recorded Hagen–Poiseuille baseline matches its measurements and gates."""

import json
import math
from pathlib import Path

RECORD = Path(__file__).resolve().parent / "validation_data.json"


def _close(stored: float, measured: float) -> bool:
    return math.isclose(stored, measured, rel_tol=0.0, abs_tol=1e-12)


def test_hagen_poiseuille_baseline_matches_measurements():
    data = json.loads(RECORD.read_text())

    center = data["centerline_velocity"]
    center_rel = abs(center["numerical_m_s"] - center["analytical_m_s"]) / abs(
        center["analytical_m_s"]
    )
    assert _close(center["rel_error"], center_rel)
    velocity_limit = data["tolerances"]["centerline_velocity_rel_error_max"]
    assert center_rel < velocity_limit

    drop = data["pressure_drop"]
    drop_rel = abs(drop["numerical_pa"] - drop["analytical_pa"]) / abs(drop["analytical_pa"])
    assert _close(drop["rel_error"], drop_rel)
    pressure_limit = data["tolerances"]["pressure_drop_rel_error_max"]
    assert drop_rel < pressure_limit

    assert data["reynolds_number"] == 100.0
    assert data["mesh"]["n_axial"] == 50
    assert data["mesh"]["n_radial"] == 20
    assert data["mesh"]["description"] == "50 axial × 20 radial"
    assert data["max_profile_rel_error"] == 0.0712495
    assert data["passed"] is True
