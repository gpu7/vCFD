"""Public demo classification, client storage, fail-closed mapping, publication guards."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from vcfd.archive import archive_case_results
from vcfd.case_access import resolve_working_case
from vcfd.classification import PRIVATE_CLIENT, PUBLIC_DEMO, classify_case, load_public_demos
from vcfd.clients import ClientConfigError, require_client_mapping
from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.publication import validate_repo_publication, validate_web_case_pages

REPO = Path(__file__).resolve().parents[1]
DEMOS = load_public_demos(REPO / "cases" / "public_demos.json")


def _settings(tmp_path: Path, **overrides: object) -> Settings:
    payload = {
        "cases_root": tmp_path / "workspace",
        "templates_root": REPO / "cases" / "templates",
        "projects_root": REPO / "cases" / "projects",
        "jobs_root": tmp_path / "jobs",
        "openfoam_mode": OpenFOAMMode.MOCK,
        "max_concurrent_jobs": 4,
        "default_job_timeout_sec": 60,
        "auto_open_paraview": False,
        "client_cases_root": tmp_path / "clients",
        "clients_config": tmp_path / "clients.json",
        "public_demos_file": REPO / "cases" / "public_demos.json",
        "s3_bucket": "vcfd-projects",
        "gpu_host": "openfoam-gpu.example.test",
    }
    payload.update(overrides)
    settings = Settings(**payload)  # type: ignore[arg-type]
    settings.ensure_dirs()
    srv._init(settings)
    return settings


def _write_clients(tmp_path: Path, *, bucket: str = "example-client-vcfd") -> Path:
    key = tmp_path / "example-client.pem"
    key.write_text("dummy-key\n", encoding="utf-8")
    config = {
        "clients": {
            "example-client": {
                "s3_bucket": bucket,
                "gpu_host": "gpu.example-client.invalid",
                "gpu_user": "ubuntu",
                "ssh_key": str(key),
                "cases_root": str(tmp_path / "clients" / "example-client"),
            }
        }
    }
    path = tmp_path / "clients.json"
    path.write_text(json.dumps(config) + "\n", encoding="utf-8")
    return path


def test_existing_public_projects_are_approved() -> None:
    for name in DEMOS.projects:
        project = REPO / "cases" / "projects" / name
        classified = classify_case(
            project,
            demos=DEMOS,
            projects_root=REPO / "cases" / "projects",
        )
        assert classified.publishable, name
        meta = json.loads((project / "vcfd.json").read_text(encoding="utf-8"))
        assert meta["classification"] == PUBLIC_DEMO
        assert meta["approved_public"] is True


def test_create_without_classification_fails_closed(tmp_path: Path) -> None:
    _settings(tmp_path)
    created = srv.create_case(name="full_test", template="hagen_poiseuille")
    assert created["success"] is False
    assert "Classify the case at creation" in created["summary"]
    assert not (tmp_path / "workspace" / "full_test").exists()


def test_create_public_demo_from_approved_template(tmp_path: Path) -> None:
    _settings(tmp_path)
    created = srv.create_case(
        name="full_test",
        template="hagen_poiseuille",
        classification="public_demo",
    )
    assert created["success"] is True
    assert created["data"]["classification"] == PUBLIC_DEMO
    meta = json.loads((tmp_path / "workspace" / "full_test" / "vcfd.json").read_text())
    assert meta["approved_public"] is True
    described = srv.describe_case(case_name="full_test")
    assert described["success"] is True


def test_create_from_approved_project_stays_public(tmp_path: Path) -> None:
    _settings(tmp_path)
    created = srv.create_case(
        name="channel0",
        project="laminar-pipe-flow-case0",
        classification="public_demo",
    )
    assert created["success"] is True
    assert created["data"]["classification"] == PUBLIC_DEMO
    assert (tmp_path / "workspace" / "channel0" / "system" / "controlDict").is_file()


def test_private_case_writes_outside_repo(tmp_path: Path) -> None:
    _write_clients(tmp_path)
    settings = _settings(tmp_path)
    created = srv.create_case(
        name="client_run",
        template="hagen_poiseuille",
        classification=PRIVATE_CLIENT,
        client_id="example-client",
    )
    assert created["success"] is True, created
    path = Path(created["data"]["path"])
    assert path.is_dir()
    assert REPO.resolve() not in path.resolve().parents
    assert not path.resolve().is_relative_to(REPO.resolve())
    assert not (settings.cases_root / "client_run").exists()
    meta = json.loads((path / "vcfd.json").read_text(encoding="utf-8"))
    assert meta["classification"] == PRIVATE_CLIENT
    assert meta["client_id"] == "example-client"
    found = resolve_working_case(settings, "client_run")
    assert found == path.resolve()
    described = srv.describe_case(case_name="client_run")
    assert described["success"] is True


def test_unknown_client_fails_closed(tmp_path: Path) -> None:
    _write_clients(tmp_path)
    _settings(tmp_path)
    created = srv.create_case(
        name="missing_client",
        template="hagen_poiseuille",
        classification=PRIVATE_CLIENT,
        client_id="unknown-client",
    )
    assert created["success"] is False
    assert "Unknown client" in created["summary"]
    assert not (tmp_path / "workspace" / "missing_client").exists()


def test_missing_mapping_field_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "clients.json"
    path.write_text(
        json.dumps({"clients": {"example-client": {"s3_bucket": "example-client-vcfd"}}})
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ClientConfigError, match="missing gpu_host"):
        require_client_mapping(
            "example-client",
            config_path=path,
            default_cases_root=tmp_path / "clients",
            repo_root=REPO,
            shared_bucket="vcfd-projects",
            shared_gpu_host="openfoam-gpu.example.test",
        )


def test_client_cannot_use_shared_bucket_or_host(tmp_path: Path) -> None:
    _write_clients(tmp_path, bucket="vcfd-projects")
    with pytest.raises(ClientConfigError, match="shared bucket"):
        require_client_mapping(
            "example-client",
            config_path=tmp_path / "clients.json",
            default_cases_root=tmp_path / "clients",
            repo_root=REPO,
            shared_bucket="vcfd-projects",
        )


def test_client_root_inside_repo_is_refused(tmp_path: Path) -> None:
    _write_clients(tmp_path)
    settings = _settings(tmp_path, client_cases_root=REPO / "cases" / "workspace")
    created = srv.create_case(
        name="inside_repo",
        template="hagen_poiseuille",
        classification=PRIVATE_CLIENT,
        client_id="example-client",
    )
    assert created["success"] is False
    assert "outside the repository" in created["summary"]
    _ = settings


def test_symlink_client_case_cannot_land_in_repo(tmp_path: Path) -> None:
    _write_clients(tmp_path)
    settings = _settings(tmp_path)
    client_root = tmp_path / "clients" / "example-client"
    client_root.mkdir(parents=True)
    target = REPO / "cases" / "workspace"
    target.mkdir(parents=True, exist_ok=True)
    (client_root / "sneaky").symlink_to(target)
    with pytest.raises((ValueError, FileNotFoundError)):
        resolve_working_case(settings, "sneaky")


def test_unmarked_case_is_private_and_archive_refuses(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    case = settings.cases_root / "legacy_unmarked"
    case.mkdir(parents=True)
    (case / "vcfd.json").write_text('{"name": "legacy_unmarked"}\n', encoding="utf-8")
    classified = classify_case(
        case,
        demos=DEMOS,
        projects_root=settings.projects_root,
        client_roots=[settings.client_cases_root],
    )
    assert classified.classification == PRIVATE_CLIENT
    preview = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="laminar-pipe-flow-case2",
        confirm=False,
        open_pr=False,
    )
    assert preview["success"] is False
    confirm = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="laminar-pipe-flow-case2",
        confirm=True,
        open_pr=True,
    )
    assert confirm["success"] is False
    assert not (settings.projects_root / "laminar-pipe-flow-case2" / "results" / "fresh").exists()


def test_private_case_cannot_be_archived_or_promoted(tmp_path: Path) -> None:
    _write_clients(tmp_path)
    _settings(tmp_path)
    created = srv.create_case(
        name="secret_run",
        template="hagen_poiseuille",
        classification=PRIVATE_CLIENT,
        client_id="example-client",
    )
    assert created["success"] is True
    preview = srv.archive_case_results(
        case_dir="secret_run",
        project_name="laminar-pipe-flow-case2",
        confirm=False,
        open_pr=False,
    )
    assert preview["success"] is False
    confirmed = srv.archive_case_results(
        case_dir=created["data"]["path"],
        project_name="laminar-pipe-flow-case2",
        confirm=True,
        open_pr=False,
    )
    assert confirmed["success"] is False
    promoted = srv.create_case(
        name="secret_run",
        template="hagen_poiseuille",
        classification=PUBLIC_DEMO,
    )
    assert promoted["success"] is False


def test_unmarked_workspace_run_with_public_template_is_private(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    case = settings.cases_root / "old_full_test"
    case.mkdir(parents=True)
    (case / "system").mkdir()
    (case / "vcfd.json").write_text(
        json.dumps({"name": "old_full_test", "template": "hagen_poiseuille"}) + "\n",
        encoding="utf-8",
    )
    classified = classify_case(
        case,
        demos=DEMOS,
        projects_root=settings.projects_root,
        client_roots=[settings.client_cases_root],
    )
    assert classified.classification == PRIVATE_CLIENT
    assert not classified.publishable


def test_explicit_migration_stamps_legacy_public_workspace_run(tmp_path: Path) -> None:
    from vcfd.publication import migrate_public_workspace

    settings = _settings(tmp_path)
    case = settings.cases_root / "old_full_test"
    case.mkdir(parents=True)
    (case / "system").mkdir()
    (case / "vcfd.json").write_text(
        json.dumps({"name": "old_full_test", "template": "hagen_poiseuille"}) + "\n",
        encoding="utf-8",
    )
    preview = migrate_public_workspace(settings, confirm=False)
    assert preview["candidates"] == ["old_full_test"]
    assert preview["stamped"] == []
    applied = migrate_public_workspace(settings, confirm=True)
    assert applied["stamped"] == ["old_full_test"]
    classified = classify_case(
        case,
        demos=DEMOS,
        projects_root=settings.projects_root,
        client_roots=[settings.client_cases_root],
    )
    assert classified.publishable


def test_private_marker_wins_on_approved_project(tmp_path: Path) -> None:
    project = tmp_path / "projects" / "laminar-pipe-flow-case2"
    project.mkdir(parents=True)
    (project / "vcfd.json").write_text(
        json.dumps(
            {
                "name": "laminar-pipe-flow-case2",
                "classification": "private_client",
                "client_id": "example-client",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    classified = classify_case(
        project,
        demos=DEMOS,
        projects_root=tmp_path / "projects",
    )
    assert classified.classification == PRIVATE_CLIENT
    assert not classified.publishable


def test_template_copy_does_not_inherit_public_stamp(tmp_path: Path) -> None:
    from vcfd.mcp_server.cases import create_case_from_template

    dest = create_case_from_template(
        tmp_path / "workspace",
        REPO / "cases" / "templates",
        "copied",
        "hagen_poiseuille",
    )
    meta = json.loads((dest / "vcfd.json").read_text(encoding="utf-8"))
    assert "classification" not in meta
    classified = classify_case(dest, demos=DEMOS, projects_root=REPO / "cases" / "projects")
    assert classified.classification == PRIVATE_CLIENT


def test_migration_never_promotes_case_with_client_id(tmp_path: Path) -> None:
    from vcfd.publication import migrate_public_workspace

    settings = _settings(tmp_path)
    case = settings.cases_root / "clientish"
    case.mkdir(parents=True)
    (case / "system").mkdir()
    (case / "vcfd.json").write_text(
        json.dumps(
            {
                "name": "clientish",
                "template": "hagen_poiseuille",
                "client_id": "example-client",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    preview = migrate_public_workspace(settings, confirm=False)
    assert "clientish" not in preview["candidates"]
    applied = migrate_public_workspace(settings, confirm=True)
    assert "clientish" not in applied["stamped"]
    meta = json.loads((case / "vcfd.json").read_text(encoding="utf-8"))
    assert meta.get("client_id") == "example-client"
    assert meta.get("classification") != PUBLIC_DEMO


def test_adapt_case_private_writes_outside_repo(tmp_path: Path) -> None:
    import os
    import subprocess
    import sys

    _write_clients(tmp_path)
    env = os.environ.copy()
    env["VCFD_CLIENTS_CONFIG"] = str(tmp_path / "clients.json")
    env["VCFD_CLIENT_CASES_ROOT"] = str(tmp_path / "clients")
    env["VCFD_CASES_ROOT"] = str(tmp_path / "workspace")
    result = subprocess.run(
        [
            sys.executable,
            str(REPO / "scripts" / "adapt_case.py"),
            "client_adapt",
            "tandem_cylinders",
            "--classification",
            "private_client",
            "--client-id",
            "example-client",
            "--cases-root",
            str(tmp_path / "workspace"),
        ],
        cwd=REPO,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    dest = tmp_path / "clients" / "example-client" / "client_adapt"
    assert dest.is_dir()
    assert not (tmp_path / "workspace" / "client_adapt").exists()
    assert not dest.resolve().is_relative_to(REPO.resolve())
    meta = json.loads((dest / "vcfd.json").read_text(encoding="utf-8"))
    assert meta["classification"] == PRIVATE_CLIENT
    assert meta["client_id"] == "example-client"


def test_adapt_case_invalid_client_writes_nothing(tmp_path: Path) -> None:
    import os
    import subprocess
    import sys

    _write_clients(tmp_path)
    env = os.environ.copy()
    env["VCFD_CLIENTS_CONFIG"] = str(tmp_path / "clients.json")
    env["VCFD_CLIENT_CASES_ROOT"] = str(tmp_path / "clients")
    env["VCFD_CASES_ROOT"] = str(tmp_path / "workspace")
    (tmp_path / "workspace").mkdir()
    result = subprocess.run(
        [
            sys.executable,
            str(REPO / "scripts" / "adapt_case.py"),
            "bad_adapt",
            "tandem_cylinders",
            "--classification",
            "private_client",
            "--client-id",
            "unknown-client",
            "--cases-root",
            str(tmp_path / "workspace"),
        ],
        cwd=REPO,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert "Unknown client" in result.stderr
    assert not (tmp_path / "workspace" / "bad_adapt").exists()
    assert not (tmp_path / "clients" / "example-client" / "bad_adapt").exists()


def test_adapt_case_script_requires_classification(tmp_path: Path) -> None:
    import subprocess
    import sys

    result = subprocess.run(
        [
            sys.executable,
            str(REPO / "scripts" / "adapt_case.py"),
            "tandem_cli",
            "tandem_cylinders",
            "--cases-root",
            str(tmp_path / "workspace"),
        ],
        cwd=REPO,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert "classification" in (result.stderr + result.stdout).lower()


def test_client_solver_does_not_fall_back_to_local_cpu(tmp_path: Path) -> None:
    _write_clients(tmp_path)
    _settings(tmp_path)
    created = srv.create_case(
        name="client_solve",
        template="hagen_poiseuille",
        classification=PRIVATE_CLIENT,
        client_id="example-client",
    )
    assert created["success"] is True
    refused = srv.start_solver(case_name="client_solve", backend="local")
    assert refused["success"] is False
    started = srv.start_solver(case_name="client_solve")
    assert started["success"] is True
    assert started["data"]["backend_used"] == "gpu"
    assert started["data"]["remote_host"] == "gpu.example-client.invalid"


def test_public_auto_backend_still_falls_back_when_unconfigured(tmp_path: Path) -> None:
    _settings(tmp_path, gpu_host=None, gpu_ssh_key=None)
    created = srv.create_case(
        name="public_solve",
        template="hagen_poiseuille",
        classification="public_demo",
    )
    assert created["success"] is True
    started = srv.start_solver(case_name="public_solve")
    assert started["success"] is True
    assert started["data"]["backend_used"] == "local"
    assert started["data"]["fallback_reason"] == "openfoam-gpu not configured"


def test_web_pages_are_approved_public_demos() -> None:
    errors = validate_repo_publication(
        Settings(
            cases_root=REPO / "cases" / "workspace",
            templates_root=REPO / "cases" / "templates",
            projects_root=REPO / "cases" / "projects",
            jobs_root=REPO / ".vcfd" / "jobs",
            public_demos_file=REPO / "cases" / "public_demos.json",
            client_cases_root=Path("/tmp/vcfd-client-separation-unused"),
            clients_config=Path("/tmp/vcfd-clients-unused.json"),
        )
    )
    assert errors == []


def test_web_validation_rejects_unapproved_page(tmp_path: Path) -> None:
    web = tmp_path / "web"
    cases = web / "cases" / "client-secret"
    cases.mkdir(parents=True)
    (cases / "index.html").write_text("<html></html>\n", encoding="utf-8")
    errors = validate_web_case_pages(
        web,
        demos=DEMOS,
        projects_root=REPO / "cases" / "projects",
    )
    assert errors
    assert any("client-secret" in item for item in errors)
