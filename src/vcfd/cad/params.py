"""Validate generate_cad_geometry parameters."""

from __future__ import annotations

from vcfd.mcp_server.paths import validate_case_name

SUPPORTED_SHAPES = ("pipe",)
DEFAULT_RADIUS_M = 0.5
DEFAULT_LENGTH_M = 10.0
DEFAULT_LINEAR_DEFLECTION_MM = 1.0
DEFAULT_ANGULAR_DEFLECTION_DEG = 15.0
MM_PER_M = 1000.0
M_PER_MM = 0.001


def validate_geometry_name(name: str) -> str:
    try:
        return validate_case_name(name)
    except ValueError as exc:
        raise ValueError(
            "Invalid geometry name. Use 1–64 chars: letters, digits, dot, underscore, hyphen; "
            "must start with alphanumeric."
        ) from exc


def validate_cad_params(
    *,
    shape: str,
    radius_m: float,
    length_m: float,
    geometry_name: str,
    linear_deflection_mm: float,
    angular_deflection_deg: float,
) -> dict[str, float | str]:
    shape_key = (shape or "").strip().lower()
    if shape_key not in SUPPORTED_SHAPES:
        supported = ", ".join(SUPPORTED_SHAPES)
        raise ValueError(
            f"Unsupported shape '{shape}'. Supported shapes: {supported}."
        )
    if radius_m <= 0:
        raise ValueError("radius_m must be positive.")
    if length_m <= 0:
        raise ValueError("length_m must be positive.")
    if linear_deflection_mm <= 0:
        raise ValueError("linear_deflection_mm must be positive.")
    if angular_deflection_deg <= 0 or angular_deflection_deg >= 180:
        raise ValueError("angular_deflection_deg must be between 0 and 180.")
    return {
        "shape": shape_key,
        "radius_m": float(radius_m),
        "length_m": float(length_m),
        "geometry_name": validate_geometry_name(geometry_name),
        "linear_deflection_mm": float(linear_deflection_mm),
        "angular_deflection_deg": float(angular_deflection_deg),
    }
