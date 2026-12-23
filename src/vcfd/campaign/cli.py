"""CLI for the guarded campaign harness."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from vcfd.campaign.campaign import plan_runs, run_campaign
from vcfd.campaign.constants import IMAGE, MAX_RUNTIME_SEC, MIN_REPEATS, MODES
from vcfd.campaign.figures import write_pvbatch_scripts, write_timing_svg
from vcfd.campaign.results import load_run_records, summarize_runs, write_tables
from vcfd.campaign.runner import run_one
from vcfd.campaign.studies import REPO_ROOT, get_study


def _default_work(repo: Path) -> Path:
    return repo / "cases" / "workspace" / "campaign"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Guarded CPU vs CPU+GPU campaign harness for vCFD case studies."
    )
    parser.add_argument("--repo", type=Path, default=REPO_ROOT)
    sub = parser.add_subparsers(dest="cmd", required=True)

    plan = sub.add_parser("plan", help="Print the planned runs. Does not solve.")
    plan.add_argument("--study", default="1")
    plan.add_argument("--repeats", type=int, default=MIN_REPEATS)

    one = sub.add_parser("run-one", help="Run one mesh, mode, and repeat.")
    one.add_argument("--study", default="1")
    one.add_argument("--mesh", required=True)
    one.add_argument("--mode", required=True, choices=MODES)
    one.add_argument("--repeat", type=int, default=1)
    one.add_argument("--backend", choices=["mock", "docker"], default="mock")
    one.add_argument("--work", type=Path, default=None)

    campaign = sub.add_parser("run", help="Run the mesh ladder under the campaign cap.")
    campaign.add_argument("--study", default="1")
    campaign.add_argument("--backend", choices=["mock", "docker"], default="mock")
    campaign.add_argument("--repeats", type=int, default=MIN_REPEATS)
    campaign.add_argument("--work", type=Path, default=None)
    campaign.add_argument("--results", type=Path, default=None)
    campaign.add_argument("--mesh", action="append", default=None)

    table = sub.add_parser("table", help="Write timing tables from run.json files.")
    table.add_argument("--runs", type=Path, required=True)
    table.add_argument("--out", type=Path, required=True)

    figs = sub.add_parser("figures", help="Write pvbatch scripts and SVG charts.")
    figs.add_argument("--out", type=Path, required=True)
    figs.add_argument("--case-foam", default="case.foam")
    figs.add_argument("--runs", type=Path, default=None)
    figs.add_argument("--study", default="1")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    repo = args.repo.resolve()
    os.environ.setdefault("VCFD_GPU_MAX_RUNTIME_SEC", str(MAX_RUNTIME_SEC))
    try:
        if args.cmd == "plan":
            study = get_study(args.study)
            planned = plan_runs(args.study, repeats=args.repeats)
            print(
                json.dumps(
                    {
                        "study": study.study_id,
                        "project": study.project,
                        "image": IMAGE,
                        "max_runtime_sec": int(os.environ["VCFD_GPU_MAX_RUNTIME_SEC"]),
                        "n_runs": len(planned),
                        "runs": planned,
                    },
                    indent=2,
                )
            )
            return 0
        if args.cmd == "run-one":
            work = (args.work or _default_work(repo)).resolve()
            record = run_one(
                study_id=args.study,
                mesh_level=args.mesh,
                mode=args.mode,
                repeat=args.repeat,
                work_root=work,
                budget_path=work / "budget.json",
                backend=args.backend,
                repo_root=repo,
            )
            print(json.dumps(record, indent=2))
            return 0 if record.get("converged") or args.backend == "mock" else 1
        if args.cmd == "run":
            work = (args.work or _default_work(repo)).resolve()
            results = (
                args.results
                or (repo / "cases" / "workspace" / "campaign" / "results")
            ).resolve()
            mesh = tuple(args.mesh) if args.mesh else None
            payload = run_campaign(
                study_id=args.study,
                work_root=work,
                budget_path=work / "budget.json",
                results_dir=results,
                backend=args.backend,
                repeats=args.repeats,
                mesh_levels=mesh,
                repo_root=repo,
            )
            write_timing_svg(payload["summary"], results / "timing.svg")
            write_pvbatch_scripts(results / "pvbatch", "case.foam", study_id=args.study)
            print(json.dumps({k: payload[k] for k in ("study", "stop_reason", "tables")}, indent=2))
            return 0
        if args.cmd == "table":
            summary = summarize_runs(load_run_records(args.runs))
            paths = write_tables(summary, args.out)
            print(json.dumps(paths, indent=2))
            return 0
        if args.cmd == "figures":
            scripts = write_pvbatch_scripts(args.out, args.case_foam, study_id=args.study)
            if args.runs:
                summary = summarize_runs(load_run_records(args.runs))
                write_timing_svg(summary, args.out / "timing.svg")
            print(json.dumps(scripts, indent=2))
            return 0
    except (ValueError, FileNotFoundError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
