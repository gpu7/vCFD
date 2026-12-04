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
