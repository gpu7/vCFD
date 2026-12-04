# Tandem demo

A short walk-through of the baseline tandem case and one adapted variant. The templates are `tandem_cylinders` and the config `cases/adapt/tandem_30ms.json`. Validation notes for all three Curle templates are in each template README.

The pressures in [`example-observer.dat`](example-observer.dat) show the file shape that `summarize_results` reads. They are not a measured 30 m/s solve.

## Baseline

Voice: “Run the tandem cylinder case.”

```text
create_case(name="tandem1", template="tandem_cylinders")
generate_mesh(case_name="tandem1")
check_mesh(case_name="tandem1")
start_solver(case_name="tandem1")
get_job_status(job_id=...)
summarize_results(case_name="tandem1")
export_for_paraview(case_name="tandem1")
```

Diameter 0.1 m, freestream 1 m/s, Reynolds number 150, spacing 4 diameters, 1248 cells, `endTime` 0.2 s. `check_mesh` should report about 1248 cells. The default 3600 s job limit covers this run. `compare_to_analytical` is the pipe check and is not used here.

## Adapted variant

Voice: “Create a tandem cylinder case with 30 meters per second freestream and observers at 20 diameters.”

```text
create_adapted_case(name="tandem30", template="tandem_cylinders", freestream_velocity=30, observer_distance_diameters=20)
validate_setup(case_name="tandem30")
generate_mesh(case_name="tandem30")
check_mesh(case_name="tandem30")
start_solver(case_name="tandem30")
get_job_status(job_id=...)
summarize_results(case_name="tandem30")
export_for_paraview(case_name="tandem30")
```

The same case from the shell:

```bash
uv run python scripts/adapt_case.py tandem30 --config cases/adapt/tandem_30ms.json
```

Leave Reynolds number unset. It stays 150, and the kinematic viscosity becomes `U * D / Re` = 0.02 m²/s. Observers move to 20 diameters about the pair midpoint. At diameter 0.1 m that distance is 2 m, so a broadside observer is near (0.2, 2, 0.005). `validate_setup` checks that those points sit outside the mesh. It does not replace `check_mesh`.

## What summarize_results says

After a finished run that has Curle files, the spoken summary has this shape:

```text
Case 'tandem30' latest time is 0.2. Meshed: False. Curle observers: 1. Latest sample time 0.2 s. Acoustic pressure from -4.5e-07 to -4.5e-07.
```

That sentence is what the tool returns for [`example-observer.dat`](example-observer.dat) copied to `postProcessing/curleObservers/0/observer0.dat` on a case that has a `0.2` directory and no mesh yet, so `Meshed` is False. After `generate_mesh` the same sentence says `Meshed: True`. One observer makes the pressure range a single value. A real solve writes one file per observer. The data payload includes `curle` with `observer`, `position`, `time`, and `p_curle`.

If the solver has not written those files yet, the summary says the Curle observer files are not in `postProcessing` yet.

## What export_for_paraview produces

The zip is `{case}_paraview.zip` next to the case directory. It contains:

- `0/`, `constant/`, `system/`
- solved time directories
- `VTK/`
- `postProcessing/curleObservers/`

The spoken line names the zip path and how many Curle files were packed. When `VCFD_S3_BUCKET` is set, the zip uploads under the `paraview/` prefix and the summary includes a presigned URL. That prefix is the Mac download path. It is separate from a GPU run.

## Optional GPU stage

Voice: “Stage that case for a GPU worker.”

```text
stage_gpu_run(case_name="tandem30", project="demo", client="acme", expected_hours=1)
```

The summary states an approximate dollar estimate and the S3 prefix `projects/demo/clients/acme/cases/tandem30/runs/<run_id>/`. No instance is started. The voice AMI stays on CPU. The operator launches with `./deploy/aws/gpu/launch-gpu.sh --confirm`. Details: [gpu-runbook.md](../../gpu-runbook.md). Service scope: [service-offerings.md](../../service-offerings.md).
