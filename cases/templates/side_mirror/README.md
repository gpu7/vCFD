# Side mirror

A simplified automotive side mirror: a semicircular housing on a flat plate. Coarse 2D laminar case for `create_case`, `generate_mesh`, and `start_solver`.

| Item | Value |
|------|--------|
| Shape | Semicircle on a plate, upper half only |
| Diameter | 0.1 m |
| Center | (0, 0) m, on the plate |
| Freestream | 1 m/s in +x |
| Reynolds number | 150 |
| Viscosity | 6.66667e-4 m²/s |
| Solver | `pimpleFoam` |
| End time | 0.2 s |
| Mesh | `blockMesh`, 568 cells |

Patches: `inlet`, `outlet`, `top`, `plate`, `mirror`, `front`, `back`. The plate and the mirror are walls. The top is symmetry. Front and back are empty.

Curle samples the mirror arc. Observers sit in the fluid half-space at (0, 5, 0.005), (5, 0, 0.005), and (−5, 0, 0.005). This case is not FW-H.

```text
create_case(name="mirror1", template="side_mirror")
generate_mesh(case_name="mirror1")
start_solver(case_name="mirror1")
```

`check_mesh` can run after the mesh. `summarize_results` reads Curle pressures when those files exist.

## Validation

Mesh strategy. `blockMesh` only. Semicircle on a plate, upper half, 568 cells. `mesh_density=fine` doubles the in-plane counts and is not the default demo.

Expected behavior. Laminar Re 150 at 1 m/s along the plate. The default `endTime` of 0.2 s is about two convective times. Expect a developing separation off the housing, not a spectrum.

Acoustic output. Curle samples the mirror arc and writes `postProcessing/curleObservers/0/observerN.dat`. Observers sit in the fluid half-space at (0, 5, 0.005), (5, 0, 0.005), and (−5, 0, 0.005). `summarize_results` reads those files. `export_for_paraview` packs `postProcessing/` into `{case}_paraview.zip`.

Known limits. The mesh is coarse and the setup is laminar. The plate and the mirror are walls; the top is symmetry. Observers lie outside the mesh. The 0.2 s run is a tool demo, not an acoustic design result. Above Reynolds number 300 the adaptation summary warns that this laminar template may not apply. `opencfd/openfoam-default:2506` has no CUDA. The voice AMI stays on that CPU image.
