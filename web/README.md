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
    index.html               Pilot page
    media/                   Figures copied from the GPU campaign archive
```

Numbers on a case page must come from that project's `README.md`, `case.yaml`, and archived `RESULTS.md` files under `cases/projects/<name>/`. Do not invent metrics.

## Add a case study

1. Copy `web/cases/_template/` to `web/cases/<project-name>/`.
2. Edit `index.html`. Keep the sections you need; delete the rest. Optional blocks are labeled in the template: Overview, Problem Setup, Static Figures, Animation, Validation Table, GPU Performance & Cost, Workflow & Reproducibility.
3. Put figures in `media/`. For a later ParaView animation, add the video file and uncomment the `<video autoplay loop muted playsinline>` example.
4. Link the new folder from `web/index.html`.
5. Preview locally (below) and check that every figure and back link loads.

## Preview in Brave

From the repository root:

```bash
./scripts/preview_web.sh
```

The script serves `web/` on `127.0.0.1` and prints the URLs. Default port is 8080. Override with `PORT=8090 ./scripts/preview_web.sh`.

In Brave, open:

- http://127.0.0.1:8080/
- http://127.0.0.1:8080/cases/laminar-pipe-flow-case2/
- http://127.0.0.1:8080/cases/laminar-pipe-flow-case2-3d/

Stop the server with Ctrl+C. The pages use only local CSS and figures, so they work offline once the files are on disk.
