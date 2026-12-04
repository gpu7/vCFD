# Tandem cylinders

Two circular cylinders in a line with the flow. Coarse 2D laminar case for `create_case`, `generate_mesh`, and `start_solver`.

| Item | Value |
|------|--------|
| Diameter | 0.1 m |
| Centers | (0, 0) and (0.4, 0) m |
| Spacing | 4 diameters |
| Freestream | 1 m/s in +x |
| Reynolds number | 150 |
| Viscosity | 6.66667e-4 m²/s |
| Solver | `pimpleFoam` |
| End time | 0.2 s |
| Mesh | `blockMesh`, 1248 cells, two O-grids in a Cartesian frame |

Patches: `inlet`, `outlet`, `top`, `bottom`, `upstreamCylinder`, `downstreamCylinder`, `front`, `back`. Top and bottom are symmetry. Front and back are empty.

Curle samples both cylinder walls. Observers sit 5 m from the pair midpoint (0.2, 0, 0.005). This case is not FW-H.

```text
create_case(name="tandem1", template="tandem_cylinders")
generate_mesh(case_name="tandem1")
start_solver(case_name="tandem1")
```

`check_mesh` can run after the mesh. `summarize_results` reads Curle pressures when those files exist.

## Validation

Mesh strategy. `blockMesh` only. Two O-grids in a Cartesian frame, 1248 cells, center spacing 4 diameters. `mesh_density=fine` doubles the in-plane counts and is not the default demo.

Expected behavior. Laminar Re 150 at 1 m/s. The default `endTime` of 0.2 s is about two convective times. Expect a developing wake between and behind the pair, not a tonal spectrum.

Acoustic output. Curle samples both cylinder walls and writes `postProcessing/curleObservers/0/observerN.dat`. Observers sit 5 m (50 D) from the pair midpoint (0.2, 0, 0.005). `summarize_results` reads those files. `export_for_paraview` packs `postProcessing/` into `{case}_paraview.zip`.

Known limits. The mesh is coarse and the setup is laminar. Spacing must stay at least 3 D when the case is adapted. Observers lie outside the mesh. The 0.2 s run is a tool demo, not an acoustic design result. Above Reynolds number 300 the adaptation summary warns that this laminar template may not apply. `opencfd/openfoam-default:2506` has no CUDA. The voice AMI stays on that CPU image.
