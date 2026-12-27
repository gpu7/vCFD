"""Tandem-cylinder template: create, mesh, and solve through the mock tools."""

from __future__ import annotations

import re
import time
from pathlib import Path

from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.mcp_server.cases import list_templates

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "cases" / "templates"
TEMPLATE = TEMPLATES / "tandem_cylinders"


def _setup(tmp_path: Path) -> None:
    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=TEMPLATES,
        jobs_root=tmp_path / "jobs",
        openfoam_mode=OpenFOAMMode.MOCK,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
    )
    settings.ensure_dirs()
    srv._init(settings)


def test_tandem_template_is_listed() -> None:
    assert "tandem_cylinders" in list_templates(TEMPLATES)


def test_blockmesh_dict_is_closed() -> None:
    text = (TEMPLATE / "system" / "blockMeshDict").read_text(encoding="utf-8")
    vertices = re.findall(r"^\s+\([-+0-9.]+ [-+0-9.]+ [-+0-9.]+\)", text, re.M)
    assert len(vertices) == 108
    n_verts = len(vertices)
    for raw in re.findall(r"hex \(([^)]+)\)", text):
        ids = [int(part) for part in raw.split()]
        assert len(ids) == 8
        assert all(0 <= i < n_verts for i in ids)
    arcs = re.findall(r"^\s+arc (\d+) (\d+)", text, re.M)
    assert len(arcs) == 32
    for a, b in arcs:
        assert 0 <= int(a) < n_verts
        assert 0 <= int(b) < n_verts
    for name in (
        "inlet",
        "outlet",
        "top",
        "bottom",
        "upstreamCylinder",
        "downstreamCylinder",
        "front",
        "back",
    ):
        assert re.search(rf"^\s+{name}\s*$", text, re.M)


def test_create_mesh_and_solve_mock(tmp_path: Path) -> None:
    _setup(tmp_path)
    created = srv.create_case(
        name="tandem1",
        template="tandem_cylinders",
        classification="public_demo",
    )
    assert created["success"] is True
    assert "generate_mesh" in created["summary"]
    assert "start_solver" in created["summary"]

    case = tmp_path / "workspace" / "tandem1"
    meta = (case / "vcfd.json").read_text(encoding="utf-8")
    assert '"solver": "pimpleFoam"' in meta
    velocity = (case / "0" / "U").read_text(encoding="utf-8")
    assert "upstreamCylinder" in velocity
    assert "downstreamCylinder" in velocity

    meshed = srv.generate_mesh(case_name="tandem1", background=False)
    assert meshed["success"] is True

    started = srv.start_solver(case_name="tandem1")
    assert started["success"] is True
    job_id = started["job_id"]
    assert job_id
    assert started["data"]["meta"]["solver"] == "pimpleFoam"

    state = "queued"
    for _ in range(50):
        status = srv.get_job_status(job_id=job_id)
        state = status["data"].get("state")
        if state in {"finished", "failed", "stopped"}:
            break
        time.sleep(0.05)
    assert state == "finished"

    compared = srv.compare_to_analytical(case_name="tandem1")
    assert compared["success"] is False
