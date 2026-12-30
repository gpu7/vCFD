"""OpenFOAM sets .xy column order: scalars before vectors."""

from __future__ import annotations

from pathlib import Path

from vcfd.mcp_server.sets_xy import axial_velocity, max_axial_velocity, parse_sets_xy

AXIS_P_U = """\
0 \t3.754059 \t1 \t0 \t0
0.1 \t3.7207053 \t1.0350413 \t-2.4954336e-16 \t-1.8174619e-17
8.9 \t0.36159963 \t1.9822453 \t-4.7181103e-12 \t2.1146963e-13
10 \t6.4210853e-15 \t1.9835694 \t3.8434562e-12 \t3.1552994e-12
"""

RADIAL_P_U = """\
0.0 \t0.36159963 \t1.9822453 \t-4.7181103e-12 \t2.1146963e-13
0.1 \t0.36000000 \t1.9000000 \t0 \t0
0.5 \t0.35000000 \t0.0000000 \t0 \t0
"""


def test_axis_p_u_reads_ux_not_pressure(tmp_path: Path) -> None:
    path = tmp_path / "axis_p_U.xy"
    path.write_text(AXIS_P_U, encoding="utf-8")
    rows = parse_sets_xy(path)
    assert rows[0]["p"] == 3.754059
    assert axial_velocity(rows[0]) == 1.0
    developed = max_axial_velocity(rows, x_min=7.0, x_max=9.0)
    assert developed is not None
    umax, x_at = developed
    assert abs(umax - 1.9822453) < 1e-9
    assert abs(x_at - 8.9) < 1e-9
    assert umax != 3.754059
    assert axial_velocity(rows[0]) != rows[0]["p"]
    assert axial_velocity(rows[2]) != rows[2]["p"]


def test_radial_p_u_reads_ux_not_pressure(tmp_path: Path) -> None:
    path = tmp_path / "radial8_p_U.xy"
    path.write_text(RADIAL_P_U, encoding="utf-8")
    rows = parse_sets_xy(path)
    assert rows[0]["p"] == 0.36159963
    assert abs(axial_velocity(rows[0]) - 1.9822453) < 1e-9
    peak = max_axial_velocity(rows)
    assert peak is not None
    assert abs(peak[0] - 1.9822453) < 1e-9
    assert peak[0] != rows[0]["p"]


def test_axis_u_and_axis_u_p_filenames(tmp_path: Path) -> None:
    only_u = tmp_path / "axis_U.xy"
    only_u.write_text("# x Ux Uy Uz\n7 1.99 0 0\n8 2.0 0 0\n9 1.98 0 0\n", encoding="utf-8")
    rows = parse_sets_xy(only_u)
    peak = max_axial_velocity(rows, x_min=7.0, x_max=9.0)
    assert peak is not None
    assert peak[0] == 2.0

    named_u_then_p = tmp_path / "axis_U_p.xy"
    named_u_then_p.write_text(AXIS_P_U, encoding="utf-8")
    mixed = parse_sets_xy(named_u_then_p)
    assert mixed[0]["p"] == 3.754059
    assert axial_velocity(mixed[0]) == 1.0
    windowed = max_axial_velocity(mixed, x_min=7.0, x_max=9.0)
    assert windowed is not None
    assert abs(windowed[0] - 1.9822453) < 1e-9
