"""Build campaign timing, cost, and agreement tables from run records."""

from __future__ import annotations

import csv
import json
import statistics
from pathlib import Path
from typing import Any

from vcfd.campaign.constants import (
    GPU_MODE,
    HEADLINE_CPU_MODE,
    HOURLY_USD,
    PRICE_AS_OF,
    PRICE_NOTE,
    PRICE_REGION,
    SERIAL_CPU_MODE,
)

RUN_FIELDS = [
    "study",
    "mesh_level",
    "cells",
    "mode",
    "repeat",
    "mesh_time_sec",
    "solve_time_sec",
    "iterations",
    "converged",
    "stop_reason",
    "offload_confirmed",
    "peak_gpu_utilization_pct",
    "peak_vram_mib",
    "delta_p_pa",
    "delta_p_developed_pa",
    "delta_p_analytical_pa",
    "delta_p_developed_rel_error",
    "u_max_m_s",
]


def median_and_range(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"median": None, "min": None, "max": None, "n": 0}
    return {
        "median": float(statistics.median(values)),
        "min": float(min(values)),
        "max": float(max(values)),
        "n": len(values),
    }


def cost_usd(seconds: float, hourly_usd: float = HOURLY_USD) -> float:
    return hourly_usd * (seconds / 3600.0)


def load_run_records(root: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in sorted(root.rglob("run.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            records.append(data)
    return records


def _group_key(record: dict[str, Any]) -> tuple[str, str, str]:
    return (str(record["study"]), str(record["mesh_level"]), str(record["mode"]))


def summarize_runs(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Median and range per study, mesh, and mode. Speedup uses 4-rank CPU."""
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for record in records:
        grouped.setdefault(_group_key(record), []).append(record)

    rows: list[dict[str, Any]] = []
    by_mesh: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    for (study, mesh, mode), items in sorted(grouped.items()):
        solve_times = [
            float(item["solve_time_sec"])
            for item in items
            if item.get("solve_time_sec") is not None and item.get("converged")
        ]
        mesh_times = [
            float(item["mesh_time_sec"])
            for item in items
            if item.get("mesh_time_sec") is not None
        ]
        iterations = [
            float(item["iterations"])
            for item in items
            if item.get("iterations") is not None and item.get("converged")
        ]
        solve = median_and_range(solve_times)
        mesh_stat = median_and_range(mesh_times)
        iter_stat = median_and_range(iterations)
        cells = next((item.get("cells") for item in items if item.get("cells")), None)
        offload_values = [
            bool(item.get("offload_confirmed"))
            for item in items
            if mode == GPU_MODE
        ]
        peak_util = [
            float(item["peak_gpu_utilization_pct"])
            for item in items
            if item.get("peak_gpu_utilization_pct") is not None
        ]
        peak_vram = [
            float(item["peak_vram_mib"])
            for item in items
            if item.get("peak_vram_mib") is not None
        ]
        median_solve = solve["median"]
        row = {
            "study": study,
            "mesh_level": mesh,
            "cells": cells,
            "mode": mode,
            "repeats": len(items),
            "converged_repeats": sum(1 for item in items if item.get("converged")),
            "mesh_time_sec": mesh_stat,
            "solve_time_sec": solve,
            "iterations": iter_stat,
            "cost_usd_per_converged_solve": (
                cost_usd(float(median_solve)) if median_solve is not None else None
            ),
            "offload_confirmed": all(offload_values) if offload_values else None,
            "peak_gpu_utilization_pct": max(peak_util) if peak_util else None,
            "peak_vram_mib": max(peak_vram) if peak_vram else None,
            "stop_reasons": sorted(
                {str(item.get("stop_reason")) for item in items if item.get("stop_reason")}
            ),
        }
        rows.append(row)
        by_mesh.setdefault((study, mesh), {})[mode] = row

    for row in rows:
        peers = by_mesh[(row["study"], row["mesh_level"])]
        gpu = peers.get(GPU_MODE)
        headline = peers.get(HEADLINE_CPU_MODE)
        serial = peers.get(SERIAL_CPU_MODE)
        gpu_solve = (gpu or {}).get("solve_time_sec", {}).get("median")
        headline_solve = (headline or {}).get("solve_time_sec", {}).get("median")
        serial_solve = (serial or {}).get("solve_time_sec", {}).get("median")
        row["speedup_vs_cpu_parallel"] = (
            float(headline_solve) / float(gpu_solve)
            if row["mode"] == GPU_MODE and headline_solve and gpu_solve
            else None
        )
        row["speedup_vs_cpu_serial"] = (
            float(serial_solve) / float(gpu_solve)
            if row["mode"] == GPU_MODE and serial_solve and gpu_solve
            else None
        )

    agreement = _agreement(records)
    return {
        "hourly_usd": HOURLY_USD,
        "price_as_of": PRICE_AS_OF,
        "price_region": PRICE_REGION,
        "price_note": PRICE_NOTE,
        "headline_baseline": HEADLINE_CPU_MODE,
        "rows": rows,
        "agreement": agreement,
        "n_runs": len(records),
    }


def _agreement(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str], dict[str, list[dict[str, Any]]]] = {}
    for record in records:
        if not record.get("converged"):
            continue
        key = (str(record["study"]), str(record["mesh_level"]))
        grouped.setdefault(key, {}).setdefault(str(record["mode"]), []).append(record)
    rows: list[dict[str, Any]] = []
    for (study, mesh), modes in sorted(grouped.items()):
        cpu = modes.get(HEADLINE_CPU_MODE) or modes.get(SERIAL_CPU_MODE) or []
        gpu = modes.get(GPU_MODE) or []
        if not cpu or not gpu:
            continue
        cpu_dp = _median_field(cpu, "delta_p_pa")
        gpu_dp = _median_field(gpu, "delta_p_pa")
        cpu_dev = _median_field(cpu, "delta_p_developed_pa")
        gpu_dev = _median_field(gpu, "delta_p_developed_pa")
        analytical = _median_field(cpu, "delta_p_analytical_pa") or _median_field(
            gpu, "delta_p_analytical_pa"
        )
        cpu_u = _median_field(cpu, "u_max_m_s")
        gpu_u = _median_field(gpu, "u_max_m_s")
        rows.append(
            {
                "study": study,
                "mesh_level": mesh,
                "cpu_delta_p_pa": cpu_dp,
                "gpu_delta_p_pa": gpu_dp,
                "delta_p_rel_diff": _rel_diff(cpu_dp, gpu_dp),
                "cpu_delta_p_developed_pa": cpu_dev,
                "gpu_delta_p_developed_pa": gpu_dev,
                "delta_p_analytical_pa": analytical,
                "cpu_delta_p_developed_rel_error": _rel_diff(cpu_dev, analytical),
                "gpu_delta_p_developed_rel_error": _rel_diff(gpu_dev, analytical),
                "cpu_u_max_m_s": cpu_u,
                "gpu_u_max_m_s": gpu_u,
                "u_max_rel_diff": _rel_diff(cpu_u, gpu_u),
            }
        )
    return rows


def _median_field(items: list[dict[str, Any]], field: str) -> float | None:
    values = [float(item[field]) for item in items if item.get(field) is not None]
    if not values:
        return None
    return float(statistics.median(values))


def _rel_diff(left: float | None, right: float | None) -> float | None:
    if left is None or right is None:
        return None
    scale = max(abs(left), abs(right), 1e-12)
    return abs(left - right) / scale


def write_tables(summary: dict[str, Any], out_dir: Path) -> dict[str, str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "timing.csv"
    md_path = out_dir / "timing.md"
    json_path = out_dir / "timing.json"
    json_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "study",
                "mesh_level",
                "cells",
                "mode",
                "repeats",
                "converged_repeats",
                "mesh_time_median_sec",
                "solve_time_median_sec",
                "solve_time_min_sec",
                "solve_time_max_sec",
                "iterations_median",
                "speedup_vs_cpu_parallel",
                "speedup_vs_cpu_serial",
                "cost_usd_per_converged_solve",
                "offload_confirmed",
                "peak_gpu_utilization_pct",
                "peak_vram_mib",
            ],
        )
        writer.writeheader()
        for row in summary["rows"]:
            writer.writerow(
                {
                    "study": row["study"],
                    "mesh_level": row["mesh_level"],
                    "cells": row["cells"],
                    "mode": row["mode"],
                    "repeats": row["repeats"],
                    "converged_repeats": row["converged_repeats"],
                    "mesh_time_median_sec": row["mesh_time_sec"]["median"],
                    "solve_time_median_sec": row["solve_time_sec"]["median"],
                    "solve_time_min_sec": row["solve_time_sec"]["min"],
                    "solve_time_max_sec": row["solve_time_sec"]["max"],
                    "iterations_median": row["iterations"]["median"],
                    "speedup_vs_cpu_parallel": row["speedup_vs_cpu_parallel"],
                    "speedup_vs_cpu_serial": row["speedup_vs_cpu_serial"],
                    "cost_usd_per_converged_solve": row["cost_usd_per_converged_solve"],
                    "offload_confirmed": row["offload_confirmed"],
                    "peak_gpu_utilization_pct": row["peak_gpu_utilization_pct"],
                    "peak_vram_mib": row["peak_vram_mib"],
                }
            )
    md_path.write_text(render_markdown(summary), encoding="utf-8")
    return {"csv": str(csv_path), "markdown": str(md_path), "json": str(json_path)}


def render_markdown(summary: dict[str, Any]) -> str:
    lines = [
        "# Campaign timing",
        "",
        f"Hourly rate: ${summary['hourly_usd']:.4f} "
        f"({summary['price_region']}, as of {summary['price_as_of']}).",
        summary["price_note"],
        f"Headline speedup uses the {summary['headline_baseline']} baseline.",
        "",
        "| Study | Mesh | Cells | Mode | Repeats | Mesh s | Solve s (median, range) | "
        "Iters | Speedup vs 4-rank | Speedup vs serial | Cost USD | Offload | GPU % | VRAM MiB |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in summary["rows"]:
        solve = row["solve_time_sec"]
        solve_text = _fmt_range(solve)
        lines.append(
            "| {study} | {mesh} | {cells} | {mode} | {repeats} | {mesh_s} | {solve} | "
            "{iters} | {sp} | {ss} | {cost} | {off} | {util} | {vram} |".format(
                study=row["study"],
                mesh=row["mesh_level"],
                cells=row["cells"] if row["cells"] is not None else "",
                mode=row["mode"],
                repeats=f"{row['converged_repeats']}/{row['repeats']}",
                mesh_s=_fmt(row["mesh_time_sec"]["median"]),
                solve=solve_text,
                iters=_fmt(row["iterations"]["median"]),
                sp=_fmt(row["speedup_vs_cpu_parallel"]),
                ss=_fmt(row["speedup_vs_cpu_serial"]),
                cost=_fmt(row["cost_usd_per_converged_solve"], digits=4),
                off="" if row["offload_confirmed"] is None else str(row["offload_confirmed"]),
                util=_fmt(row["peak_gpu_utilization_pct"]),
                vram=_fmt(row["peak_vram_mib"]),
            )
        )
    if summary["agreement"]:
        lines.extend(
            [
                "",
                "## CPU vs GPU agreement",
                "",
                "| Study | Mesh | CPU dp | GPU dp | dp rel | "
                "CPU developed dp | GPU developed dp | analytical dp | "
                "CPU Umax | GPU Umax | U rel |",
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for row in summary["agreement"]:
            lines.append(
                (
                    "| {study} | {mesh} | {cdp} | {gdp} | {dpr} | "
                    "{cdev} | {gdev} | {an} | {cu} | {gu} | {ur} |"
                ).format(
                    study=row["study"],
                    mesh=row["mesh_level"],
                    cdp=_fmt(row["cpu_delta_p_pa"]),
                    gdp=_fmt(row["gpu_delta_p_pa"]),
                    dpr=_fmt(row["delta_p_rel_diff"], digits=4),
                    cdev=_fmt(row.get("cpu_delta_p_developed_pa")),
                    gdev=_fmt(row.get("gpu_delta_p_developed_pa")),
                    an=_fmt(row.get("delta_p_analytical_pa")),
                    cu=_fmt(row["cpu_u_max_m_s"]),
                    gu=_fmt(row["gpu_u_max_m_s"]),
                    ur=_fmt(row["u_max_rel_diff"], digits=4),
                )
            )
    lines.append("")
    return "\n".join(lines)


def _fmt(value: float | None, digits: int = 3) -> str:
    if value is None:
        return ""
    return f"{value:.{digits}g}"


def _fmt_range(stat: dict[str, Any]) -> str:
    if stat.get("median") is None:
        return ""
    return f"{_fmt(stat['median'])} ({_fmt(stat['min'])}–{_fmt(stat['max'])})"
