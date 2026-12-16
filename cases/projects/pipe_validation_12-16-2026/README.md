# pipe_validation_12-16-2026

This project locks in the validation evidence for the `hagen_poiseuille` pipe template.

The run was the voice-driven Hagen–Poiseuille case on 15 December 2026, on the owner's Mac M1. The path was: voice agent in the xAI console, MCP tools on the local FastMCP server, Docker OpenFOAM `opencfd/openfoam-default:2506`, `foamToVTK`, ParaView 6.2.0.

The official baseline write-up is [`docs/validation/hagen_poiseuille.md`](../../../docs/validation/hagen_poiseuille.md).

## compare_to_analytical

These figures are the tool result as recorded. They are not recomputed.

| Quantity | Value |
| --- | --- |
| Case | `full_test`, OpenFOAM 2506, `simpleFoam`, time 2000 |
| Reynolds number | 100 |
| Mesh | 50 axial × 20 radial |
| Centerline velocity | 0.199218 m/s vs 0.2 m/s analytic (0.391%) |
| Pressure drop | 38.255 Pa vs 32 Pa analytic (19.5%) |
| Max profile relative error | 7.12% of centerline speed |

## Geometry check

Checked against `cases/templates/hagen_poiseuille` before stating diameter and length.

The template (`vcfd.json` and `system/blockMeshDict`) is radius 0.05 m, so D = 0.1 m, length 2.0 m, 5° wedge, 50 axial × 20 radial. Bulk velocity 0.1 m/s, viscosity 0.1 Pa·s, and density 1000 kg/m³ give Re = 100. D = 0.1 m is the same in the recorded `full_test` comparison.

The analytical pressure above is 32 Pa. With those fluid values and D = 0.1 m, Δp = 32 μ L U_bulk / D² is 32 Pa at L = 1.0 m and 64 Pa at the template default L = 2.0 m. The record of these same figures ([`docs/validation/hagen_poiseuille.md`](../../../docs/validation/hagen_poiseuille.md), [`tests/validation_data.json`](../../../tests/validation_data.json)) is length 1.0 m (L/D = 10). The voice script sets that length with `set_pipe_parameters`. This note uses the recorded run length, L = 1.0 m, and D = 0.1 m.

## Observations / open questions

Centerline velocity agrees well. The pressure drop is ~19.5% high.

Hypothesis only, not a conclusion: the developing-flow entrance region (L_e ≈ 0.05·Re·D ≈ 0.5 m for Re = 100, D = 0.1 m) is half of the recorded pipe (L = 1.0 m), a sizeable fraction of the length, and/or outlet-plane sampling could account for part of the high pressure drop. The template default length of 2.0 m is not the length this comparison used. Sampling Δp over the fully developed section, or running a longer pipe, would test this.

## Case inputs

`system/`, `constant/`, and `0/` are the `hagen_poiseuille` template at its Re = 100 defaults. The template uses `0/`, not `0.orig/`. These are not files copied from the run directory. That directory lives only in the owner's gitignored Mac workspace. `system/blockMeshDict` still has the template default length, 2.0 m; the recorded run used 1.0 m. The owner can replace these dictionaries with the exact run files later. No mesh, VTK, or solved time directories are included.
