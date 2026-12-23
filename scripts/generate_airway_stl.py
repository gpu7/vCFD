#!/usr/bin/env python3
"""Regenerate the idealized airway STL patches.

Idealized, illustrative geometry — not patient-specific clinical data.
Needs numpy and scikit-image. The committed binary STLs are the source
geometry used by the campaign; this script is only for regeneration.
"""

from __future__ import annotations

import math
import struct
from pathlib import Path

import numpy as np
from skimage.measure import marching_cubes

R_P = 0.009
R_D = 0.006
L_P = 0.100
L_D = 0.060
HALF = math.radians(65.0) * 0.5
K_CARINA = 0.0025
TAPER = 0.022
DIR_L = np.array([-math.sin(HALF), 0.0, math.cos(HALF)])
DIR_R = np.array([math.sin(HALF), 0.0, math.cos(HALF)])
CARINA = np.array([0.0, 0.0, L_P])
END_L = CARINA + L_D * DIR_L
END_R = CARINA + L_D * DIR_R


def sd_capped_cylinder(p, a, b, r):
    ba = b - a
    pa = p - a
    baba = float(np.dot(ba, ba))
    paba = np.sum(pa * ba, axis=-1)
    proj = (paba / baba)[..., None] * ba
    radial = np.linalg.norm(pa - proj, axis=-1) - r
    axial = np.abs(paba - 0.5 * baba) - 0.5 * baba
    outside = np.sqrt(np.maximum(radial, 0.0) ** 2 + np.maximum(axial, 0.0) ** 2)
    inside = np.minimum(np.maximum(radial, axial), 0.0)
    return outside + inside


def sd_tapered_capped(p, a, b, r0, r1):
    ba = b - a
    length = float(np.linalg.norm(ba))
    axis = ba / length
    pa = p - a
    t_unclipped = np.sum(pa * axis, axis=-1) / length
    t = np.clip(t_unclipped, 0.0, 1.0)
    r = r0 + (r1 - r0) * t
    closest = a + (t * length)[..., None] * axis
    radial = np.linalg.norm(p - closest, axis=-1) - r
    axial = np.where(t_unclipped < 0.0, -t_unclipped * length, (t_unclipped - 1.0) * length)
    outside = np.sqrt(np.maximum(radial, 0.0) ** 2 + np.maximum(axial, 0.0) ** 2)
    inside = np.minimum(np.maximum(radial, axial), 0.0)
    return outside + inside


def smin(a, b, k):
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b * (1.0 - h) + a * h - k * h * (1.0 - h)


def airway_sdf(p):
    d_parent = sd_capped_cylinder(p, np.array([0.0, 0.0, 0.0]), np.array([0.0, 0.0, L_P]), R_P)
    start_l = CARINA - 0.018 * np.array([0.0, 0.0, 1.0]) + 0.002 * DIR_L
    start_r = CARINA - 0.018 * np.array([0.0, 0.0, 1.0]) + 0.002 * DIR_R
    d = smin(d_parent, sd_tapered_capped(p, start_l, CARINA + TAPER * DIR_L, R_P, R_D), K_CARINA)
    d = smin(d, sd_tapered_capped(p, start_r, CARINA + TAPER * DIR_R, R_P, R_D), K_CARINA)
    d = smin(d, sd_capped_cylinder(p, CARINA + TAPER * DIR_L, END_L, R_D), 0.0015)
    d = smin(d, sd_capped_cylinder(p, CARINA + TAPER * DIR_R, END_R, R_D), 0.0015)
    return np.maximum(d, -p[..., 2])


def write_binary(path: Path, verts: np.ndarray, faces: np.ndarray) -> None:
    header = b"vCFD idealized branching airway" + b"\0" * 80
    with path.open("wb") as handle:
        handle.write(header[:80])
        handle.write(struct.pack("<I", len(faces)))
        for tri in faces:
            p0, p1, p2 = verts[tri[0]], verts[tri[1]], verts[tri[2]]
            n = np.cross(p1 - p0, p2 - p0)
            nn = float(np.linalg.norm(n))
            if nn > 0:
                n = n / nn
            handle.write(struct.pack("<3f", float(n[0]), float(n[1]), float(n[2])))
            for p in (p0, p1, p2):
                handle.write(struct.pack("<3f", float(p[0]), float(p[1]), float(p[2])))
            handle.write(struct.pack("<H", 0))


def main() -> None:
    spacing = 0.00065
    xmin, xmax = -0.048, 0.048
    ymin, ymax = -0.016, 0.016
    zmin, zmax = -0.002, 0.162
    xs = np.linspace(xmin, xmax, int(round((xmax - xmin) / spacing)) + 1)
    ys = np.linspace(ymin, ymax, int(round((ymax - ymin) / spacing)) + 1)
    zs = np.linspace(zmin, zmax, int(round((zmax - zmin) / spacing)) + 1)
    zz, yy, xx = np.meshgrid(zs, ys, xs, indexing="ij")
    vol = airway_sdf(np.stack([xx, yy, zz], axis=-1))
    verts, faces, *_ = marching_cubes(
        vol, level=0.0, spacing=(zs[1] - zs[0], ys[1] - ys[0], xs[1] - xs[0])
    )
    verts = np.stack([verts[:, 2] + xmin, verts[:, 1] + ymin, verts[:, 0] + zmin], axis=-1)
    cents = verts[faces].mean(axis=1)
    nrm = np.cross(
        verts[faces][:, 1] - verts[faces][:, 0],
        verts[faces][:, 2] - verts[faces][:, 0],
    )
    nrm = nrm / np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-15)
    inlet = (cents[:, 2] < 0.0012) & (np.abs(nrm[:, 2]) > 0.7)
    rel_l = cents - END_L
    rel_r = cents - END_R
    outlet_l = (
        (np.abs(rel_l @ DIR_L) < 0.0012)
        & (np.linalg.norm(rel_l - (rel_l @ DIR_L)[:, None] * DIR_L, axis=1) < R_D + 0.0015)
        & (np.abs(nrm @ DIR_L) > 0.7)
    )
    outlet_r = (
        (np.abs(rel_r @ DIR_R) < 0.0012)
        & (np.linalg.norm(rel_r - (rel_r @ DIR_R)[:, None] * DIR_R, axis=1) < R_D + 0.0015)
        & (np.abs(nrm @ DIR_R) > 0.7)
    )
    walls = ~(inlet | outlet_l | outlet_r)
    dest = Path(__file__).resolve().parents[1] / "cases/projects/branching-airway-3d/constant/triSurface"
    dest.mkdir(parents=True, exist_ok=True)
    write_binary(dest / "inlet.stl", verts, faces[inlet])
    write_binary(dest / "outletLeft.stl", verts, faces[outlet_l])
    write_binary(dest / "outletRight.stl", verts, faces[outlet_r])
    write_binary(dest / "walls.stl", verts, faces[walls])
    print("wrote", dest)


if __name__ == "__main__":
    main()
