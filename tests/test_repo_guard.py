"""Shared client-data checker for hooks, archive_case_results, and CI."""

from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

from vcfd.archive import archive_case_results
from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv
from vcfd.repo_guard import (
    _posix,
    check_push_refs,
    check_range,
    check_staged,
    check_treeish,
    parse_name_status_z,
    path_block_reason,
)

REPO = Path(__file__).resolve().parents[1]
PUBLIC_META = {
    "name": "demo-project",
    "project": "demo-project",
    "classification": "public_demo",
    "approved_public": True,
}


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        check=check,
        capture_output=True,
        text=True,
    )


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "cases" / "projects" / "demo-project").mkdir(parents=True)
    (repo / "cases" / "templates" / "hagen_poiseuille").mkdir(parents=True)
    (repo / "web" / "cases" / "_template").mkdir(parents=True)
    (repo / "src").mkdir()
    (repo / "tests").mkdir()
    (repo / "docs").mkdir()
    (repo / "README.md").write_text("public docs\n", encoding="utf-8")
    (repo / "src" / "app.py").write_text("print('ok')\n", encoding="utf-8")
    (repo / "tests" / "test_ok.py").write_text(
        "def test_ok():\n    assert True\n",
        encoding="utf-8",
    )
    (repo / "docs" / "notes.md").write_text("notes\n", encoding="utf-8")
    (repo / "cases" / "public_demos.json").write_text(
        '{"templates": ["hagen_poiseuille"], "projects": ["demo-project"]}\n',
        encoding="utf-8",
    )
    (repo / "cases" / "projects" / "demo-project" / "vcfd.json").write_text(
        json.dumps(PUBLIC_META) + "\n",
        encoding="utf-8",
    )
    (repo / "cases" / "templates" / "hagen_poiseuille" / "vcfd.json").write_text(
        json.dumps(
            {
                "template": "hagen_poiseuille",
                "classification": "public_demo",
                "approved_public": True,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (repo / "web" / "cases" / "_template" / "index.html").write_text("template\n", encoding="utf-8")
    _git(repo, "init")
    _git(repo, "config", "user.email", "vcfd@example.test")
    _git(repo, "config", "user.name", "vCFD Test")
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "checkout", "-B", "master")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "init")
    return repo


def test_current_public_tree_passes() -> None:
    errors = check_treeish(REPO, "HEAD")
    assert errors == []


def test_public_source_and_docs_are_committable(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / "src" / "app.py").write_text("print('still ok')\n", encoding="utf-8")
    (repo / "docs" / "notes.md").write_text("more notes\n", encoding="utf-8")
    _git(repo, "add", "src/app.py", "docs/notes.md")
    assert check_staged(repo) == []


def test_staged_client_config_is_blocked_even_if_working_tree_is_clean(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    secret = repo / "config" / "clients.json"
    secret.parent.mkdir()
    secret.write_text('{"clients": {"hidden": {"s3_bucket": "secret-bucket"}}}\n', encoding="utf-8")
    _git(repo, "add", "config/clients.json")
    secret.write_text("{}\n", encoding="utf-8")
    errors = check_staged(repo)
    assert errors
    joined = "\n".join(errors)
    assert "config/clients.json" in joined
    assert "secret-bucket" not in joined
    assert "hidden" not in joined


def test_unstaged_client_file_does_not_block_commit(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    (repo / "README.md").write_text("public docs updated\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    leak = repo / "config" / "clients.json"
    leak.parent.mkdir()
    leak.write_text('{"clients": {}}\n', encoding="utf-8")
    assert check_staged(repo) == []


def test_unapproved_project_and_web_page_are_blocked(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    project = repo / "cases" / "projects" / "client-job"
    project.mkdir()
    (project / "vcfd.json").write_text(
        json.dumps(
            {
                "classification": "private_client",
                "client_id": "example-client",
                "approved_public": False,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    page = repo / "web" / "cases" / "client-job"
    page.mkdir()
    (page / "index.html").write_text("client page\n", encoding="utf-8")
    _git(repo, "add", "-A")
    errors = check_staged(repo)
    joined = "\n".join(errors)
    assert "cases/projects/client-job" in joined
    assert "web/cases/client-job" in joined
    assert "example-client" not in joined


def test_unmarked_project_is_blocked(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    meta = repo / "cases" / "projects" / "demo-project" / "vcfd.json"
    meta.write_text('{"name": "demo-project"}\n', encoding="utf-8")
    _git(repo, "add", "cases/projects/demo-project/vcfd.json")
    errors = check_staged(repo)
    assert any("unmarked" in item for item in errors)


def test_posix_keeps_leading_dots_on_hidden_paths() -> None:
    assert _posix(".inputs/run1/geometry.step") == ".inputs/run1/geometry.step"
    assert _posix("./.inputs/run1/geometry.step") == ".inputs/run1/geometry.step"
    assert _posix(".vcfd/jobs/job.json") == ".vcfd/jobs/job.json"
    assert _posix("./.vcfd/jobs/job.json") == ".vcfd/jobs/job.json"
    assert _posix(".gitignore") == ".gitignore"
    assert _posix(".github/workflows/ci.yml") == ".github/workflows/ci.yml"
    assert path_block_reason(".inputs/run1/geometry.step")
    assert path_block_reason(".vcfd/jobs/job.json")
    assert path_block_reason("./.inputs/run1/geometry.step")
    assert path_block_reason("./.vcfd/secret.txt")


def test_force_added_dot_inputs_and_vcfd_are_blocked(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    inputs = repo / ".inputs" / "run1" / "geometry.step"
    inputs.parent.mkdir(parents=True)
    inputs.write_text("client-step\n", encoding="utf-8")
    hidden = repo / ".vcfd" / "jobs" / "job.json"
    hidden.parent.mkdir(parents=True)
    hidden.write_text('{"job_id": "hidden"}\n', encoding="utf-8")
    nested_inputs = repo / "cases" / "projects" / "demo-project" / ".inputs" / "notes.txt"
    nested_inputs.parent.mkdir()
    nested_inputs.write_text("nested\n", encoding="utf-8")
    _git(
        repo,
        "add",
        "-f",
        ".inputs/run1/geometry.step",
        ".vcfd/jobs/job.json",
        "cases/projects/demo-project/.inputs/notes.txt",
    )
    staged = check_staged(repo)
    joined = "\n".join(staged)
    assert ".inputs/run1/geometry.step" in joined
    assert ".vcfd/jobs/job.json" in joined
    assert "cases/projects/demo-project/.inputs/notes.txt" in joined
    assert "client-step" not in joined
    assert "hidden" not in joined

    _git(repo, "commit", "-m", "force-add hidden client folders")
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    base = _git(repo, "rev-parse", "HEAD~1").stdout.strip()
    tree_errors = check_treeish(repo, head)
    range_errors = check_range(repo, base, head)
    push_errors = check_push_refs(
        repo,
        [f"refs/heads/master {head} refs/heads/master {base}"],
    )
    for errors in (tree_errors, range_errors, push_errors):
        text = "\n".join(errors)
        assert ".inputs/run1/geometry.step" in text
        assert ".vcfd/jobs/job.json" in text
        assert "client-step" not in text


def test_client_archive_and_inputs_are_blocked(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    archive = repo / "handoff.tar.zst"
    archive.write_bytes(b"archive")
    inputs = repo / "client_inputs" / "geometry.step"
    inputs.parent.mkdir()
    inputs.write_text("step\n", encoding="utf-8")
    _git(repo, "add", "-f", "handoff.tar.zst", "client_inputs/geometry.step")
    errors = check_staged(repo)
    joined = "\n".join(errors)
    assert "handoff.tar.zst" in joined
    assert "client_inputs/geometry.step" in joined


def test_unusual_filename_under_public_project_is_allowed(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    odd = repo / "cases" / "projects" / "demo-project" / "notes with spaces.txt"
    odd.write_text("ok\n", encoding="utf-8")
    _git(repo, "add", "--", "cases/projects/demo-project/notes with spaces.txt")
    assert check_staged(repo) == []


def test_rename_into_blocked_path_is_caught(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _git(repo, "mv", "README.md", "clients.json")
    errors = check_staged(repo)
    assert any("clients.json" in item for item in errors)


def test_deletion_of_public_file_is_allowed(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _git(repo, "rm", "docs/notes.md")
    assert check_staged(repo) == []


def test_pre_push_catches_file_added_then_removed(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    leak = repo / "config" / "clients.json"
    leak.parent.mkdir()
    leak.write_text('{"clients": {"acme": {"s3_bucket": "acme-private"}}}\n', encoding="utf-8")
    _git(repo, "add", "config/clients.json")
    _git(repo, "commit", "-m", "add client config")
    added = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _git(repo, "rm", "config/clients.json")
    _git(repo, "commit", "-m", "remove client config")
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    base = _git(repo, "rev-parse", "HEAD~2").stdout.strip()
    errors = check_range(repo, base, head)
    joined = "\n".join(errors)
    assert added[:12] in joined
    assert "config/clients.json" in joined
    assert "acme-private" not in joined
    push_errors = check_push_refs(
        repo,
        [f"refs/heads/master {head} refs/heads/master {base}"],
    )
    assert push_errors


def test_pre_push_new_branch_and_delete_are_handled(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    _git(repo, "remote", "add", "origin", str(remote))
    _git(repo, "push", "-u", "origin", "master")
    _git(repo, "checkout", "-b", "topic")
    (repo / "docs" / "notes.md").write_text("topic notes\n", encoding="utf-8")
    _git(repo, "add", "docs/notes.md")
    _git(repo, "commit", "-m", "topic")
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    zeros = "0" * 40
    assert check_push_refs(repo, [f"refs/heads/topic {head} refs/heads/topic {zeros}"]) == []
    assert check_push_refs(repo, [f"refs/heads/topic {zeros} refs/heads/topic {head}"]) == []


def test_name_status_parser_handles_rename_and_spaces() -> None:
    payload = b"R100\0old name.txt\0new name.txt\0D\0gone.txt\0A\0added.txt\0"
    parsed = parse_name_status_z(payload)
    assert parsed[0] == ("R100", "new name.txt", "old name.txt")
    assert parsed[1][1] == "gone.txt"
    assert parsed[2][1] == "added.txt"


def test_installer_refuses_to_overwrite_foreign_hook(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    hooks = repo / ".git" / "hooks"
    foreign = hooks / "pre-commit"
    foreign.write_text("#!/bin/sh\necho foreign\n", encoding="utf-8")
    foreign.chmod(foreign.stat().st_mode | stat.S_IEXEC)
    env = os.environ.copy()
    env["VCFD_HOOK_ROOT"] = str(repo)
    (repo / "scripts" / "git-hooks").mkdir(parents=True)
    for name in ("pre-commit", "pre-push"):
        src = REPO / "scripts" / "git-hooks" / name
        dest = repo / "scripts" / "git-hooks" / name
        dest.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        dest.chmod(0o755)
    installer = repo / "scripts" / "install-git-hooks.sh"
    installer.write_text(
        (REPO / "scripts" / "install-git-hooks.sh").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    installer.chmod(0o755)
    refused = subprocess.run(
        ["bash", str(installer)],
        cwd=repo,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert refused.returncode != 0
    assert "Refusing to overwrite" in refused.stderr
    assert foreign.read_text(encoding="utf-8") == "#!/bin/sh\necho foreign\n"


def test_installer_writes_hooks_when_none_exist(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    env = os.environ.copy()
    env["VCFD_HOOK_ROOT"] = str(repo)
    (repo / "scripts" / "git-hooks").mkdir(parents=True)
    for name in ("pre-commit", "pre-push"):
        src = REPO / "scripts" / "git-hooks" / name
        dest = repo / "scripts" / "git-hooks" / name
        dest.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        dest.chmod(0o755)
    installer = repo / "scripts" / "install-git-hooks.sh"
    installer.write_text(
        (REPO / "scripts" / "install-git-hooks.sh").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    installer.chmod(0o755)
    installed = subprocess.run(
        ["bash", str(installer)],
        cwd=repo,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert installed.returncode == 0, installed.stderr
    hook = repo / ".git" / "hooks" / "pre-commit"
    assert hook.is_file()
    assert "vcfd-repo-guard" in hook.read_text(encoding="utf-8")


def test_archive_guard_blocks_push_when_staged_check_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_archive_results import (
        _clone_with_bare_remote,
        _settings_for_clone,
        _stub_gh_runner,
        _write_case,
    )

    remote, clone = _clone_with_bare_remote(tmp_path)
    settings, cases_root = _settings_for_clone(tmp_path, clone)
    case = _write_case(cases_root)

    from vcfd import archive as archive_mod

    original = archive_mod.write_bundle

    def leaky_write(plan):  # noqa: ANN001
        written = original(plan)
        leak = plan.repo_root / "config" / "clients.json"
        leak.parent.mkdir(parents=True, exist_ok=True)
        leak.write_text('{"clients": {"acme": {"s3_bucket": "acme-private"}}}\n', encoding="utf-8")
        return written

    monkeypatch.setattr(archive_mod, "write_bundle", leaky_write)
    original_stage = archive_mod._staged_archive_paths

    def stage_with_leak(plan):  # noqa: ANN001
        return [*original_stage(plan), "config/clients.json"]

    monkeypatch.setattr(archive_mod, "_staged_archive_paths", stage_with_leak)
    result = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
        run=_stub_gh_runner,
    )
    assert result["success"] is False
    assert "client-data check failed" in result["summary"]
    assert "acme-private" not in result["summary"]
    pushed = subprocess.run(
        [
            "git",
            "--git-dir",
            str(remote),
            "rev-parse",
            "--verify",
            "results/demo-project/2026-12-24_voice_run",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert pushed.returncode != 0


def test_apply_refuses_manually_planted_unverified_file(tmp_path: Path) -> None:
    from vcfd.client_s3 import (
        MemoryObjectStore,
        apply_client_inputs,
        fetch_client_inputs,
        set_object_store,
        upload_client_inputs,
    )

    key = tmp_path / "example-client.pem"
    key.write_text("dummy-key\n", encoding="utf-8")
    clients = tmp_path / "clients.json"
    clients.write_text(
        json.dumps(
            {
                "clients": {
                    "example-client": {
                        "s3_bucket": "example-client-vcfd",
                        "gpu_host": "gpu.example-client.invalid",
                        "gpu_user": "ubuntu",
                        "ssh_key": str(key),
                        "cases_root": str(tmp_path / "clients" / "example-client"),
                    }
                }
            }
        )
        + "\n",
        encoding="utf-8",
    )
    settings = Settings(
        cases_root=tmp_path / "workspace",
        templates_root=REPO / "cases" / "templates",
        projects_root=REPO / "cases" / "projects",
        jobs_root=tmp_path / "jobs",
        openfoam_mode=OpenFOAMMode.MOCK,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
        auto_open_paraview=False,
        client_cases_root=tmp_path / "clients",
        clients_config=clients,
        public_demos_file=REPO / "cases" / "public_demos.json",
        s3_bucket="vcfd-projects",
        gpu_host="openfoam-gpu.example.test",
    )
    settings.ensure_dirs()
    srv._init(settings)
    store = MemoryObjectStore()
    set_object_store(store)
    try:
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
        fetched = fetch_client_inputs(
            settings,
            client_id="example-client",
            case_name="run1",
            confirm=True,
            store=store,
        )
        assert fetched["success"] is True
        planted = tmp_path / "clients" / "example-client" / ".inputs" / "run1" / "extra.step"
        planted.write_text("unverified\n", encoding="utf-8")
        created = srv.create_case(
            name="run1",
            template="hagen_poiseuille",
            classification="private_client",
            client_id="example-client",
        )
        assert created["success"] is True
        applied = apply_client_inputs(
            settings,
            client_id="example-client",
            case_name="run1",
            confirm=True,
        )
        assert applied["success"] is False
        copied = tmp_path / "clients" / "example-client" / "run1" / "client_inputs" / "extra.step"
        assert not copied.exists()
    finally:
        set_object_store(None)
