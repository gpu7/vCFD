# vCFD case-study site

Static HTML pages for archived CFD case studies. No build step, no CDN, and no JavaScript framework. Open the files through the local preview server so relative links and figures resolve.

## Layout

```
web/
  index.html                 Gallery of case studies
  README.md                  This guide
  assets/style.css           Shared stylesheet
  cases/_template/           Copy-paste starter page
    index.html
    media/.gitkeep
  cases/laminar-pipe-flow-case2/
    index.html               2D planar channel case study
    media/                   Outlet profile and residual SVG charts
  cases/laminar-pipe-flow-case2-3d/
    index.html               Case Study #1 3D pipe page
    media/                   Figures copied from the GPU campaign archive
  cases/branching-airway-3d/
    index.html               Case Study #2 idealized Y-bifurcation page
    media/                   Figures copied from the GPU campaign archive
  cases/inhaler-passage-3d/
    index.html               Case Study #3 steady simpleFoam inhaler page
    media/                   Figures copied from the GPU campaign archive
  cases/inhaler-passage-3d-pimple/
    index.html               Case Study #3b transient pimpleFoam page
    media/                   Pressure-history PNG from the archived postProcessing files
  cases/laminar-elbow-90-3d/
    index.html               Case Study #4 independent demo elbow page
    media/                   Figures copied from the GPU run archive
```

Numbers on a case page must come from that project's `README.md`, `case.yaml`, and archived `RESULTS.md` files under `cases/projects/<name>/`. Do not invent metrics.

## Wording

Use **CFD simulation and modeling** wording on every case page. Keep the stacked one-item-per-line `.meta-strip` metadata block.

Each case page includes this disclaimer:

> vCFD provides CFD simulation and modeling services and does not provide licensed professional engineering (PE) design or stamping.

## Client Deliverables Demonstrated

Every case page, including later projects such as `branching-airway-3d`, keeps the required **Client Deliverables Demonstrated** section from `cases/_template/index.html`. Map all six items of the vCFD Standard Deliverables Package:

1. **CFD Simulation Report (PDF)** — report-style narrative covering setup, boundary conditions, validation or findings, and the disclaimer. Demonstrated in web form on the page; delivered as PDF to clients.
2. **Quantitative Summary & Profile Data (CSV)** — link archived CSV files that exist under that project's `results/` directory. Follow the GitHub URL convention used on the case pages. If a named CSV is not archived, say so.
3. **Publication-Ready ParaView Visuals (PNG)** — labeled geometry, slices, and streamlines or vorticity when those PNGs are archived. If the page shows offline SVG charts instead, say that ParaView PNG renders were not archived.
4. **Mesh & Convergence Proof** — `checkMesh` status, residual convergence criteria and results, and the mass-balance or continuity check, using exact numbers from archived logs. If a log such as `checkMesh` was not archived, say so.
5. **Reproducible OpenFOAM Case & Mesh Archive** — link the project and results archive. Paying clients receive the full compressed `.tar.zst` / `.tar.gz` OpenFOAM case and mesh archive upon full payment. Reusable automation and AI workflow scripts remain vCFD IP.
6. **Handoff & Walkthrough** — written handoff notes on Tier 1; a 30–60 minute review call on Tier 2.

## Add a case study

Pages are written by hand. Only approved public demos from [`cases/public_demos.json`](../cases/public_demos.json) may appear here. Client projects never get a page in this repository. After adding or editing a page, run `uv run python -m vcfd.publication check-web` and `uv run python -m vcfd.repo_guard check-tree`. Git hooks and CI run the same publication check.

1. Copy `web/cases/_template/` to `web/cases/<project-name>/`. The folder name must be an approved public project.
2. Edit `index.html`. Keep the sections you need; delete unused optional blocks. Optional blocks are labeled in the template: Overview, Problem Setup, Static Figures, Animation, Validation Table, GPU Performance & Cost, Workflow & Reproducibility. Keep **Client Deliverables Demonstrated** and the disclaimer, and fill them from that project's archived files.
3. Put figures in `media/`. For a later ParaView animation, add the video file and uncomment the `<video autoplay loop muted playsinline>` example.
4. Link the new folder from `web/index.html`.
5. Preview locally (below) and check that every figure and back link loads.

## Preview in Brave

From the repository root:

```bash
./scripts/start-preview-web.sh
```

The script serves `web/` on `127.0.0.1` and prints the URLs. Default port is 8080. Override with `PORT=8090 ./scripts/start-preview-web.sh`.

In Brave, open:

- http://127.0.0.1:8080/
- http://127.0.0.1:8080/cases/laminar-pipe-flow-case2/
- http://127.0.0.1:8080/cases/laminar-pipe-flow-case2-3d/
- http://127.0.0.1:8080/cases/branching-airway-3d/
- http://127.0.0.1:8080/cases/inhaler-passage-3d/
- http://127.0.0.1:8080/cases/inhaler-passage-3d-pimple/
- http://127.0.0.1:8080/cases/laminar-elbow-90-3d/

Stop the server with Ctrl+C. The pages use only local CSS and figures, so they work offline once the files are on disk.
