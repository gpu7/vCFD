"""S3-only client inputs, results, and deliverables with dummy data and mocked S3."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from vcfd.archive import archive_case_results
from vcfd.case_access import resolve_working_case
from vcfd.client_s3 import (
    MemoryObjectStore,
    archive_client_results,
    fetch_client_inputs,
    refuse_client_bucket_into_repo,
    set_object_store,
    upload_client_inputs,
)
from vcfd.clients import ClientConfigError, require_client_mapping
from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.packager import PackagerError, package_client_case

REPO = Path(__file__).resolve().parents[1]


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


def _write_clients(
    tmp_path: Path,
    *,
    bucket: str = "example-client-vcfd",
    extra: dict | None = None,
) -> Path:
    key = tmp_path / "example-client.pem"
    key.write_text("dummy-key\n", encoding="utf-8")
    clients = {
        "example-client": {
            "s3_bucket": bucket,
            "gpu_host": "gpu.example-client.invalid",
            "gpu_user": "ubuntu",
            "ssh_key": str(key),
            "cases_root": str(tmp_path / "clients" / "example-client"),
        }
    }
    if extra:
        clients.update(extra)
    path = tmp_path / "clients.json"
    path.write_text(json.dumps({"clients": clients}) + "\n", encoding="utf-8")
    return path


def _write_case(case: Path, *, client_id: str | None = "example-client") -> Path:
    (case / "constant").mkdir(parents=True)
    (case / "system").mkdir()
    (case / "0").mkdir()
    (case / "analysis").mkdir()
    (case / "renders").mkdir()
    (case / "constant" / "note.txt").write_text("mesh\n", encoding="utf-8")
    (case / "system" / "controlDict").write_text("application simpleFoam;\n", encoding="utf-8")
    (case / "0" / "U").write_text("dummy\n", encoding="utf-8")
    (case / "analysis" / "residuals.csv").write_text("iter,Ux\n1,0.1\n", encoding="utf-8")
    (case / "renders" / "velocity_slice.png").write_bytes(b"png-dummy")
    meta = {"name": case.name, "solver": "simpleFoam"}
    if client_id:
        meta["classification"] = "private_client"
        meta["client_id"] = client_id
        meta["approved_public"] = False
    (case / "vcfd.json").write_text(json.dumps(meta) + "\n", encoding="utf-8")
    (case / "validation.json").write_text(
        json.dumps({"summary": "dummy", "data": {"validating": False}}) + "\n",
        encoding="utf-8",
    )
    return case


@pytest.fixture
def store() -> MemoryObjectStore:
    memory = MemoryObjectStore()
    set_object_store(memory)
    yield memory
    set_object_store(None)


def test_upload_preview_does_not_transfer(tmp_path: Path, store: MemoryObjectStore) -> None:
    _write_clients(tmp_path)
    settings = _settings(tmp_path)
    source = tmp_path / "incoming"
    source.mkdir()
    (source / "geometry.step").write_text("dummy-step\n", encoding="utf-8")
    (source / "secret.pem").write_text("nope\n", encoding="utf-8")
    preview = upload_client_inputs(
        settings,
        client_id="example-client",
        case_name="run1",
        source_dir=str(source),
        confirm=False,
        store=store,
    )
    assert preview["success"] is True
    assert preview["data"]["dry_run"] is True
    assert store.objects == {}
    assert any(item["path"] == "geometry.step" for item in preview["data"]["files"])
    assert any(item["path"] == "secret.pem" for item in preview["data"]["skipped"])


def test_upload_and_fetch_round_trip(tmp_path: Path, store: MemoryObjectStore) -> None:
    _write_clients(tmp_path)
    settings = _settings(tmp_path)
    source = tmp_path / "incoming"
    source.mkdir()
    (source / "geometry.step").write_text("dummy-step\n", encoding="utf-8")
    uploaded = upload_client_inputs(
        settings,
        client_id="example-client",
        case_name="run1",
        source_dir=str(source),
        confirm=True,
        store=store,
    )
    assert uploaded["success"] is True, uploaded
    assert uploaded["data"]["bucket"] == "example-client-vcfd"
    assert "vcfd-projects" not in store.buckets_touched
    assert (source / "geometry.step").is_file()
    preview = fetch_client_inputs(
        settings,
        client_id="example-client",
        case_name="run1",
        confirm=False,
        store=store,
    )
    assert preview["data"]["dry_run"] is True
    fetched = fetch_client_inputs(
        settings,
        client_id="example-client",
        case_name="run1",
        confirm=True,
        store=store,
    )
    assert fetched["success"] is True, fetched
    dest = tmp_path / "clients" / "example-client" / ".inputs" / "run1" / "geometry.step"
    assert dest.read_text(encoding="utf-8") == "dummy-step\n"
    assert dest.resolve().is_relative_to((tmp_path / "clients").resolve())
    assert not dest.resolve().is_relative_to(REPO.resolve())
    created = srv.create_case(
        name="run1",
        template="hagen_poiseuille",
        classification="private_client",
        client_id="example-client",
    )
    assert created["success"] is True, created
    found = resolve_working_case(settings, "run1")
    assert found == Path(created["data"]["path"]).resolve()


def test_archive_client_results_uploads_deliverables(
    tmp_path: Path, store: MemoryObjectStore
) -> None:
    _write_clients(tmp_path)
    settings = _settings(tmp_path)
    case = _write_case(tmp_path / "clients" / "example-client" / "run1")
    preview = archive_client_results(
        settings,
        case_name="run1",
        client_id="example-client",
        run_label="handoff",
        run_date="2026-12-27",
        confirm=False,
        store=store,
    )
    assert preview["success"] is True, preview
    assert preview["data"]["dry_run"] is True
    assert preview["data"]["git"] is False
    assert store.objects == {}
    assert case.is_dir()
    result = archive_client_results(
        settings,
        case_name="run1",
        client_id="example-client",
        run_label="handoff",
        run_date="2026-12-27",
        confirm=True,
        store=store,
    )
    assert result["success"] is True, result
    keys = [key for bucket, key in store.objects if bucket == "example-client-vcfd"]
    joined = " ".join(keys)
    assert "results/run1/2026-12-27_handoff/RESULTS.md" in joined
    assert "HANDOFF.md" in joined
    assert "REPORT.pdf" in joined
    assert "analysis/residuals.csv" in joined
    assert "renders/velocity_slice.png" in joined
    assert "run1-client.tar.gz" in joined
    assert "SHA256SUMS" in joined
    assert all(bucket == "example-client-vcfd" for bucket, _key in store.objects)
    assert case.is_dir()
    assert (case / "vcfd.json").is_file()
    staging = Path(result["data"]["staging_dir"])
    assert staging.is_dir()
    assert not staging.resolve().is_relative_to(REPO.resolve())
    handoff = (staging / "HANDOFF.md").read_text(encoding="utf-8")
    assert "cases/workspace/" not in handoff
    assert "vcfd.client_s3 archive" in handoff


def test_unknown_unmarked_mismatch_and_shared_bucket_fail_before_transfer(
    tmp_path: Path, store: MemoryObjectStore
) -> None:
    _write_clients(tmp_path)
    settings = _settings(tmp_path)
    unknown = archive_client_results(
        settings,
        case_name="run1",
        client_id="unknown-client",
        confirm=True,
        store=store,
    )
    assert unknown["success"] is False
    assert "Unknown client" in unknown["summary"]
    unmarked = tmp_path / "clients" / "example-client" / "bare"
    _write_case(unmarked, client_id=None)
    refused = archive_client_results(
        settings,
        case_name="bare",
        client_id="example-client",
        confirm=True,
        store=store,
    )
    assert refused["success"] is False
    assert "Unmarked" in refused["summary"]
    other = _write_case(
        tmp_path / "clients" / "example-client" / "other",
        client_id="example-client",
    )
    mismatch = archive_client_results(
        settings,
        case_name=other.name,
        client_id="other-client",
        confirm=True,
        store=store,
    )
    assert mismatch["success"] is False
    _write_clients(tmp_path, bucket="vcfd-projects")
    shared = upload_client_inputs(
        settings,
        client_id="example-client",
        case_name="run1",
        source_dir=str(tmp_path / "incoming"),
        confirm=True,
        store=store,
    )
    assert shared["success"] is False
    assert store.objects == {}


def test_other_client_bucket_is_refused(tmp_path: Path) -> None:
    key = tmp_path / "other.pem"
    key.write_text("dummy\n", encoding="utf-8")
    _write_clients(
        tmp_path,
        extra={
            "other-client": {
                "s3_bucket": "example-client-vcfd",
                "gpu_host": "gpu.other-client.invalid",
                "gpu_user": "ubuntu",
                "ssh_key": str(key),
                "cases_root": str(tmp_path / "clients" / "other-client"),
            }
        },
    )
    with pytest.raises(ClientConfigError, match="cannot share S3 bucket"):
        require_client_mapping(
            "example-client",
            config_path=tmp_path / "clients.json",
            default_cases_root=tmp_path / "clients",
            repo_root=REPO,
            shared_bucket="vcfd-projects",
        )


def test_path_traversal_and_symlink_are_refused(
    tmp_path: Path, store: MemoryObjectStore
) -> None:
    _write_clients(tmp_path)
    settings = _settings(tmp_path)
    traversal = upload_client_inputs(
        settings,
        client_id="example-client",
        case_name="run1",
        source_dir=str(tmp_path / "incoming" / ".." / ".." / "etc"),
        confirm=False,
        store=store,
    )
    assert traversal["success"] is False
    source = tmp_path / "incoming"
    source.mkdir()
    target = REPO / "README.md"
    (source / "leak").symlink_to(target)
    leaked = upload_client_inputs(
        settings,
        client_id="example-client",
        case_name="run1",
        source_dir=str(source),
        confirm=True,
        store=store,
    )
    assert leaked["success"] is False
    assert store.objects == {}
    repo_source = upload_client_inputs(
        settings,
        client_id="example-client",
        case_name="run1",
        source_dir=str(REPO / "cases" / "templates"),
        confirm=False,
        store=store,
    )
    assert repo_source["success"] is False


def test_partial_upload_failure_keeps_local_files(
    tmp_path: Path, store: MemoryObjectStore
) -> None:
    _write_clients(tmp_path)
    settings = _settings(tmp_path)
    source = tmp_path / "incoming"
    source.mkdir()
    (source / "a.txt").write_text("one\n", encoding="utf-8")
    (source / "b.txt").write_text("two\n", encoding="utf-8")
    store.fail_keys.add("inputs/run1/b.txt")
    result = upload_client_inputs(
        settings,
        client_id="example-client",
        case_name="run1",
        source_dir=str(source),
        confirm=True,
        store=store,
    )
    assert result["success"] is False
    assert result["data"]["uploaded"]
    assert result["data"]["failed"]
    assert result["data"]["local_files_kept"] is True
    assert (source / "a.txt").is_file()
    assert (source / "b.txt").is_file()


def test_public_archive_and_export_still_work(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    created = srv.create_case(
        name="full_test",
        template="hagen_poiseuille",
        classification="public_demo",
    )
    assert created["success"] is True
    preview = archive_case_results(
        settings,
        case_dir="full_test",
        project_name="laminar-pipe-flow-case2",
        confirm=False,
        open_pr=False,
    )
    assert preview["success"] is True
    exported = srv.export_for_paraview(case_name="full_test", upload_s3=False)
    assert exported["success"] is True


def test_client_archive_results_mcp_refuses_github_path(
    tmp_path: Path, store: MemoryObjectStore
) -> None:
    _write_clients(tmp_path)
    _settings(tmp_path)
    created = srv.create_case(
        name="client_run",
        template="hagen_poiseuille",
        classification="private_client",
        client_id="example-client",
    )
    assert created["success"] is True
    refused = srv.archive_case_results(
        case_dir="client_run",
        project_name="laminar-pipe-flow-case2",
        confirm=False,
        open_pr=True,
    )
    assert refused["success"] is False
    preview = srv.archive_client_results(
        case_name="client_run",
        client_id="example-client",
        confirm=False,
    )
    assert preview["success"] is True
    assert preview["data"]["git"] is False
    _ = store


def test_packager_refuses_client_archive_inside_repo(tmp_path: Path) -> None:
    case = _write_case(tmp_path / "clients" / "example-client" / "packme")
    with pytest.raises(PackagerError, match="into the repository"):
        package_client_case(case, output_dir=REPO / "results", fmt="gz")
    packed = package_client_case(case, output_dir=case.parent, fmt="gz")
    assert Path(packed["archive_path"]).is_file()
    assert not Path(packed["archive_path"]).resolve().is_relative_to(REPO.resolve())


def test_public_paraview_download_refuses_client_bucket(tmp_path: Path) -> None:
    _write_clients(tmp_path)
    settings = _settings(tmp_path)
    with pytest.raises(Exception, match="mapped to client"):
        refuse_client_bucket_into_repo(
            settings,
            bucket="example-client-vcfd",
            dest=REPO / "results",
        )
    refuse_client_bucket_into_repo(
        settings,
        bucket="vcfd-projects",
        dest=REPO / "results",
    )


def test_cli_preview_upload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from vcfd.client_s3 import main

    _write_clients(tmp_path)
    _settings(tmp_path)
    source = tmp_path / "incoming"
    source.mkdir()
    (source / "notes.txt").write_text("dummy\n", encoding="utf-8")
    monkeypatch.setenv("VCFD_CLIENTS_CONFIG", str(tmp_path / "clients.json"))
    monkeypatch.setenv("VCFD_CLIENT_CASES_ROOT", str(tmp_path / "clients"))
    monkeypatch.setenv("VCFD_CASES_ROOT", str(tmp_path / "workspace"))
    monkeypatch.setenv("VCFD_S3_BUCKET", "vcfd-projects")
    code = main(
        [
            "upload-inputs",
            "--client-id",
            "example-client",
            "--case-name",
            "run1",
            "--source-dir",
            str(source),
        ]
    )
    assert code == 0


def test_fetch_checksum_mismatch_fails(tmp_path: Path, store: MemoryObjectStore) -> None:
    _write_clients(tmp_path)
    settings = _settings(tmp_path)
    source = tmp_path / "incoming"
    source.mkdir()
    (source / "geometry.step").write_text("dummy-step\n", encoding="utf-8")
    uploaded = upload_client_inputs(
        settings,
        client_id="example-client",
        case_name="run1",
        source_dir=str(source),
        confirm=True,
        store=store,
    )
    assert uploaded["success"] is True
    key = ("example-client-vcfd", "inputs/run1/geometry.step")
    store.objects[key] = b"tampered\n"
    fetched = fetch_client_inputs(
        settings,
        client_id="example-client",
        case_name="run1",
        confirm=True,
        store=store,
    )
    assert fetched["success"] is False
    assert fetched["data"]["failed"]
    assert "Checksum mismatch" in fetched["data"]["failed"][0]["error"]
    leftover = tmp_path / "clients" / "example-client" / ".inputs" / "run1" / "geometry.step"
    assert not leftover.exists()
    created = srv.create_case(
        name="run1",
        template="hagen_poiseuille",
        classification="private_client",
        client_id="example-client",
    )
    assert created["success"] is True, created
    applied = srv.apply_client_inputs(
        client_id="example-client",
        case_name="run1",
        confirm=True,
    )
    assert applied["success"] is False
    copied = tmp_path / "clients" / "example-client" / "run1" / "client_inputs" / "geometry.step"
    assert not copied.exists()


def test_end_to_end_upload_fetch_create_apply_archive(
    tmp_path: Path, store: MemoryObjectStore
) -> None:
    _write_clients(tmp_path)
    settings = _settings(tmp_path)
    source = tmp_path / "incoming"
    source.mkdir()
    (source / "geometry.step").write_text("dummy-step\n", encoding="utf-8")
    (source / "notes.txt").write_text("client notes\n", encoding="utf-8")

    uploaded = srv.upload_client_inputs(
        client_id="example-client",
        case_name="pipe_job",
        source_dir=str(source),
        confirm=True,
    )
    assert uploaded["success"] is True, uploaded

    fetched = srv.fetch_client_inputs(
        client_id="example-client",
        case_name="pipe_job",
        confirm=True,
    )
    assert fetched["success"] is True, fetched
    staging = tmp_path / "clients" / "example-client" / ".inputs" / "pipe_job"
    assert (staging / "geometry.step").read_text(encoding="utf-8") == "dummy-step\n"
    assert not (tmp_path / "clients" / "example-client" / "inputs" / "pipe_job").exists()

    created = srv.create_case(
        name="pipe_job",
        template="hagen_poiseuille",
        classification="private_client",
        client_id="example-client",
    )
    assert created["success"] is True, created
    case = Path(created["data"]["path"])
    assert case.resolve() == resolve_working_case(settings, "pipe_job")
    meta = json.loads((case / "vcfd.json").read_text(encoding="utf-8"))
    assert meta["classification"] == "private_client"
    assert meta["client_id"] == "example-client"
    assert not case.resolve().is_relative_to(REPO.resolve())

    preview = srv.apply_client_inputs(
        client_id="example-client",
        case_name="pipe_job",
        confirm=False,
    )
    assert preview["success"] is True
    assert preview["data"]["dry_run"] is True
    assert not (case / "client_inputs" / "geometry.step").exists()

    applied = srv.apply_client_inputs(
        client_id="example-client",
        case_name="pipe_job",
        confirm=True,
    )
    assert applied["success"] is True, applied
    assert (case / "client_inputs" / "geometry.step").read_text(encoding="utf-8") == "dummy-step\n"
    assert (case / "client_inputs" / "notes.txt").read_text(encoding="utf-8") == "client notes\n"
    meta_after = json.loads((case / "vcfd.json").read_text(encoding="utf-8"))
    assert meta_after["classification"] == "private_client"
    assert meta_after["client_id"] == "example-client"

    archived = srv.archive_client_results(
        case_name="pipe_job",
        client_id="example-client",
        run_label="handoff",
        run_date="2026-12-27",
        confirm=True,
    )
    assert archived["success"] is True, archived
    keys = [key for bucket, key in store.objects if bucket == "example-client-vcfd"]
    joined = " ".join(keys)
    assert "results/pipe_job/2026-12-27_handoff/client_inputs/geometry.step" in joined
    assert "results/pipe_job/2026-12-27_handoff/HANDOFF.md" in joined
    assert case.is_dir()
    assert (staging / "geometry.step").is_file()
    _ = settings
