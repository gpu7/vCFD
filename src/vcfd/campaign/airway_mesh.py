"""Mesh ladder for the idealized 3-D branching airway."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

# Idealized, illustrative geometry — not patient-specific clinical data.
PARENT_DIAMETER_M = 0.018
PARENT_RADIUS_M = 0.009
PARENT_LENGTH_M = 0.100
DAUGHTER_DIAMETER_M = 0.012
DAUGHTER_RADIUS_M = 0.006
DAUGHTER_LENGTH_M = 0.060
BRANCH_ANGLE_DEG = 65.0
CARINA_BLEND_M = 0.0025
NU_M2_S = 1.5e-5
RHO_KG_M3 = 1.2
U_INLET_M_S = 0.5
RE_PARENT = U_INLET_M_S * PARENT_DIAMETER_M / NU_M2_S  # 600

LOCATION_IN_MESH = (0.00031, 0.00017, 0.05023)
BACKGROUND_MIN = (-0.045, -0.016, -0.004)
BACKGROUND_MAX = (0.045, 0.016, 0.160)


@dataclass(frozen=True)
class AirwayMeshLevel:
    """One rung of the airway snappyHexMesh ladder."""

    name: str
    nx: int
    ny: int
    nz: int
    level_min: int
    level_max: int
    target_cells: int
    cells: int


# Cell counts recorded from local OpenFOAM v2506 snappyHexMesh + checkMesh.
AIRWAY_LEVELS: tuple[AirwayMeshLevel, ...] = (
    AirwayMeshLevel("100k", 48, 18, 88, 2, 2, 100_000, 136_490),
    AirwayMeshLevel("300k", 64, 24, 116, 2, 2, 300_000, 262_361),
    AirwayMeshLevel("1M", 118, 42, 212, 2, 2, 1_000_000, 908_618),
)

AIRWAY_LEVEL_BY_NAME = {level.name: level for level in AIRWAY_LEVELS}


def level_for(name: str) -> AirwayMeshLevel:
    try:
        return AIRWAY_LEVEL_BY_NAME[name]
    except KeyError as exc:
        allowed = ", ".join(AIRWAY_LEVEL_BY_NAME)
        raise ValueError(
            f"Unknown airway mesh level {name!r}. Use one of: {allowed}."
        ) from exc


def render_block_mesh(level: AirwayMeshLevel) -> str:
    xmin, ymin, zmin = BACKGROUND_MIN
    xmax, ymax, zmax = BACKGROUND_MAX
    return f"""\
/*--------------------------------*- C++ -*----------------------------------*\\
| Idealized, illustrative geometry — not patient-specific clinical data.     |
\\*---------------------------------------------------------------------------*/
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      blockMeshDict;
}}
// * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * //
// Background hex mesh for snappyHexMesh. Campaign level {level.name}.
// Parent D = 18 mm, L = 100 mm; daughters D = 12 mm, L = 60 mm; 65 deg.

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

// ************************************************************************* //
"""


def render_snappy(level: AirwayMeshLevel) -> str:
    loc = LOCATION_IN_MESH
    return f"""\
/*--------------------------------*- C++ -*----------------------------------*\\
| Idealized, illustrative geometry — not patient-specific clinical data.     |
\\*---------------------------------------------------------------------------*/
FoamFile
{{
    version     2.0;
    format      ascii;
    class       dictionary;
    object      snappyHexMeshDict;
}}
// * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * * //
// Campaign mesh level {level.name}: background {level.nx}x{level.ny}x{level.nz},
// surface refinement ({level.level_min} {level.level_max}). Target about
// {level.target_cells} cells. Recorded local count {level.cells}.

castellatedMesh true;
snap            true;
addLayers       false;

geometry
{{
    inlet.stl {{ type triSurfaceMesh; name inlet; }}
    outletLeft.stl {{ type triSurfaceMesh; name outletLeft; }}
    outletRight.stl {{ type triSurfaceMesh; name outletRight; }}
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
        inlet {{ level ({level.level_min} {level.level_max}); patchInfo {{ type patch; }} }}
        outletLeft {{ level ({level.level_min} {level.level_max}); patchInfo {{ type patch; }} }}
        outletRight {{ level ({level.level_min} {level.level_max}); patchInfo {{ type patch; }} }}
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

// ************************************************************************* //
"""


def apply_level(case_dir: Path, level: AirwayMeshLevel) -> Path:
    """Write the ladder blockMeshDict and snappyHexMeshDict into a workspace copy."""
    system = case_dir / "system"
    (system / "blockMeshDict").write_text(render_block_mesh(level), encoding="utf-8")
    path = system / "snappyHexMeshDict"
    path.write_text(render_snappy(level), encoding="utf-8")
    return path
