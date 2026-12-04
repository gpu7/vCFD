# Service offerings

Three ways to use the vCFD Curle templates. Fees below are a sketch, not a quote and not a contract. Compute is passed through at the provider rate and is not a bill until the cloud invoice arrives.

vCFD launches OpenFOAM and edits case dictionaries. It does not sell OpenFOAM and it does not modify it. The voice AMI `ami-0e0b252141e2c2dbf` stays the CPU control plane.

Contact: Dark Factory, Richard Casey, richardcaseyhpc@protonmail.com, +1 970-980-5975.

## Rapid adapted aeroacoustic case

One template (`cylinder_aeroacoustic`, `tandem_cylinders`, or `side_mirror`), one adaptation, and the short 0.2 s run on CPU. A GPU run can replace the CPU solve when you want the case staged for `g6.xlarge` or another allow-listed type.

Deliverables:

- The case directory, or the S3 prefix when the run is staged
- The template validation note (mesh, expected behavior, Curle path, limits)
- The `summarize_results` write-up
- The ParaView zip, or the GPU `results.tar.gz` when a worker finished

Sketch: $1,800 project fee. GPU time is passed through at the published us-east-1 on-demand rates (`g6.xlarge` $0.8048/h, `g6.2xlarge` $0.9776/h, `g5.xlarge` $1.006/h, `g5.2xlarge` $1.212/h, as of 2026-12-04). A longer acoustic window or a fine mesh is outside this fee.

Walk-through: [demos/tandem-adapted/README.md](demos/tandem-adapted/README.md).

## Retainer

Up to 6 hours a month for adaptation, mesh or divergence or memory triage, and GPU staging. The voice host is not switched to a GPU image.

Deliverables: short written notes for the work that month, plus the staged or finished artifacts.

Sketch: $2,400 per month. Unused hours do not roll past the next month. Compute is extra, at the same pass-through rates.

Runbook for the common failures: [gpu-runbook.md](gpu-runbook.md).

## Workshop

Half day, remote, up to 6 people. The session uses the three templates, `create_adapted_case`, `summarize_results`, `export_for_paraview`, and the boundary between the voice host and a GPU worker.

Deliverable: the tandem demo walk-through, run live or from the demo page.

Sketch: $2,000. Each extra seat is $250.
