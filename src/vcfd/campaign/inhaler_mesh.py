"""Mesh ladder for the idealized inhaler swirl passage."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

# Idealized, illustrative geometry — not a specific commercial device.
CHAMBER_DIAMETER_M = 0.016
NOZZLE_DIAMETER_M = 0.006
NU_M2_S = 1.5e-5
RHO_KG_M3 = 1.2
U_INLET_M_S = 1.0
# Two 4 mm x 4 mm inlets and a 6 mm nozzle. Continuity estimate, not a solve.
U_NOZZLE_EST_M_S = (2.0 * U_INLET_M_S * 0.004 * 0.004) / (3.141592653589793 * 0.003**2)
RE_NOZZLE = U_NOZZLE_EST_M_S * NOZZLE_DIAMETER_M / NU_M2_S

LOCATION_IN_MESH = (0.00031, 0.00017, 0.00523)
BACKGROUND_MIN = (-0.026, -0.012, -0.003)
BACKGROUND_MAX = (0.026, 0.012, 0.032)


@dataclass(frozen=True)
class InhalerMeshLevel:
    name: str
    nx: int
    ny: int
    nz: int
    level_min: int
    level_max: int
    target_cells: int
    cells: int


INHALER_LEVELS: tuple[InhalerMeshLevel, ...] = (
    InhalerMeshLevel("100k", 64, 30, 44, 2, 2, 100_000, 117_756),
    InhalerMeshLevel("300k", 88, 40, 60, 2, 3, 300_000, 314_964),
    InhalerMeshLevel("1M", 96, 44, 66, 3, 3, 1_000_000, 1_264_956),
)

INHALER_LEVEL_BY_NAME = {level.name: level for level in INHALER_LEVELS}


def level_for(name: str) -> InhalerMeshLevel:
    try:
        return INHALER_LEVEL_BY_NAME[name]
    except KeyError as exc:
        allowed = ", ".join(INHALER_LEVEL_BY_NAME)
        raise ValueError(
            f"Unknown inhaler mesh level {name!r}. Use one of: {allowed}."
        ) from exc


def render_block_mesh(level: InhalerMeshLevel) -> str:
    xmin, ymin, zmin = BACKGROUND_MIN
    xmax, ymax, zmax = BACKGROUND_MAX
    return f"""\
/*--------------------------------*- C++ -*----------------------------------*\\
| Idealized, illustrative geometry — not a specific commercial device.       |
\\*---------------------------------------------------------------------------*/
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      blockMeshDict;
}}
// Background hex mesh for snappyHexMesh. Campaign level {level.name}.
// Chamber D = 16 mm; nozzle D = 6 mm; two tangential inlets.

scale 1;

vertices
(
    ({xmin} {ymin} {zmin})
    ({xmax} {ymin} {zmin})
    ({xmax} {ymax} {zmin})
    ({xmin} {ymax} {zmin})
    ({xmin} {ymin} {zmax})
    ({xmax} {ymin} {zmax})
    ({xmax} {ymax} {zmax})
    ({xmin} {ymax} {zmax})
);

blocks
(
    hex (0 1 2 3 4 5 6 7) ({level.nx} {level.ny} {level.nz}) simpleGrading (1 1 1)
);

boundary
(
    background
    {{
        type patch;
        faces
        (
            (0 3 2 1)
            (4 5 6 7)
            (0 1 5 4)
            (3 7 6 2)
            (0 4 7 3)
            (1 2 6 5)
        );
    }}
);
"""


def render_snappy(level: InhalerMeshLevel) -> str:
    loc = LOCATION_IN_MESH
    return f"""\
/*--------------------------------*- C++ -*----------------------------------*\\
| Idealized, illustrative geometry — not a specific commercial device.       |
\\*---------------------------------------------------------------------------*/
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      snappyHexMeshDict;
}}
// Campaign mesh level {level.name}: background {level.nx}x{level.ny}x{level.nz},
// surface refinement ({level.level_min} {level.level_max}). Recorded local count
// {level.cells}.

castellatedMesh true;
snap            true;
addLayers       false;

geometry
{{
    inletLeft.stl {{ type triSurfaceMesh; name inletLeft; }}
    inletRight.stl {{ type triSurfaceMesh; name inletRight; }}
    outlet.stl {{ type triSurfaceMesh; name outlet; }}
    walls.stl {{ type triSurfaceMesh; name walls; }}
}}

castellatedMeshControls
{{
    maxLocalCells 2000000;
    maxGlobalCells 4000000;
    minRefinementCells 10;
    maxLoadUnbalance 0.10;
    nCellsBetweenLevels 2;
    features ();
    refinementSurfaces
    {{
        inletLeft {{ level ({level.level_min} {level.level_max}); patchInfo {{ type patch; }} }}
        inletRight {{ level ({level.level_min} {level.level_max}); patchInfo {{ type patch; }} }}
        outlet {{ level ({level.level_min} {level.level_max}); patchInfo {{ type patch; }} }}
        walls {{ level ({level.level_min} {level.level_max}); patchInfo {{ type wall; }} }}
    }}
    resolveFeatureAngle 30;
    refinementRegions {{}}
    locationInMesh ({loc[0]} {loc[1]} {loc[2]});
    allowFreeStandingZoneFaces true;
}}

snapControls
{{
    nSmoothPatch 3;
    tolerance 2.0;
    nSolveIter 50;
    nRelaxIter 5;
    nFeatureSnapIter 10;
    implicitFeatureSnap false;
    explicitFeatureSnap true;
    multiRegionFeatureSnap false;
}}

addLayersControls
{{
    relativeSizes true;
    layers {{}}
    expansionRatio 1.2;
    finalLayerThickness 0.3;
    minThickness 0.1;
    nGrow 0;
    featureAngle 60;
    slipFeatureAngle 30;
    nRelaxIter 5;
    nSmoothSurfaceNormals 1;
    nSmoothNormals 3;
    nSmoothThickness 10;
    maxFaceThicknessRatio 0.5;
    maxThicknessToMedialRatio 0.3;
    minMedialAxisAngle 90;
    nBufferCellsNoExtrude 0;
    nLayerIter 50;
}}

meshQualityControls
{{
    maxNonOrtho 65;
    maxBoundarySkewness 20;
    maxInternalSkewness 4;
    maxConcave 80;
    minVol 1e-13;
    minTetQuality 1e-15;
    minArea -1;
    minTwist 0.02;
    minDeterminant 0.001;
    minFaceWeight 0.02;
    minVolRatio 0.01;
    minTriangleTwist -1;
    nSmoothScale 4;
    errorReduction 0.75;
}}

mergeTolerance 1e-6;
"""


def apply_level(case_dir: Path, level: InhalerMeshLevel) -> Path:
    system = case_dir / "system"
    (system / "blockMeshDict").write_text(render_block_mesh(level), encoding="utf-8")
    path = system / "snappyHexMeshDict"
    path.write_text(render_snappy(level), encoding="utf-8")
    return path
