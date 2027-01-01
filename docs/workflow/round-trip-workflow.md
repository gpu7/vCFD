# vCFD End-to-End Round-Trip Workflow

This document defines the standard end-to-end, round-trip workflow for a vCFD simulation—from high-level orchestration (Phase 1) down through FreeCAD export (Phase 2), OpenFOAM meshing and solving (Phase 3), and ParaView post-processing and review (Phase 4).

---

## Phase 1 — High-Level End-to-End Round-Trip

**Arrow summary:**  
`User & Voice Agent -> Geometry (FreeCAD or blockMesh) -> OpenFOAM (Mesh & Solve) -> ParaView (Visualize & Post-Process) -> Results & Review -> (Loop back to User & Voice Agent)`

```mermaid
flowchart LR
    U[User & Voice Agent] --> G[Geometry<br/>FreeCAD or blockMesh]
    G --> OF[OpenFOAM<br/>Mesh & Solve]
    OF --> PV[ParaView<br/>Visualize & Post-Process]
    PV --> R[Results & Validation<br/>Metrics, Figures, GitHub]
    R -->|Iterate or Refine| U
```

- **Two-track geometry rule:** Simple canonical and validation cases (straight pipes, channels, ducts) use OpenFOAM's `blockMesh` directly for structured hexahedral meshes. Real 3-D geometries (branching airways, inhalers, valves, manifolds, curved pipes) start in **FreeCAD**.
- **Round-trip loop:** Results from ParaView and solver validation loop back to the user and voice agent to iterate on geometry, mesh, or solver settings—or to archive compact results and figures to GitHub.

---

## Phase 2 — FreeCAD → OpenFOAM Export

**Arrow summary:**
- **Primary (`snappyHexMesh` / `cfMesh`):**  
  `FreeCAD (.FCStd) -> Separate & Name Faces (inlet, outlet, walls) -> Tessellate & Export ASCII .stl -> Scale mm to m (×0.001) & Verify (surfaceCheck) -> constant/triSurface/ -> OpenFOAM Mesher`
- **Alternative (Gmsh volume mesh):**  
  `FreeCAD (.FCStd) -> Export .step -> Gmsh (scale to m + Physical Groups) -> Export MSH v2 (.msh) -> gmshToFoam -> OpenFOAM`

```mermaid
flowchart LR
    FC[FreeCAD Model<br/>.FCStd + .step archive] --> SPLIT[Identify & Name Faces<br/>inlet, outlet, walls]
    SPLIT --> STL[Tessellate & Export<br/>ASCII .stl per patch]
    STL --> SCALE[Scale mm to m ×0.001<br/>script or surfaceTransformPoints]
    SCALE --> CHK[Verify Geometry<br/>surfaceCheck]
    CHK --> TRI[Stage in OpenFOAM<br/>constant/triSurface/*.stl]
    TRI --> FEAT[surfaceFeatureExtract<br/>.eMesh sharp edges]
    FEAT --> SHM[snappyHexMesh / cfMesh]

    FC -.->|Alt: Direct Volume Mesh| STEP[.step CAD]
    STEP -.-> GMSH[Gmsh: scale to m +<br/>Physical Surfaces & Volume]
    GMSH -.-> MSH[MSH v2 ASCII .msh]
    MSH -.-> G2F[gmshToFoam]
```

| Step | Tool / Mode | Input | Output Filetype | Key Rule / Note |
| :--- | :--- | :--- | :--- | :--- |
| 1. Author & inspect CAD | `FreeCADCmd` (script) + FreeCAD GUI (visual check) | Python geometry script | `.FCStd` (editable), `.step` (archival CAD) | Keep `.step` as CAD source of truth; OpenFOAM does not read `.step` directly. |
| 2. Separate & name patches | `FreeCADCmd` script (preferred) or Draft Downgrade (GUI) | Solid fluid volume | Named faces: `inlet`, `outlet`, `walls` | Patch names must match `0/U` and `0/p` exactly (lowercase, no spaces). |
| 3. Tessellate & export surface | `FreeCADCmd` / Mesh workbench | Named faces | ASCII `.stl` (`inlet.stl`, `outlet.stl`, `walls.stl` or multi-region `.stl`) | Use fine surface deviation (e.g., `0.5–1.0 mm`) so curved walls stay smooth. |
| 4. Scale units (`mm` → `m`) | Export script **or** `surfaceTransformPoints` | `.stl` in mm | `.stl` in meters | FreeCAD works in mm; OpenFOAM expects meters. Scale by `0.001` in **one place only**. |
| 5. Verify & stage | `surfaceCheck` + copy | Meter-scaled `.stl` | `constant/triSurface/*.stl` (+ `.eMesh`) | Confirm bounding box matches physical dimensions in meters. |
| *Alt: Gmsh path* | Gmsh + `gmshToFoam` | `.step` | `.msh` (MSH v2 ASCII) → `constant/polyMesh/` | Set `Geometry.OCCTargetUnit = "M"`; define Physical Surfaces (`inlet`, `outlet`, `walls`) and Physical Volume (`fluid`). |

- **Reusable FreeCAD scripts:** [`tools/freecad/`](../../tools/freecad/README.md) has headless scripts for a parametric pipe-elbow fluid volume (`elbow_generator.py`) and for smoothing threaded port ends on imported fitting fluid volumes (`plain_bore_cleanup.py`). Both export SI-meter STEP files and named `inlet`/`outlet`/`walls` ASCII STLs.
- **Repeatability rule:** Use the FreeCAD GUI for visual inspection and headless `FreeCADCmd` Python scripts for deterministic face classification, `0.001` scaling, and STL/STEP export.
- **MCP:** `generate_cad_geometry` runs that FreeCADCmd export for a 3-D pipe (`shape="pipe"`) and writes `cad/<name>.FCStd`, `cad/<name>.step`, and meter-scaled `constant/triSurface/{inlet,outlet,walls}.stl`. Mock OpenFOAM mode writes placeholders. Create the case from template `pipe_cad_3d`, then `generate_mesh` runs `blockMesh` → `surfaceFeatureExtract` → `snappyHexMesh -overwrite`. `generate_mesh(mesher="gmsh")` is the alternative volume-mesh path: STEP → Gmsh (MSH v2.2) → `gmshToFoam`.

---

## Phase 3 — OpenFOAM Mesh & Solve

**Arrow summary:**  
`Case Setup (0/, constant/, system/) -> Mesh Generation (blockMesh or snappyHexMesh) -> checkMesh -> Run Solver (Serial CPU / Parallel MPI / CUDA GPU) -> Check Convergence & Physics -> Generate Results & .foam Handoff`

```mermaid
flowchart LR
    SETUP[Case Setup<br/>0/, constant/, system/] --> MESH{Mesh Path}
    MESH -->|Simple Canonical| BM[blockMesh]
    MESH -->|CAD / STL| SHM[blockMesh box -> surfaceFeatureExtract<br/>-> snappyHexMesh -overwrite]
    BM --> CHK[checkMesh<br/>quality + patch names]
    SHM --> CHK
    CHK -->|Fail| MESH
    CHK -->|Mesh OK| RUN[Run Solver<br/>simpleFoam / pimpleFoam<br/>CPU, MPI, or GPU PETSc]
    RUN --> CONV[Check Convergence & Physics<br/>residuals, mass balance, Δp]
    CONV -->|Diverged / Oscillating| SETUP
    CONV -->|Converged| RES[Generate Results & Handoff<br/>postProcess, <case>.foam,<br/>metrics & logs]
```

| Step | Commands / Files | Inputs | Outputs | Key Gate / Check |
| :--- | :--- | :--- | :--- | :--- |
| 1. Case setup | `0/{U,p}`, `constant/{transportProperties,turbulenceProperties}`, `system/{controlDict,fvSchemes,fvSolution}` | Project template + physical parameters (`nu`, `U_in`, `Re`) | Configured case directory | Patch names in `0/` match mesh patches (`inlet`, `outlet`, `walls`). |
| 2. Mesh generation | **Canonical:** `blockMesh`<br>**CAD/STL:** `blockMesh` → `surfaceFeatureExtract` → `snappyHexMesh -overwrite` | `system/blockMeshDict` (+ `constant/triSurface/*.stl`, `snappyHexMeshDict`) | `constant/polyMesh/` | For `snappyHexMesh`, `locationInMesh` must lie strictly inside the fluid volume. |
| 3. Check mesh | `checkMesh` | `constant/polyMesh/` | Quality report (`checkMesh.log`) | Must report `Mesh OK` (no negative volumes, acceptable skewness/non-orthogonality) and expected patch list. |
| 4. Run solver | **Serial:** `simpleFoam`<br>**Parallel:** `decomposePar` → `mpirun -np N simpleFoam -parallel` → `reconstructPar`<br>**GPU:** `simpleFoam` (`petsc4Foam`, `PETSC_OPTIONS="-use_gpu_aware_mpi 0"`) | `constant/polyMesh/`, `0/`, `constant/`, `system/` | Time directories (`10/`, `20/`, …, final) + `solver.log` | On GPU runs, confirm offload via `nvidia-smi` showing `simpleFoam` VRAM; guard with wall-clock and residual limits. |
| 5. Check convergence & physics | Log parser + `postProcess` / `functionObjects` | `solver.log`, latest time directory | Residual history, `Δp`, `u_max`, mass balance | Residuals reach target tolerance (e.g., `1e-4`), inlet/outlet mass flux balances, and quantities of interest stabilize. |
| 6. Generate results & handoff | `touch <case>.foam`, `postProcess`, validation scripts | Solved time directories + logs | `<case>.foam` (for ParaView), `RESULTS.md`, `validation.json`, tables | Heavy solved time folders stay in gitignored `cases/workspace/`; compact results and figures go to `cases/projects/<name>/results/`. |

---

## Phase 4 — OpenFOAM → ParaView & Round-Trip Review

**Arrow summary:**  
`Open <case>.foam (Latest Time) -> Wireframe / Mesh Check -> Field Coloring (U, p) -> Core Filters (Slice, Stream Tracer, Glyph, Plot Over Line) -> Export Figures & Data (GUI or pvbatch) -> Review, Archive to GitHub, or Iterate`

```mermaid
flowchart LR
    LOAD[Open <case>.foam<br/>Skip 0/, jump to latest time] --> WIRE[Initial View: Wireframe<br/>or Surface With Edges<br/>verify geometry & mesh]
    WIRE --> FIELD[Color by Fields<br/>U magnitude, p, vorticity]
    FIELD --> FILT[Apply Core Filters<br/>Slice, Clip, Stream Tracer,<br/>Glyph, Plot Over Line]
    FILT --> EXP[Export Outputs<br/>PNG figures, CSV profiles,<br/>.pvsm state / pvbatch script]
    EXP --> REV{Review & Validation}
    REV -->|Accepted| ARCH[Archive Compact Results<br/>cases/projects/<name>/results/<br/>PR to GitHub]
    REV -->|Geometry Change| FC[Loop back to FreeCAD]
    REV -->|Mesh / Solver Tune| OF[Loop back to OpenFOAM]
```

| Step | Mode / Tool | Inputs | Outputs / Actions | Practical Notes |
| :--- | :--- | :--- | :--- | :--- |
| 1. Open case & time step | ParaView GUI or `pvbatch` | `<case>.foam` (reads `constant/polyMesh/` + time dirs) | Loaded `internalMesh` + patches (`inlet`, `outlet`, `walls`) | Enable **Skip Zero Time** and jump to the latest converged time step; choose **Reconstructed** (or **Decomposed** for parallel runs). |
| 2. Initial mesh check | **Wireframe** (default) or **Surface With Edges** | Loaded mesh | Visual confirmation of geometry, scale, and cell distribution | Quickly catches bad mm→m scaling, missing patches, or coarse wall cells before inspecting physics. |
| 3. Field inspection | **Surface** representation + Color Map | `U`, `p` (and derived vorticity / wall shear) | Velocity magnitude and pressure contours | Rescale the color bar to the visible data range; toggle between `U` magnitude and components (`U_x`, `U_y`, `U_z`). |
| 4. Core CFD filters | ParaView Filter Pipeline | 3-D volume mesh + fields | **Slice** (axial/radial planes), **Clip** (cutaway), **Stream Tracer** (3-D streamlines/swirl), **Glyph** (vectors), **Plot Over Line** (1-D profiles) | **Plot Over Line** extracts radial/axial curves for direct analytical validation (e.g., parabolic Hagen–Poiseuille velocity). |
| 5. Export & repeatability | GUI (**Save Screenshot / Data / State**) or headless `pvbatch` | Filtered views | `.png` figures, `.csv` profiles, `.pvsm` state, Python render scripts | Use the GUI for interactive exploration; use `pvbatch` scripts on `openfoam-gpu` (or Mac) for repeatable, automated figures. |
| 6. Review & round-trip | User + Voice Agent + GitHub | Figures, CSVs, `RESULTS.md`, `validation.json` | Approved PR in `cases/projects/<name>/results/` **or** next iteration brief | Closes the vCFD loop: commit compact results (keeping solved time folders gitignored), or loop back to FreeCAD or OpenFOAM. |

---

## Standard Deliverables automation pipeline

After a solve, the 6-item Standard Deliverables Package is produced by this automation path. Each step writes compact artifacts that the next step can read. Missing optional inputs degrade to notes rather than stopping the later steps.

| Step | Tool / script | Writes | Notes |
| :--- | :--- | :--- | :--- |
| 1. Mesh proof | `check_mesh` | `<case>/log.checkMesh` | Full checkMesh stdout/stderr is saved on every call, including a failed check. |
| 2. Mass-flux probes | Case templates (`surfaceFieldValue`) | `postProcessing/*/surfaceFieldValue.dat` | Inlet and outlet `phi` sums for the mass-balance check. OpenFOAM v2506 dictionaries use `surfaceFieldValue`, not legacy `surfaceRegion`. |
| 3. Analysis artifacts | `build_run_artifacts` | `analysis/` CSVs, `mesh_convergence.json`, and SVGs | Residuals, continuity, profile, checkMesh status, and mass balance. |
| 4. Publication PNGs | `paraview_capture(..., preset="deliverables")` or `scripts/paraview_render.py` | 1920×1080 PNG bundle in `renders/` | `velocity_slice.png`, `pressure_slice.png`, and `mesh_overview.png`. |
| 5. Report and handoff | `archive_case_results(..., deliverables=True)` | Compact bundle plus `REPORT.pdf` and `HANDOFF.md` | Also preserves `.dat` and `.pdf` files on the compact allow-list. Default `deliverables=False` keeps the previous archive behavior. |
| 6. Client case archive | `scripts/package_client_case.sh` | Clean `.tar.zst` / `.tar.gz` | Reproducible OpenFOAM case and mesh. Wording is CFD simulation and modeling, not licensed PE design sign-off. Reusable vCFD automation and AI scripts stay vCFD IP and are excluded from the client archive. |

`archive_case_results` remains dry-run until `confirm=true`. `REPORT.pdf` is generated in pure Python so CI does not need WeasyPrint, wkhtmltopdf, Chrome, or LaTeX. The archive path is only for approved public demos. Before commit and before push, `archive_case_results` runs the shared client-data checker even if git hooks are not installed. Client results stay on the mapped private S3 bucket. See [docs/client-data-separation.md](../client-data-separation.md).
