# Circular cylinder

One circular cylinder in a uniform stream. Coarse 2D laminar case for `create_case`, `generate_mesh`, and `start_solver`.

| Item | Value |
|------|--------|
| Diameter | 0.1 m |
| Center | (0, 0) m |
| Freestream | 1 m/s in +x |
| Reynolds number | 150 |
| Viscosity | 6.66667e-4 m²/s |
| Solver | `pimpleFoam` |
| End time | 0.2 s |
| Mesh | `blockMesh`, polar O-grid, 1024 cells |

Patches: `inlet`, `outlet`, `cylinder`, `front`, `back`. The cylinder is a no-slip wall. Front and back are empty. The far-field radius is 0.75 m (7.5 D).

Curle samples the cylinder wall. Observers sit 50 D from the origin at mid-span: (0, 5, 0.005), (0, −5, 0.005), (5, 0, 0.005), and (−5, 0, 0.005). This case is Curle, not FW-H.

```text
create_case(name="cyl1", template="cylinder_aeroacoustic")
generate_mesh(case_name="cyl1")
start_solver(case_name="cyl1")
```

`check_mesh` can run after the mesh. `summarize_results` reads Curle pressures when those files exist.

## Validation

Mesh strategy. `blockMesh` only, no snappyHexMesh. Eight blocks of 45°, 16 radial × 8 tangential × 1 span = 1024 cells. Radial grading packs cells on the wall. `mesh_density=fine` doubles those in-plane counts and is not the default demo.

Expected behavior. Laminar Re 150 at 1 m/s. The default `endTime` of 0.2 s is about two convective times, so the wake is only developing. It is not a shedding spectrum. An 8 s window (Strouhal about 0.18) is commented in `system/controlDict` and stays off.

Acoustic output. Curle writes `postProcessing/curleObservers/0/observerN.dat`. `summarize_results` reads the latest sample from each file. `export_for_paraview` packs `postProcessing/` into `{case}_paraview.zip`.

Known limits. The mesh is coarse and the setup is laminar. Observers lie outside the CFD disk. Mach number is about 0.003 at 1 m/s, so the acoustic pressure is small. The 0.2 s run is a tool demo, not an acoustic design result. Above Reynolds number 300 the adaptation summary warns that this laminar template may not apply. `opencfd/openfoam-default:2506` has no CUDA. The voice AMI stays on that CPU image.
