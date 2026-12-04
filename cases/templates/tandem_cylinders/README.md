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
