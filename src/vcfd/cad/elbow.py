"""Parametric 1-inch NPS long-radius 90-degree elbow fluid volume.

Independent demo geometry built from published pipe dimensions only:
ASME B36.10M Schedule 40 NPS 1 inside diameter, and an ASME B16.9
long-radius centerline bend radius of 1.5 times the nominal size.
No vendor CAD is used.

The fluid bore is a circular tube of diameter ID. Straight inlet and
outlet legs join a 90-degree toroidal bend. Surfaces are written in
metres as named ASCII STL patches: inlet, outlet, and walls.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from vcfd.cad.stl import Point, Triangle, write_ascii_stl

# Published NPS 1 Schedule 40 dimensions (ASME B36.10M), converted to metres.
NPS_M = 0.0254
OD_M = 0.03340
WALL_M = 0.00338
ID_M = 0.02664
# ASME B16.9 long-radius 90-degree butt-weld elbow: Rc = 1.5 * NPS = 38.1 mm.
BEND_RADIUS_M = 0.0381
# Inlet: 5 D, matching the 0.05 Re D laminar entry-length scale at Re = 100.
INLET_LENGTH_M = 5.0 * ID_M
# Outlet: 10 D so the bend disturbance can recover before the outlet patch.
OUTLET_LENGTH_M = 10.0 * ID_M

DEFAULT_N_THETA = 48
DEFAULT_N_INLET = 20
DEFAULT_N_BEND = 24
DEFAULT_N_OUTLET = 40


@dataclass(frozen=True)
class ElbowSpec:
    """Metric dimensions of the independent demo elbow."""

    id_m: float = ID_M
    od_m: float = OD_M
    wall_m: float = WALL_M
    nps_m: float = NPS_M
    bend_radius_m: float = BEND_RADIUS_M
    inlet_length_m: float = INLET_LENGTH_M
    outlet_length_m: float = OUTLET_LENGTH_M
    n_theta: int = DEFAULT_N_THETA
    n_inlet: int = DEFAULT_N_INLET
    n_bend: int = DEFAULT_N_BEND
    n_outlet: int = DEFAULT_N_OUTLET

    @property
    def radius_m(self) -> float:
        return 0.5 * self.id_m

    @property
    def bend_angle_rad(self) -> float:
        return 0.5 * math.pi

    @property
    def centerline_length_m(self) -> float:
        return (
            self.inlet_length_m
            + self.bend_radius_m * self.bend_angle_rad
            + self.outlet_length_m
        )

    @property
    def analytic_volume_m3(self) -> float:
        return math.pi * self.radius_m**2 * self.centerline_length_m

    @property
    def bend_center(self) -> Point:
        return (self.inlet_length_m, self.bend_radius_m, 0.0)

    @property
    def outlet_origin(self) -> Point:
        return (
            self.inlet_length_m + self.bend_radius_m,
            self.bend_radius_m,
            0.0,
        )

    def bounding_box(self, pad_m: float = 0.0) -> tuple[Point, Point]:
        r = self.radius_m
        xmin = 0.0 - pad_m
        xmax = self.inlet_length_m + self.bend_radius_m + r + pad_m
        ymin = -r - pad_m
        ymax = self.bend_radius_m + self.outlet_length_m + pad_m
        zmin = -r - pad_m
        zmax = r + pad_m
        return (xmin, ymin, zmin), (xmax, ymax, zmax)

    def location_in_mesh(self) -> Point:
        """A point on the inlet-leg axis, strictly inside the fluid."""
        return (0.5 * self.inlet_length_m, 0.0, 0.0)


def _add(a: Point, b: Point) -> Point:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _scale(a: Point, s: float) -> Point:
    return (a[0] * s, a[1] * s, a[2] * s)


def _station_frame(spec: ElbowSpec, s: float) -> tuple[Point, Point, Point]:
    """Centerline point and in-plane / binormal unit vectors at arc length s."""
    r_c = spec.bend_radius_m
    l_in = spec.inlet_length_m
    if s <= l_in:
        center = (s, 0.0, 0.0)
        # Same frame as the bend start: e1 points toward the outside of the bend.
        e1 = (0.0, -1.0, 0.0)
        e2 = (0.0, 0.0, 1.0)
        return center, e1, e2
    s_bend = s - l_in
    bend_len = r_c * spec.bend_angle_rad
    if s_bend <= bend_len:
        theta = s_bend / r_c
        cx, cy, _cz = spec.bend_center
        center = (cx + r_c * math.sin(theta), cy - r_c * math.cos(theta), 0.0)
        e1 = (math.sin(theta), -math.cos(theta), 0.0)
        e2 = (0.0, 0.0, 1.0)
        return center, e1, e2
    s_out = s_bend - bend_len
    ox, oy, oz = spec.outlet_origin
    center = (ox, oy + s_out, oz)
    e1 = (1.0, 0.0, 0.0)
    e2 = (0.0, 0.0, 1.0)
    return center, e1, e2


def _ring(spec: ElbowSpec, s: float) -> list[Point]:
    center, e1, e2 = _station_frame(spec, s)
    r = spec.radius_m
    pts: list[Point] = []
    for i in range(spec.n_theta):
        phi = 2.0 * math.pi * i / spec.n_theta
        offset = _add(_scale(e1, r * math.cos(phi)), _scale(e2, r * math.sin(phi)))
        pts.append(_add(center, offset))
    return pts


def _stations(spec: ElbowSpec) -> list[float]:
    values: list[float] = []
    for i in range(spec.n_inlet + 1):
        values.append(spec.inlet_length_m * i / spec.n_inlet)
    bend_len = spec.bend_radius_m * spec.bend_angle_rad
    for i in range(1, spec.n_bend + 1):
        values.append(spec.inlet_length_m + bend_len * i / spec.n_bend)
    for i in range(1, spec.n_outlet + 1):
        values.append(
            spec.inlet_length_m + bend_len + spec.outlet_length_m * i / spec.n_outlet
        )
    return values


def _quad(a: Point, b: Point, c: Point, d: Point) -> tuple[Triangle, Triangle]:
    return (a, b, c), (a, c, d)


def build_elbow_patches(spec: ElbowSpec | None = None) -> dict[str, list[Triangle]]:
    """Return inlet, outlet, and wall triangles with outward fluid normals."""
    spec = spec or ElbowSpec()
    if spec.n_theta < 8:
        raise ValueError("n_theta must be at least 8.")
    stations = _stations(spec)
    rings = [_ring(spec, s) for s in stations]
    n = spec.n_theta

    walls: list[Triangle] = []
    for i in range(len(rings) - 1):
        a_ring = rings[i]
        b_ring = rings[i + 1]
        for j in range(n):
            j2 = (j + 1) % n
            # Outward: around the circumference, then downstream.
            t1, t2 = _quad(a_ring[j], b_ring[j], b_ring[j2], a_ring[j2])
            walls.append(t1)
            walls.append(t2)

    inlet_center = _station_frame(spec, 0.0)[0]
    inlet: list[Triangle] = []
    first = rings[0]
    for j in range(n):
        j2 = (j + 1) % n
        # Inlet outward normal is -X, opposite the downstream direction.
        inlet.append((inlet_center, first[j], first[j2]))

    outlet_center = _station_frame(spec, spec.centerline_length_m)[0]
    outlet: list[Triangle] = []
    last = rings[-1]
    for j in range(n):
        j2 = (j + 1) % n
        outlet.append((outlet_center, last[j2], last[j]))

    return {"inlet": inlet, "outlet": outlet, "walls": walls}


def write_elbow_stls(
    dest_dir: Path,
    spec: ElbowSpec | None = None,
) -> dict[str, int]:
    """Write inlet.stl, outlet.stl, and walls.stl in metres. Returns triangle counts."""
    spec = spec or ElbowSpec()
    patches = build_elbow_patches(spec)
    dest_dir.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    for name, triangles in patches.items():
        counts[name] = write_ascii_stl(dest_dir / f"{name}.stl", name, triangles)
    return counts


def _quantize(p: Point, digits: int = 9) -> tuple[float, float, float]:
    return (round(p[0], digits), round(p[1], digits), round(p[2], digits))


def _edge_key(a: Point, b: Point) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    qa, qb = _quantize(a), _quantize(b)
    return (qa, qb) if qa <= qb else (qb, qa)


def is_watertight(patches: dict[str, Sequence[Triangle]]) -> bool:
    """True when every undirected edge is shared by exactly two triangles."""
    counts: dict[
        tuple[tuple[float, float, float], tuple[float, float, float]],
        int,
    ] = {}
    for triangles in patches.values():
        for a, b, c in triangles:
            for u, v in ((a, b), (b, c), (c, a)):
                key = _edge_key(u, v)
                counts[key] = counts.get(key, 0) + 1
    return bool(counts) and all(n == 2 for n in counts.values())


def signed_volume_m3(patches: dict[str, Sequence[Triangle]]) -> float:
    """Closed-surface volume from the divergence theorem."""
    volume = 0.0
    for triangles in patches.values():
        for a, b, c in triangles:
            volume += (
                a[0] * (b[1] * c[2] - b[2] * c[1])
                - a[1] * (b[0] * c[2] - b[2] * c[0])
                + a[2] * (b[0] * c[1] - b[1] * c[0])
            )
    return volume / 6.0


def wall_radius_errors_m(
    patches: dict[str, Sequence[Triangle]],
    spec: ElbowSpec | None = None,
) -> list[float]:
    """Absolute |distance to local centerline - radius| for wall vertices."""
    spec = spec or ElbowSpec()
    errors: list[float] = []
    stations = _stations(spec)
    # Sample centerline densely enough that nearest-station error is tiny.
    samples = [_station_frame(spec, s)[0] for s in stations]
    r = spec.radius_m
    seen: set[tuple[float, float, float]] = set()
    for a, b, c in patches["walls"]:
        for p in (a, b, c):
            key = _quantize(p)
            if key in seen:
                continue
            seen.add(key)
            nearest = min(
                math.dist(p, q) for q in samples
            )
            errors.append(abs(nearest - r))
    return errors


def bend_radius_error_m(
    patches: dict[str, Sequence[Triangle]],
    spec: ElbowSpec | None = None,
) -> float:
    """Absolute error of the recovered bend radius.

    On the toroidal bend the inner and outer wall distances from the
    bend-center axis are Rc - r and Rc + r. Their mean recovers Rc.
    """
    spec = spec or ElbowSpec()
    cx, cy, _cz = spec.bend_center
    radii: list[float] = []
    s0 = spec.inlet_length_m
    s1 = spec.inlet_length_m + spec.bend_radius_m * spec.bend_angle_rad
    for a, b, c in patches["walls"]:
        for p in (a, b, c):
            # Keep points whose nearest centerline station is on the bend.
            s_near = _nearest_station_s(spec, p)
            if s_near < s0 - 1e-9 or s_near > s1 + 1e-9:
                continue
            radial = math.hypot(p[0] - cx, p[1] - cy)
            radii.append(radial)
    if not radii:
        raise ValueError("No bend-wall vertices found.")
    recovered = 0.5 * (min(radii) + max(radii))
    return abs(recovered - spec.bend_radius_m)


def _nearest_station_s(spec: ElbowSpec, p: Point) -> float:
    best_s = 0.0
    best_d = float("inf")
    n = 200
    length = spec.centerline_length_m
    for i in range(n + 1):
        s = length * i / n
        d = math.dist(p, _station_frame(spec, s)[0])
        if d < best_d:
            best_d = d
            best_s = s
    return best_s
