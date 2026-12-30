"""Client handoff notes and a self-contained REPORT.pdf for archived results.

HANDOFF.md and REPORT.pdf are written into the compact archive directory.
Missing analysis files degrade to notes. PDF generation is pure Python and
does not call WeasyPrint, wkhtmltopdf, Chrome, or LaTeX.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

OPENFOAM_VERSION = "v2506"
NON_PE_DISCLAIMER = (
    "CFD simulation and modeling services — not licensed Professional "
    "Engineering (PE) design sign-off"
)
HANDOFF_NAME = "HANDOFF.md"
REPORT_NAME = "REPORT.pdf"

_PAGE_WIDTH = 612
_PAGE_HEIGHT = 792
_LEFT = 54
_TOP = 738
_BOTTOM = 54
_BODY_SIZE = 10
_HEADING_SIZE = 13
_TITLE_SIZE = 16
_LEADING = 13
_WRAP_CHARS = 88


def write_client_deliverables(
    dest_dir: Path,
    *,
    case_dir: Path,
    project_name: str,
    case_name: str,
    run_label: str,
    run_date: str,
    summary_notes: str = "",
    included_files: list[str] | None = None,
    package_command: str | None = None,
) -> dict[str, str]:
    """Write HANDOFF.md and REPORT.pdf into ``dest_dir``. Returns their names."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    context = collect_handoff_context(
        dest_dir,
        case_dir=case_dir,
        project_name=project_name,
        case_name=case_name,
        run_label=run_label,
        run_date=run_date,
        summary_notes=summary_notes,
        included_files=included_files or [],
        package_command=package_command,
    )
    handoff_path = dest_dir / HANDOFF_NAME
    report_path = dest_dir / REPORT_NAME
    handoff_path.write_text(render_handoff_md(context), encoding="utf-8")
    report_path.write_bytes(render_report_pdf(context))
    return {"handoff_md": HANDOFF_NAME, "report_pdf": REPORT_NAME}


def collect_handoff_context(
    dest_dir: Path,
    *,
    case_dir: Path,
    project_name: str,
    case_name: str,
    run_label: str,
    run_date: str,
    summary_notes: str,
    included_files: list[str],
    package_command: str | None = None,
) -> dict[str, Any]:
    """Gather metrics from archived files, falling back to the source case."""
    notes: list[str] = []
    mesh_json = _first_file(dest_dir, case_dir, "analysis/mesh_convergence.json")
    check_mesh_log = _first_file(dest_dir, case_dir, "log.checkMesh")
    validation_path = _first_file(dest_dir, case_dir, "validation.json")
    summary_path = _first_file(dest_dir, case_dir, "validation_summary.json")
    results_md = _first_file(dest_dir, case_dir, "RESULTS.md")
    vcfd_json = _first_file(dest_dir, case_dir, "vcfd.json")
    job_json = _first_file(dest_dir, case_dir, "job.json")

    mesh_payload = _load_json(mesh_json) if mesh_json else None
    validation = _load_json(validation_path) if validation_path else None
    if validation is None and summary_path is not None:
        validation = _metrics_from_summary(_load_json(summary_path))
    vcfd = _load_json(vcfd_json) if vcfd_json else None
    job = _load_json(job_json) if job_json else None

    solver = _solver_name(vcfd, job)
    mesh = _mesh_metrics(mesh_payload, check_mesh_log, notes)
    convergence = _convergence_metrics(mesh_payload, notes)
    quantitative = _quantitative_metrics(validation, notes)
    inventory = _artifact_inventory(dest_dir, included_files)
    results_excerpt = _results_excerpt(results_md, notes)

    if mesh_json is None:
        notes.append("analysis/mesh_convergence.json was not present.")
    if check_mesh_log is None:
        notes.append("log.checkMesh was not present.")
    if validation_path is None and summary_path is None:
        notes.append("validation.json was not present.")
    elif validation_path is None:
        notes.append(
            "validation.json was not present; quantitative metrics came from "
            "validation_summary.json."
        )
    if results_md is None:
        notes.append("RESULTS.md was not present when the handoff was written.")

    return {
        "project_name": project_name,
        "case_name": case_name,
        "run_label": run_label,
        "run_date": run_date,
        "summary_notes": summary_notes.strip(),
        "solver": solver,
        "openfoam_version": OPENFOAM_VERSION,
        "mesh": mesh,
        "convergence": convergence,
        "quantitative": quantitative,
        "inventory": inventory,
        "results_excerpt": results_excerpt,
        "notes": notes,
        "disclaimer": NON_PE_DISCLAIMER,
        "package_command": package_command
        or f"./scripts/package_client_case.sh cases/workspace/{case_name}",
    }


def render_handoff_md(context: dict[str, Any]) -> str:
    mesh = context["mesh"]
    conv = context["convergence"]
    quant = context["quantitative"]
    inventory = context["inventory"]
    lines = [
        f"# Client handoff — {context['project_name']}",
        "",
        f"Run `{context['run_label']}` on `{context['run_date']}` "
        f"from case `{context['case_name']}`.",
        "",
        "## Run and case overview",
        "",
        f"- Project: `{context['project_name']}`",
        f"- Source case: `{context['case_name']}`",
        f"- Run label: `{context['run_label']}`",
        f"- Run date: `{context['run_date']}`",
        f"- Solver: `{context['solver']}`",
        f"- OpenFOAM version: `{context['openfoam_version']}`",
        "",
        "## Mesh and convergence summary",
        "",
        *_mesh_lines(mesh),
        *_convergence_lines(conv),
        "",
        "## Quantitative results",
        "",
        *_quantitative_lines(quant),
        "",
        "## Included deliverables",
        "",
        f"- Report PDF: `{REPORT_NAME}`"
        if inventory["report_pdf"]
        else "- Report PDF: not present",
        *_inventory_group("CSV files", inventory["csvs"]),
        *_inventory_group("ParaView PNGs", inventory["pngs"]),
        *_inventory_group("Mesh and convergence proof", inventory["mesh_proof"]),
        *_inventory_group("Mass-flux .dat files", inventory["dat_files"]),
        "",
        "## Reproducible case archive",
        "",
        "Package a client OpenFOAM case and mesh archive with:",
        "",
        "```bash",
        context.get("package_command")
        or f"./scripts/package_client_case.sh cases/workspace/{context['case_name']}",
        "```",
        "",
        "Default format is `.tar.zst` when `zstd` is installed, otherwise `.tar.gz`.",
        "The archive includes `0/` or `0.orig/`, `constant/`, `system/`, and optional",
        "`analysis/` and `renders/`. Reusable vCFD automation and AI scripts stay",
        "vCFD intellectual property and are not included in the client archive.",
        "",
    ]
    if context["summary_notes"]:
        lines.extend(["## Notes", "", context["summary_notes"], ""])
    if context["results_excerpt"]:
        lines.extend(["## RESULTS.md excerpt", "", context["results_excerpt"], ""])
    if context["notes"]:
        lines.extend(["## Missing or incomplete inputs", ""])
        for note in context["notes"]:
            lines.append(f"- {note}")
        lines.append("")
    lines.extend(
        [
            "## Disclaimer",
            "",
            context["disclaimer"] + ".",
            "",
            "This handoff documents CFD simulation and modeling results. It is not",
            "a licensed professional engineering stamp or design sign-off.",
            "",
        ]
    )
    return "\n".join(lines)


def render_report_pdf(context: dict[str, Any]) -> bytes:
    """Return a valid PDF 1.4 document summarizing the archived run."""
    pages = _layout_report_pages(context)
    return _build_pdf(pages)


def _layout_report_pages(context: dict[str, Any]) -> list[list[tuple[str, int, bool]]]:
    """Each item is (text, font_size, is_heading)."""
    mesh = context["mesh"]
    conv = context["convergence"]
    quant = context["quantitative"]
    inventory = context["inventory"]
    blocks: list[tuple[str, int, bool]] = [
        ("vCFD CFD Simulation Report", _TITLE_SIZE, True),
        (f"{context['project_name']} / {context['case_name']}", _HEADING_SIZE, True),
        ("", _BODY_SIZE, False),
        ("Simulation setup", _HEADING_SIZE, True),
        (f"Project: {context['project_name']}", _BODY_SIZE, False),
        (f"Source case: {context['case_name']}", _BODY_SIZE, False),
        (f"Run label: {context['run_label']}", _BODY_SIZE, False),
        (f"Run date: {context['run_date']}", _BODY_SIZE, False),
        (f"Solver: {context['solver']}", _BODY_SIZE, False),
        (f"OpenFOAM version: {context['openfoam_version']}", _BODY_SIZE, False),
        ("", _BODY_SIZE, False),
        ("Key quantitative results", _HEADING_SIZE, True),
    ]
    for line in _quantitative_lines(quant):
        blocks.append((_strip_md(line), _BODY_SIZE, False))
    blocks.extend(
        [
            ("", _BODY_SIZE, False),
            ("Mesh and convergence metrics", _HEADING_SIZE, True),
        ]
    )
    for line in _mesh_lines(mesh) + _convergence_lines(conv):
        blocks.append((_strip_md(line), _BODY_SIZE, False))
    blocks.extend(
        [
            ("", _BODY_SIZE, False),
            ("Artifact inventory", _HEADING_SIZE, True),
            (
                f"Report PDF: {REPORT_NAME}"
                if inventory["report_pdf"]
                else "Report PDF: not present",
                _BODY_SIZE,
                False,
            ),
        ]
    )
    for label, items in (
        ("CSV files", inventory["csvs"]),
        ("ParaView PNGs", inventory["pngs"]),
        ("Mesh and convergence proof", inventory["mesh_proof"]),
        ("Mass-flux .dat files", inventory["dat_files"]),
    ):
        if items:
            blocks.append((f"{label}:", _BODY_SIZE, False))
            for name in items:
                blocks.append((f"  {name}", _BODY_SIZE, False))
        else:
            blocks.append((f"{label}: none archived", _BODY_SIZE, False))
    if context["notes"]:
        blocks.extend([("", _BODY_SIZE, False), ("Notes", _HEADING_SIZE, True)])
        for note in context["notes"]:
            blocks.append((note, _BODY_SIZE, False))
    blocks.extend(
        [
            ("", _BODY_SIZE, False),
            ("Disclaimer", _HEADING_SIZE, True),
            (context["disclaimer"] + ".", _BODY_SIZE, False),
            (
                "This report documents CFD simulation and modeling results.",
                _BODY_SIZE,
                False,
            ),
        ]
    )

    pages: list[list[tuple[str, int, bool]]] = [[]]
    y = _TOP
    for text, size, heading in blocks:
        wrapped = _wrap_text(text, _WRAP_CHARS if size <= _BODY_SIZE else 70) or [""]
        needed = _LEADING * len(wrapped) + (4 if heading else 0)
        if y - needed < _BOTTOM and pages[-1]:
            pages.append([])
            y = _TOP
        for piece in wrapped:
            pages[-1].append((piece, size, heading))
            y -= _LEADING if size <= _BODY_SIZE else _LEADING + 2
        if heading:
            y -= 2
    return pages


def _build_pdf(pages: list[list[tuple[str, int, bool]]]) -> bytes:
    if not pages:
        pages = [[("vCFD CFD Simulation Report", _TITLE_SIZE, True)]]
    objects: list[bytes] = []

    def add(obj: bytes) -> int:
        objects.append(obj)
        return len(objects)

    font_id = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_ids: list[int] = []
    content_ids: list[int] = []
    for page in pages:
        stream = _page_stream(page)
        content_ids.append(
            add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        )
        page_ids.append(0)  # filled after pages object id is known

    pages_id = add(b"<< /Type /Pages /Kids [] /Count 0 >>")
    for index, content_id in enumerate(content_ids):
        page_obj = (
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {_PAGE_WIDTH} {_PAGE_HEIGHT}] "
            f"/Contents {content_id} 0 R /Resources << /Font << /F1 {font_id} 0 R >> >> >>"
        ).encode("ascii")
        page_ids[index] = add(page_obj)
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode(
        "ascii"
    )
    catalog_id = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii"))

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{index} 0 obj\n".encode("ascii"))
        out.extend(obj)
        out.extend(b"\nendobj\n")
    xref_at = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    out.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\n"
            f"startxref\n{xref_at}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(out)


def _page_stream(page: list[tuple[str, int, bool]]) -> bytes:
    commands = ["BT"]
    y = _TOP
    for text, size, heading in page:
        commands.append(f"/F1 {size} Tf")
        commands.append(f"1 0 0 1 {_LEFT} {y} Tm")
        commands.append(f"({_escape_pdf_text(text)}) Tj")
        y -= _LEADING if size <= _BODY_SIZE else _LEADING + 2
        if heading:
            y -= 2
    commands.append("ET")
    return "\n".join(commands).encode("latin-1", "replace")


def _escape_pdf_text(text: str) -> str:
    cleaned = (
        text.replace("—", "--")
        .replace("–", "-")
        .replace("’", "'")
        .replace("“", '"')
        .replace("”", '"')
        .replace("×", "x")
    )
    cleaned = cleaned.encode("latin-1", "replace").decode("latin-1")
    return cleaned.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap_text(text: str, width: int) -> list[str]:
    if text == "":
        return [""]
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        trial = f"{current} {word}"
        if len(trial) <= width:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _first_file(dest_dir: Path, case_dir: Path, relative: str) -> Path | None:
    for root in (dest_dir, case_dir):
        path = root / relative
        if path.is_file():
            return path
    return None


def _load_json(path: Path | None) -> dict[str, Any] | None:
    if path is None or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _solver_name(vcfd: dict[str, Any] | None, job: dict[str, Any] | None) -> str:
    if vcfd and isinstance(vcfd.get("solver"), str) and vcfd["solver"].strip():
        return vcfd["solver"].strip()
    if job:
        meta = job.get("meta") if isinstance(job.get("meta"), dict) else {}
        solver = meta.get("solver")
        if isinstance(solver, str) and solver.strip():
            return solver.strip()
    return "unknown"


def _mesh_metrics(
    mesh_payload: dict[str, Any] | None,
    check_mesh_log: Path | None,
    notes: list[str],
) -> dict[str, Any]:
    mesh = {
        "present": False,
        "passed": None,
        "cells": None,
        "max_non_orthogonality": None,
        "source": None,
    }
    if mesh_payload and isinstance(mesh_payload.get("check_mesh"), dict):
        block = mesh_payload["check_mesh"]
        mesh.update(
            {
                "present": bool(block.get("present")),
                "passed": block.get("passed"),
                "cells": block.get("cells"),
                "max_non_orthogonality": block.get("max_non_orthogonality"),
                "source": "analysis/mesh_convergence.json",
            }
        )
        if mesh["present"]:
            return mesh
    if check_mesh_log is not None:
        text = check_mesh_log.read_text(encoding="utf-8", errors="replace")
        mesh["present"] = True
        mesh["passed"] = "Mesh OK" in text and "FOAM FATAL" not in text
        mesh["cells"] = _cells_from_log(text)
        mesh["max_non_orthogonality"] = _non_ortho_from_log(text)
        mesh["source"] = "log.checkMesh"
        return mesh
    notes.append("Mesh metrics were not available from mesh_convergence.json or log.checkMesh.")
    return mesh


def _convergence_metrics(mesh_payload: dict[str, Any] | None, notes: list[str]) -> dict[str, Any]:
    empty = {
        "iterations": None,
        "converged": None,
        "final_residuals": None,
        "residuals_meet_control": None,
        "continuity": None,
        "mass_balance": None,
        "source": None,
    }
    if not mesh_payload:
        notes.append("Convergence metrics were not available from mesh_convergence.json.")
        return empty
    return {
        "iterations": mesh_payload.get("iterations"),
        "converged": mesh_payload.get("converged"),
        "final_residuals": mesh_payload.get("final_residuals"),
        "residuals_meet_control": mesh_payload.get("residuals_meet_control"),
        "continuity": mesh_payload.get("continuity"),
        "mass_balance": mesh_payload.get("mass_balance"),
        "source": "analysis/mesh_convergence.json",
    }


def _metrics_from_summary(summary: dict[str, Any] | None) -> dict[str, Any] | None:
    if not summary:
        return None
    u_max = summary.get("u_max") if isinstance(summary.get("u_max"), dict) else {}
    drop = summary.get("pressure_drop") if isinstance(summary.get("pressure_drop"), dict) else {}
    return {
        "summary": summary.get("summary"),
        "data": {
            "validating": summary.get("validating"),
            "u_max_rel_error": u_max.get("rel_error"),
            "delta_p_rel_error": drop.get("rel_error"),
            "delta_p_sampled_pa": drop.get("sampled_pa"),
            "delta_p_analytical_pa": drop.get("analytical_pa"),
        },
        "source": "validation_summary.json",
    }


def _quantitative_metrics(validation: dict[str, Any] | None, notes: list[str]) -> dict[str, Any]:
    empty = {
        "summary": None,
        "validating": None,
        "u_max_rel_error": None,
        "delta_p_rel_error": None,
        "delta_p_sampled_pa": None,
        "delta_p_analytical_pa": None,
        "source": None,
    }
    if not validation:
        notes.append("Quantitative validation metrics were not available.")
        return empty
    data = validation.get("data") if isinstance(validation.get("data"), dict) else validation
    summary = validation.get("summary")
    return {
        "summary": summary.strip() if isinstance(summary, str) and summary.strip() else None,
        "validating": data.get("validating"),
        "u_max_rel_error": data.get("u_max_rel_error"),
        "delta_p_rel_error": data.get("delta_p_rel_error"),
        "delta_p_sampled_pa": data.get("delta_p_sampled_pa"),
        "delta_p_analytical_pa": data.get("delta_p_analytical_pa"),
        "source": validation.get("source") or "validation.json",
    }


def _artifact_inventory(dest_dir: Path, included_files: list[str]) -> dict[str, Any]:
    names = set(included_files)
    if dest_dir.is_dir():
        for path in dest_dir.rglob("*"):
            if path.is_file():
                names.add(str(path.relative_to(dest_dir)))
    csvs = sorted(name for name in names if name.endswith(".csv"))
    pngs = sorted(name for name in names if name.endswith(".png"))
    dat_files = sorted(name for name in names if name.endswith(".dat"))
    mesh_proof = sorted(
        name
        for name in names
        if name in {"log.checkMesh", "analysis/mesh_convergence.json", "RESULTS.md"}
        or name.endswith("mesh_convergence.json")
    )
    return {
        "report_pdf": True,
        "csvs": csvs,
        "pngs": pngs,
        "dat_files": dat_files,
        "mesh_proof": mesh_proof,
        "all": sorted(names),
    }


def _results_excerpt(results_md: Path | None, notes: list[str]) -> str:
    if results_md is None:
        return ""
    try:
        text = results_md.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        notes.append("RESULTS.md could not be read.")
        return ""
    lines = text.splitlines()[:24]
    return "\n".join(lines)


def _mesh_lines(mesh: dict[str, Any]) -> list[str]:
    if not mesh.get("present"):
        return ["- checkMesh: not available"]
    passed = mesh.get("passed")
    status = "passed" if passed is True else ("failed" if passed is False else "unknown")
    lines = [f"- checkMesh: {status}"]
    if mesh.get("cells") is not None:
        lines.append(f"- cells: `{mesh['cells']}`")
    if mesh.get("max_non_orthogonality") is not None:
        lines.append(f"- max non-orthogonality: `{mesh['max_non_orthogonality']}`")
    if mesh.get("source"):
        lines.append(f"- mesh source: `{mesh['source']}`")
    return lines


def _convergence_lines(conv: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    if conv.get("iterations") is not None:
        lines.append(f"- iterations: `{conv['iterations']}`")
    if conv.get("converged") is not None:
        lines.append(f"- solver converged: `{conv['converged']}`")
    residuals = conv.get("final_residuals")
    if isinstance(residuals, dict) and residuals:
        rendered = ", ".join(f"{key}={value}" for key, value in residuals.items())
        lines.append(f"- final residuals: {rendered}")
    if conv.get("residuals_meet_control") is not None:
        lines.append(f"- residuals meet residualControl: `{conv['residuals_meet_control']}`")
    continuity = conv.get("continuity")
    if isinstance(continuity, dict):
        lines.append(
            "- last continuity: "
            f"local `{continuity.get('local')}`, global `{continuity.get('global')}`, "
            f"cumulative `{continuity.get('cumulative')}`"
        )
    mass = conv.get("mass_balance")
    if isinstance(mass, dict):
        if mass.get("relative") is not None:
            lines.append(
                f"- mass balance relative imbalance: `{mass.get('relative')}` "
                f"(inlet `{mass.get('inlet_phi')}`, outlet `{mass.get('outlet_phi')}`)"
            )
        elif mass.get("note"):
            lines.append(f"- mass balance: {mass['note']}")
    if not lines:
        lines.append("- convergence metrics: not available")
    return lines


def _quantitative_lines(quant: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    if quant.get("summary"):
        lines.append(f"- validation summary: {quant['summary']}")
    for key in (
        "validating",
        "u_max_rel_error",
        "delta_p_rel_error",
        "delta_p_sampled_pa",
        "delta_p_analytical_pa",
    ):
        if quant.get(key) is not None:
            lines.append(f"- {key}: `{quant[key]}`")
    if not lines:
        lines.append("- quantitative results: not available")
    return lines


def _inventory_group(label: str, items: list[str]) -> list[str]:
    if not items:
        return [f"- {label}: none archived"]
    lines = [f"- {label}:"]
    for name in items:
        lines.append(f"  - `{name}`")
    return lines


def _strip_md(line: str) -> str:
    return line.replace("`", "").lstrip("- ").strip()


def _cells_from_log(text: str) -> int | None:
    for raw in text.splitlines():
        line = raw.strip()
        if line.lower().startswith("cells:"):
            token = line.split(":", 1)[1].strip().split()[0]
            try:
                return int(token)
            except ValueError:
                return None
    return None


def _non_ortho_from_log(text: str) -> float | None:
    marker = "Max non-orthogonality ="
    for raw in text.splitlines():
        if marker in raw:
            token = raw.split("=", 1)[1].strip().split()[0]
            try:
                return float(token)
            except ValueError:
                return None
    return None
