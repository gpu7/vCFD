"""Coarse-mesh gates and a portable project MCP config. No Docker."""

from pathlib import Path

from vcfd.analytics.poiseuille import validation_gate_failures

REPO = Path(__file__).resolve().parents[1]
TOLERANCES = {
    "centerline_velocity_rel_error_max": 0.01,
    "pressure_drop_rel_error_max": 0.25,
}


def test_gates_pass_under_the_recorded_limits():
    assert (
        validation_gate_failures(
            u_max_rel_error=0.00391,
            delta_p_rel_error=0.195469946875,
            tolerances=TOLERANCES,
            validating=True,
        )
        == []
    )


def test_velocity_error_at_the_limit_fails():
    reasons = validation_gate_failures(
        u_max_rel_error=0.01,
        delta_p_rel_error=0.19,
        tolerances=TOLERANCES,
        validating=True,
    )
    assert len(reasons) == 1
    assert "centerline velocity" in reasons[0]


def test_pressure_drop_error_above_the_limit_fails():
    reasons = validation_gate_failures(
        u_max_rel_error=0.00391,
        delta_p_rel_error=0.25,
        tolerances=TOLERANCES,
        validating=True,
    )
    assert len(reasons) == 1
    assert "pressure-drop" in reasons[0]


def test_mock_comparison_fails_even_when_the_errors_are_small():
    reasons = validation_gate_failures(
        u_max_rel_error=0.0,
        delta_p_rel_error=0.0,
        tolerances=TOLERANCES,
        validating=False,
    )
    assert any("non-validating" in reason for reason in reasons)


def test_project_mcp_config_has_no_home_path():
    text = (REPO / ".grok" / "config.toml").read_text()
    assert "/Users/" not in text
    assert "${VCFD_ROOT:-.}" in text
