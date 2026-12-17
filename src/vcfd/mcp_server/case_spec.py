"""Read plain case.yaml scalars and the controlDict application name.

The reader accepts the keys these projects already store as plain scalars and
inline lists. Folded notes are skipped. It is not a general YAML parser.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Same token rule as gpu_run.SOLVER_RE. A controlDict application is passed
# as one argv element, so it cannot contain spaces or shell punctuation.
SOLVER_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]{0,31}$")
_KEY_VALUE = re.compile(
    r"^(?P<indent> *)(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*:\s*(?P<value>.*)$"
)


@dataclass(frozen=True)
class CaseSpec:
    """Scalars compare_to_analytical needs from case.yaml."""

    geometry: str | None = None
    height_m: float | None = None
    length_m: float | None = None
    radius_m: float | None = None
    diameter_m: float | None = None
    x_m: tuple[float, float] | None = None
    y_m: tuple[float, float] | None = None
    cells: tuple[int, int, int] | None = None
    nu: float | None = None
    density: float | None = None
    u_in_m_s: float | None = None
    u_in_present: bool = False
    p_in: float | None = None
    p_out: float | None = None
    sample_x_m: tuple[float, float] | None = None


def read_case_spec(case_dir: Path) -> CaseSpec:
    """Return an empty spec when case.yaml is absent."""
    path = case_dir / "case.yaml"
    if not path.is_file():
        return CaseSpec()
    text = path.read_text(encoding="utf-8", errors="replace")
    return spec_from_scalars(parse_case_yaml_scalars(text))


def case_geometry(case_dir: Path) -> str | None:
    """Geometry name from case.yaml, otherwise vcfd.json physics.geometry."""
    geometry = read_case_spec(case_dir).geometry
    if geometry:
        return geometry
    meta_path = case_dir / "vcfd.json"
    if not meta_path.is_file():
        return None
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    physics = data.get("physics")
    if not isinstance(physics, dict):
        return None
    name = physics.get("geometry")
    return name if isinstance(name, str) and name else None


def is_planar_channel(case_dir: Path) -> bool:
    """True when case.yaml or vcfd.json marks a planar channel."""
    return case_geometry(case_dir) == "planar_channel"


def is_circular_pipe_3d(case_dir: Path) -> bool:
    """True when case.yaml or vcfd.json marks a full 3D circular pipe."""
    return case_geometry(case_dir) == "circular_pipe_3d"


def read_control_dict_application(case_dir: Path) -> str | None:
    """Solver name from system/controlDict.

    None means the file or the application key is absent. A present name that
    is not a single solver token raises ValueError.
    """
    path = case_dir / "system" / "controlDict"
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8", errors="replace")
    found: str | None = None
    for line in text.splitlines():
        code = line.split("//", 1)[0]
        match = re.match(r"\s*application\s+([^;]*);", code)
        if match:
            found = match.group(1).strip()
            break
    if found is None:
        return None
    if not SOLVER_NAME_RE.fullmatch(found):
        raise ValueError(
            f"controlDict application '{found}' is not an allowed solver name."
        )
    return found


def resolve_solver_name(
    case_dir: Path,
    *,
    explicit: str | None,
    meta_solver: str | None,
) -> str:
    """Pick the solver executable.

    Explicit argument, then controlDict application, then vcfd.json, then
    simpleFoam. An illegal explicit name or application fails instead of
    falling through.
    """
    if explicit is not None and explicit.strip():
        return _check_solver_name(explicit.strip(), source="Solver")
    application = read_control_dict_application(case_dir)
    if application is not None:
        return application
    if meta_solver is not None and meta_solver.strip():
        return _check_solver_name(meta_solver.strip(), source="Stored solver")
    return "simpleFoam"


def parse_case_yaml_scalars(text: str) -> dict[str, Any]:
    """Map dotted paths to plain scalars and one-line lists."""
    scalars: dict[str, Any] = {}
    stack: list[tuple[int, str]] = []
    skip_deeper_than: int | None = None
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        line = raw.rstrip()
        indent = len(line) - len(line.lstrip(" "))
        if skip_deeper_than is not None:
            if indent > skip_deeper_than:
                continue
            skip_deeper_than = None
        match = _KEY_VALUE.match(line)
        if not match:
            continue
        while stack and stack[-1][0] >= indent:
            stack.pop()
        key = match.group("key")
        value = match.group("value").strip()
        path = ".".join([*(parent for _, parent in stack), key])
        if value.startswith((">", "|")):
            skip_deeper_than = indent
            stack.append((indent, key))
            continue
        if value == "":
            stack.append((indent, key))
            continue
        scalars[path] = _coerce_scalar(value)
    return scalars


def spec_from_scalars(scalars: dict[str, Any]) -> CaseSpec:
    y_m = _as_float_pair(scalars.get("dimensions.y_m"))
    x_m = _as_float_pair(scalars.get("dimensions.x_m"))
    height = _as_float(scalars.get("dimensions.height_m"))
    length = _as_float(scalars.get("dimensions.length_m"))
    radius = _as_float(scalars.get("dimensions.radius_m"))
    diameter = _as_float(scalars.get("dimensions.diameter_m"))
    if height is None and y_m is not None:
        height = abs(y_m[1] - y_m[0])
    if length is None and x_m is not None:
        length = abs(x_m[1] - x_m[0])
    density = _as_float(scalars.get("density"))
    if density is None:
        density = _as_float(scalars.get("rho"))
    u_present = "U_in_m_s" in scalars
    u_in = _as_float(scalars.get("U_in_m_s")) if u_present else None
    geometry = scalars.get("geometry")
    return CaseSpec(
        geometry=geometry if isinstance(geometry, str) else None,
        height_m=height,
        length_m=length,
        radius_m=radius,
        diameter_m=diameter,
        x_m=x_m,
        y_m=y_m,
        cells=_as_int_triple(scalars.get("mesh.cells")),
        nu=_as_float(scalars.get("nu")),
        density=density,
        u_in_m_s=u_in,
        u_in_present=u_present,
        p_in=_as_float(scalars.get("analytic.p_in")),
        p_out=_as_float(scalars.get("analytic.p_out")),
        sample_x_m=_as_float_pair(scalars.get("analytic.sample_x_m")),
    )


def _check_solver_name(name: str, *, source: str) -> str:
    if not SOLVER_NAME_RE.fullmatch(name):
        raise ValueError(f"{source} '{name}' is not an allowed solver name.")
    return name


def _coerce_scalar(value: str) -> Any:
    if value in {"null", "~", "Null", "NULL"}:
        return None
    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1].strip()
        if not inner:
            return []
        return [_coerce_scalar(part.strip()) for part in inner.split(",")]
    if re.fullmatch(r"[+-]?\d+", value):
        return int(value)
    try:
        return float(value)
    except ValueError:
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            return value[1:-1]
        return value


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _as_float_pair(value: Any) -> tuple[float, float] | None:
    if not isinstance(value, list) or len(value) != 2:
        return None
    left = _as_float(value[0])
    right = _as_float(value[1])
    if left is None or right is None:
        return None
    return (left, right)


def _as_int_triple(value: Any) -> tuple[int, int, int] | None:
    if not isinstance(value, list) or len(value) != 3:
        return None
    numbers: list[int] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            return None
        if int(item) != item:
            return None
        numbers.append(int(item))
    return (numbers[0], numbers[1], numbers[2])
