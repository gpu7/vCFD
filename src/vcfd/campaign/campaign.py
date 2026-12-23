"""Mesh ladder, repeats, and campaign-cap planning."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from vcfd.campaign.budget import BudgetExceeded, load_budget, remaining_sec
from vcfd.campaign.constants import MIN_REPEATS, MODES, TARGET_SOLVE_SEC
from vcfd.campaign.results import load_run_records, summarize_runs, write_tables
from vcfd.campaign.runner import run_one
from vcfd.campaign.studies import get_study


def plan_runs(
    study_id: str,
    *,
    repeats: int = MIN_REPEATS,
    modes: tuple[str, ...] = MODES,
    mesh_levels: tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    study = get_study(study_id)
    levels = mesh_levels or tuple(level.name for level in study.mesh_levels)
    planned: list[dict[str, Any]] = []
    for level in levels:
        for mode in modes:
            for repeat in range(1, repeats + 1):
                planned.append(
                    {
                        "study": study.study_id,
                        "mesh_level": level,
                        "mode": mode,
                        "repeat": repeat,
                    }
                )
    return planned


def run_campaign(
    *,
    study_id: str,
    work_root: Path,
    budget_path: Path,
    results_dir: Path,
    backend: str = "mock",
    repeats: int = MIN_REPEATS,
    mesh_levels: tuple[str, ...] | None = None,
    modes: tuple[str, ...] = MODES,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Run the ladder. Advance only if the previous mesh met the 10-minute target.

    The 2-hour campaign cap wins over the 3-repeat request. A cap stops the
    campaign and records why. Failed runs are not retried.
    """
    study = get_study(study_id)
    work_root.mkdir(parents=True, exist_ok=True)
    levels = list(mesh_levels or tuple(level.name for level in study.mesh_levels))
    records: list[dict[str, Any]] = []
    stop_reason = None
    previous_ok = True
    for level in levels:
        if not previous_ok:
            stop_reason = (
                f"Mesh {level} was not started because the previous size "
                f"missed the {TARGET_SOLVE_SEC} s target or failed a guardrail."
            )
            break
        level_records: list[dict[str, Any]] = []
        for mode in modes:
            for repeat in range(1, repeats + 1):
                budget = load_budget(budget_path)
                try:
                    if remaining_sec(budget) < 1:
                        raise BudgetExceeded(budget.get("stop_reason") or "budget")
                    record = run_one(
                        study_id=study.study_id,
                        mesh_level=level,
                        mode=mode,
                        repeat=repeat,
                        work_root=work_root,
                        budget_path=budget_path,
                        backend=backend,
                        repo_root=repo_root,
                    )
                except BudgetExceeded as exc:
                    stop_reason = str(exc)
                    break
                records.append(record)
                level_records.append(record)
                if record.get("campaign_stopped"):
                    stop_reason = load_budget(budget_path).get("stop_reason")
                    break
                if record.get("stop_reason") not in {"converged"}:
                    previous_ok = False
                    stop_reason = (
                        f"Stopped at mesh {level} mode {mode} repeat {repeat}: "
                        f"{record.get('stop_reason')}."
                    )
                    break
            if stop_reason:
                break
        if stop_reason:
            break
        solve_times = [
            float(item["solve_time_sec"])
            for item in level_records
            if item.get("converged") and item.get("solve_time_sec") is not None
        ]
        if not solve_times or max(solve_times) > TARGET_SOLVE_SEC:
            previous_ok = False
            stop_reason = (
                f"Mesh {level} finished outside the {TARGET_SOLVE_SEC} s target; "
                "the next size was not started."
            )
            break

    summary = summarize_runs(records or load_run_records(work_root / "runs"))
    tables = write_tables(summary, results_dir)
    return {
        "study": study.study_id,
        "records": records,
        "summary": summary,
        "tables": tables,
        "stop_reason": stop_reason,
        "budget": load_budget(budget_path),
    }
