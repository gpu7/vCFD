"""HANDOFF.md content and pure-Python REPORT.pdf structure."""

from __future__ import annotations

from pathlib import Path

from vcfd.deliverables import (
    NON_PE_DISCLAIMER,
    collect_handoff_context,
    render_handoff_md,
    render_report_pdf,
    write_client_deliverables,
)


def test_write_client_deliverables_minimal(tmp_path: Path) -> None:
    dest = tmp_path / "bundle"
    case = tmp_path / "case"
    case.mkdir()
    written = write_client_deliverables(
        dest,
        case_dir=case,
        project_name="demo-project",
        case_name="bare_case",
        run_label="minimal",
        run_date="2026-12-24",
    )
    assert written["handoff_md"] == "HANDOFF.md"
    assert written["report_pdf"] == "REPORT.pdf"
    pdf = (dest / "REPORT.pdf").read_bytes()
    assert pdf.startswith(b"%PDF-")
    assert b"startxref" in pdf
    assert b"%%EOF" in pdf
    text = pdf.decode("latin-1")
    assert "bare_case" in text
    assert "Professional Engineering" in text
    handoff = (dest / "HANDOFF.md").read_text(encoding="utf-8")
    assert NON_PE_DISCLAIMER in handoff
    assert "package_client_case.sh" in handoff


def test_report_pdf_includes_metrics_when_present(tmp_path: Path) -> None:
    dest = tmp_path / "bundle"
    case = tmp_path / "case"
    dest.mkdir()
    case.mkdir()
    (dest / "vcfd.json").write_text('{"solver": "simpleFoam"}\n', encoding="utf-8")
    (dest / "log.checkMesh").write_text("cells: 400\nMesh OK.\n", encoding="utf-8")
    context = collect_handoff_context(
        dest,
        case_dir=case,
        project_name="demo-project",
        case_name="pipe_demo",
        run_label="voice_run",
        run_date="2026-12-24",
        summary_notes="",
        included_files=["log.checkMesh", "vcfd.json"],
    )
    pdf = render_report_pdf(context)
    assert pdf.startswith(b"%PDF-")
    decoded = pdf.decode("latin-1")
    assert "simpleFoam" in decoded
    assert "400" in decoded
    handoff = render_handoff_md(context)
    assert "simpleFoam" in handoff
    assert "400" in handoff
