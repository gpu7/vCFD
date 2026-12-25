"""archive_case_results dry-run, path jail, local bundle, and mocked git/gh."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from vcfd.archive import MAX_FILE_BYTES, CommandResult, archive_case_results, default_run
from vcfd.config import OpenFOAMMode, Settings
from vcfd.mcp_server import server as srv

REPO = Path(__file__).resolve().parents[1]


def _setup(
    tmp_path: Path,
    *,
    mode: OpenFOAMMode = OpenFOAMMode.MOCK,
    repo_layout: bool = True,
) -> tuple[Settings, Path, Path]:
    if repo_layout:
        repo = tmp_path / "repo"
        cases_root = repo / "cases" / "workspace"
        projects_root = repo / "cases" / "projects"
        (repo / "cases").mkdir(parents=True)
        (repo / ".gitignore").write_text("results/\n*.log\n", encoding="utf-8")
        projects_root.mkdir(parents=True)
        (projects_root / ".gitignore").write_text("# projects\n", encoding="utf-8")
    else:
        repo = tmp_path
        cases_root = tmp_path / "workspace"
        projects_root = tmp_path / "projects"
        projects_root.mkdir()
    settings = Settings(
        cases_root=cases_root,
        templates_root=REPO / "cases" / "templates",
        projects_root=projects_root,
        jobs_root=tmp_path / "jobs",
        openfoam_mode=mode,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
        auto_open_paraview=False,
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings, cases_root, projects_root


def _write_case(cases_root: Path, name: str = "pipe_demo") -> Path:
    case = cases_root / name
    case.mkdir(parents=True)
    (case / "job.json").write_text(
        json.dumps(
            {
                "job_id": "abc123",
                "state": "finished",
                "returncode": 0,
                "meta": {"solver": "simpleFoam"},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (case / "vcfd.json").write_text(
        json.dumps({"name": name, "project": "demo-project", "solver": "simpleFoam"}) + "\n",
        encoding="utf-8",
    )
    (case / "validation.json").write_text(
        json.dumps(
            {
                "summary": "Hagen-Poiseuille comparison.",
                "success": True,
                "data": {
                    "validating": False,
                    "openfoam_mode": "mock",
                    "u_max_rel_error": 0.01,
                    "delta_p_rel_error": 0.02,
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (case / "log.simpleFoam").write_text("Time = 1\nEnd\n", encoding="utf-8")
    (case / "solver.log").write_text("solver finished\n", encoding="utf-8")
    (case / "profile.csv").write_text("r,u\n0,2\n", encoding="utf-8")
    (case / "notes.txt").write_text("ok\n", encoding="utf-8")
    figures = case / "figures"
    figures.mkdir()
    (figures / "ux.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
    (figures / "slice.svg").write_text("<svg></svg>\n", encoding="utf-8")
    analysis = case / "analysis"
    analysis.mkdir()
    (analysis / "metrics.json").write_text('{"ok": true}\n', encoding="utf-8")
    post = case / "postProcessing" / "surfaces"
    post.mkdir(parents=True)
    (post / "line.csv").write_text("x,u\n0,1\n", encoding="utf-8")
    (case / "500").mkdir()
    (case / "500" / "U").write_text("heavy\n", encoding="utf-8")
    (case / "VTK").mkdir()
    (case / "VTK" / "pipe.vtk").write_text("vtk\n", encoding="utf-8")
    mesh = case / "constant" / "polyMesh"
    mesh.mkdir(parents=True)
    (mesh / "points").write_text("mesh\n", encoding="utf-8")
    (case / "processor0").mkdir()
    (case / "processor0" / "U").write_text("proc\n", encoding="utf-8")
    (case / "mesh.stl").write_text("solid\n", encoding="utf-8")
    (case / "volume.msh").write_text("msh\n", encoding="utf-8")
    (case / "export.zip").write_bytes(b"PK\x03\x04")
    (case / "big.csv").write_bytes(b"x" * (MAX_FILE_BYTES + 10))
    return case


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


def _init_git(repo: Path) -> None:
    _git(repo, "init")
    _git(repo, "config", "user.email", "vcfd@example.test")
    _git(repo, "config", "user.name", "vCFD Test")
    _git(repo, "add", ".gitignore", "cases/projects/.gitignore")
    _git(repo, "commit", "-m", "init")


def test_dry_run_preview_writes_nothing(tmp_path: Path) -> None:
    settings, cases_root, projects_root = _setup(tmp_path)
    case = _write_case(cases_root)
    gitignore_path = settings.projects_root.parent.parent / ".gitignore"
    gitignore_before = gitignore_path.read_text(encoding="utf-8")
    result = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        confirm=False,
    )
    assert result["success"] is True
    data = result["data"]
    assert data["dry_run"] is True
    assert data["destination"] == "cases/projects/demo-project/results/2026-12-24_voice_run"
    copied = {item["path"] for item in data["files_to_copy"]}
    assert "job.json" in copied
    assert "vcfd.json" in copied
    assert "validation.json" in copied
    assert "log.simpleFoam" in copied
    assert "profile.csv" in copied
    assert "figures/ux.png" in copied
    skipped = {item["path"]: item["reason"] for item in data["skipped"]}
    assert any(path == "VTK" or path.startswith("VTK") for path in skipped)
    assert any("500" in path for path in skipped)
    assert any("polyMesh" in path for path in skipped)
    assert "big.csv" in skipped
    assert data["gitignore_exceptions"]
    assert data["pr_plan"]["head"] == "results/demo-project/2026-12-24_voice_run"
    assert not (projects_root / "demo-project").exists()
    assert gitignore_path.read_text(encoding="utf-8") == gitignore_before
    assert "Dry-run writes nothing" in result["summary"]


def test_invalid_names_and_traversal_are_rejected(tmp_path: Path) -> None:
    _settings_obj, cases_root, _projects = _setup(tmp_path)
    case = _write_case(cases_root)
    bad_project = srv.archive_case_results(
        case_dir=str(case), project_name="../etc", confirm=False
    )
    assert bad_project["success"] is False
    bad_label = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_label="bad label",
        confirm=False,
    )
    assert bad_label["success"] is False
    bad_date = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_date="24-12-2026",
        confirm=False,
    )
    assert bad_date["success"] is False
    traversal = srv.archive_case_results(
        case_dir=str(cases_root / ".." / ".." / "etc"),
        project_name="demo-project",
        confirm=False,
    )
    assert traversal["success"] is False
    outside = tmp_path / "outside_case"
    outside.mkdir()
    escaped = srv.archive_case_results(
        case_dir=str(outside),
        project_name="demo-project",
        confirm=False,
    )
    assert escaped["success"] is False


def test_local_bundle_confirm_without_pr(tmp_path: Path) -> None:
    settings, cases_root, projects_root = _setup(tmp_path)
    case = _write_case(cases_root)
    first = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        summary_notes="Voice archive.",
        open_pr=False,
        confirm=True,
    )
    assert first["success"] is True
    dest = projects_root / "demo-project" / "results" / "2026-12-24_voice_run"
    assert (dest / "RESULTS.md").is_file()
    results_text = (dest / "RESULTS.md").read_text(encoding="utf-8")
    assert "demo-project" in results_text
    assert "Voice archive." in results_text
    assert (dest / "job.json").is_file()
    assert (dest / "vcfd.json").is_file()
    assert (dest / "validation.json").is_file()
    assert (dest / "profile.csv").is_file()
    assert (dest / "figures" / "ux.png").is_file()
    assert (dest / "log.simpleFoam").is_file()
    assert not (dest / "500").exists()
    assert not (dest / "VTK").exists()
    assert not (dest / "constant").exists()
    assert not (dest / "mesh.stl").exists()
    assert not (dest / "big.csv").exists()
    repo = settings.projects_root.parent.parent
    gitignore = (repo / ".gitignore").read_text(encoding="utf-8")
    assert "!cases/projects/demo-project/results/2026-12-24_voice_run/" in gitignore
    assert "!cases/projects/demo-project/results/2026-12-24_voice_run/**" in gitignore
    case_yaml = (projects_root / "demo-project" / "case.yaml").read_text(encoding="utf-8")
    assert "latest_results:" in case_yaml
    readme = (projects_root / "demo-project" / "README.md").read_text(encoding="utf-8")
    assert "## Results" in readme
    assert "results/2026-12-24_voice_run/" in readme

    second = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=False,
        confirm=True,
    )
    assert second["success"] is True
    gitignore_again = (repo / ".gitignore").read_text(encoding="utf-8").splitlines()
    folder_rule = "!cases/projects/demo-project/results/2026-12-24_voice_run/"
    glob_rule = "!cases/projects/demo-project/results/2026-12-24_voice_run/**"
    assert gitignore_again.count(folder_rule) == 1
    assert gitignore_again.count(glob_rule) == 1
    readme_again = (projects_root / "demo-project" / "README.md").read_text(encoding="utf-8")
    bullet = "- `2026-12-24` `voice_run`:"
    assert readme_again.count(bullet) == 1


def _git_out(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    )
    return proc.stdout


def _clone_with_bare_remote(tmp_path: Path) -> tuple[Path, Path]:
    remote = tmp_path / "remote.git"
    seed = tmp_path / "seed"
    clone = tmp_path / "repo"
    seed.mkdir()
    (seed / "cases" / "projects").mkdir(parents=True)
    (seed / ".gitignore").write_text("results/\n*.log\ncases/workspace/\n", encoding="utf-8")
    (seed / "cases" / "projects" / ".gitignore").write_text("# projects\n", encoding="utf-8")
    (seed / "README.md").write_text("seed\n", encoding="utf-8")
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    _git(seed, "init")
    _git(seed, "config", "user.email", "vcfd@example.test")
    _git(seed, "config", "user.name", "vCFD Test")
    _git(seed, "config", "commit.gpgsign", "false")
    _git(seed, "checkout", "-B", "master")
    _git(seed, "add", ".gitignore", "cases/projects/.gitignore", "README.md")
    _git(seed, "commit", "-m", "init")
    _git(seed, "remote", "add", "origin", str(remote))
    _git(seed, "push", "-u", "origin", "master")
    subprocess.run(
        ["git", "--git-dir", str(remote), "symbolic-ref", "HEAD", "refs/heads/master"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "clone", "--branch", "master", str(remote), str(clone)],
        check=True,
        capture_output=True,
    )
    _git(clone, "config", "user.email", "vcfd@example.test")
    _git(clone, "config", "user.name", "vCFD Test")
    _git(clone, "config", "commit.gpgsign", "false")
    (clone / "cases" / "workspace").mkdir(parents=True, exist_ok=True)
    return remote, clone


def _settings_for_clone(tmp_path: Path, clone: Path) -> tuple[Settings, Path]:
    cases_root = clone / "cases" / "workspace"
    projects_root = clone / "cases" / "projects"
    settings = Settings(
        cases_root=cases_root,
        templates_root=REPO / "cases" / "templates",
        projects_root=projects_root,
        jobs_root=tmp_path / "jobs",
        openfoam_mode=OpenFOAMMode.DOCKER,
        max_concurrent_jobs=4,
        default_job_timeout_sec=60,
        auto_open_paraview=False,
    )
    settings.ensure_dirs()
    srv._init(settings)
    return settings, cases_root


def _stub_gh_runner(argv, cwd):  # noqa: ANN001
    args = list(argv)
    if args[:1] == ["gh"]:
        if args[:2] == ["gh", "--version"]:
            return CommandResult(0, "gh version 2.0.0\n", args)
        if args[:3] == ["gh", "auth", "status"]:
            return CommandResult(0, "Logged in to github.com\n", args)
        if args[:3] == ["gh", "pr", "create"]:
            return CommandResult(0, "https://github.com/gpu7/vCFD/pull/99\n", args)
        if args[:3] == ["gh", "pr", "merge"]:
            return CommandResult(0, "auto-merge enabled\n", args)
        return CommandResult(1, f"unexpected gh command: {args}", args)
    return default_run(args, cwd)


def _assert_worktree_archive_success(
    *,
    clone: Path,
    remote: Path,
    result: dict,
    dirty_gitignore: str | None = None,
    dirty_readme: str | None = None,
) -> None:
    branch = "results/demo-project/2026-12-24_voice_run"
    assert result["success"] is True, result["summary"]
    assert result["data"]["pr_url"] == "https://github.com/gpu7/vCFD/pull/99"
    assert result["data"]["branch"] == branch
    assert result["data"]["commit_sha"]
    assert _git_out(clone, "rev-parse", "--abbrev-ref", "HEAD").strip() == "master"
    worktrees = [line for line in _git_out(clone, "worktree", "list").splitlines() if line.strip()]
    assert len(worktrees) == 1
    assert str(clone.resolve()) in worktrees[0]
    remote_branches = subprocess.run(
        ["git", "--git-dir", str(remote), "branch"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert branch in remote_branches
    results_md = subprocess.run(
        [
            "git",
            "--git-dir",
            str(remote),
            "show",
            f"{branch}:cases/projects/demo-project/results/2026-12-24_voice_run/RESULTS.md",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert "demo-project" in results_md
    pushed_gitignore = subprocess.run(
        ["git", "--git-dir", str(remote), "show", f"{branch}:.gitignore"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert "!cases/projects/demo-project/results/2026-12-24_voice_run/" in pushed_gitignore
    if dirty_gitignore is not None:
        assert "# local dirty edit" not in pushed_gitignore
        assert (clone / ".gitignore").read_text(encoding="utf-8") == dirty_gitignore
    if dirty_readme is not None:
        assert (clone / "README.md").read_text(encoding="utf-8") == dirty_readme
        pushed_readme = subprocess.run(
            ["git", "--git-dir", str(remote), "show", f"{branch}:README.md"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        assert pushed_readme == "seed\n"
    names = subprocess.run(
        ["git", "--git-dir", str(remote), "ls-tree", "-r", "--name-only", branch],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    assert "unrelated.txt" not in names
    assert not (clone / "cases" / "projects" / "demo-project" / "results").exists()


def test_open_pr_succeeds_on_clean_repo_with_isolated_worktree(tmp_path: Path) -> None:
    remote, clone = _clone_with_bare_remote(tmp_path)
    _settings, cases_root = _settings_for_clone(tmp_path, clone)
    case = _write_case(cases_root)
    result = archive_case_results(
        _settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
        run=_stub_gh_runner,
    )
    _assert_worktree_archive_success(clone=clone, remote=remote, result=result)
    assert _git_out(clone, "status", "--porcelain").strip() == ""


def test_open_pr_succeeds_with_unrelated_dirty_local_edits(tmp_path: Path) -> None:
    remote, clone = _clone_with_bare_remote(tmp_path)
    _settings, cases_root = _settings_for_clone(tmp_path, clone)
    case = _write_case(cases_root)
    gitignore = clone / ".gitignore"
    dirty_gitignore = gitignore.read_text(encoding="utf-8") + "# local dirty edit\n"
    gitignore.write_text(dirty_gitignore, encoding="utf-8")
    dirty_readme = "seed\nlocal edit\n"
    (clone / "README.md").write_text(dirty_readme, encoding="utf-8")
    (clone / "unrelated.txt").write_text("keep me\n", encoding="utf-8")
    result = archive_case_results(
        _settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
        run=_stub_gh_runner,
    )
    _assert_worktree_archive_success(
        clone=clone,
        remote=remote,
        result=result,
        dirty_gitignore=dirty_gitignore,
        dirty_readme=dirty_readme,
    )
    assert (clone / "unrelated.txt").read_text(encoding="utf-8") == "keep me\n"
    status = _git_out(clone, "status", "--porcelain")
    assert "README.md" in status
    assert ".gitignore" in status
    assert "unrelated.txt" in status


def test_missing_gh_blocks_pr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings, cases_root, _projects = _setup(tmp_path, mode=OpenFOAMMode.DOCKER)
    case = _write_case(cases_root)
    repo = settings.projects_root.parent.parent
    _init_git(repo)
    monkeypatch.setattr("vcfd.archive.shutil.which", lambda _name: None)

    def fake_run(argv, cwd):  # noqa: ANN001
        if list(argv)[:2] == ["git", "status"]:
            return CommandResult(0, "", list(argv))
        return CommandResult(127, "gh: not found", list(argv))

    monkeypatch.setattr("vcfd.archive.default_run", fake_run)
    result = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
    )
    assert result["success"] is False
    assert "gh" in result["summary"].lower()
    assert not (settings.projects_root / "demo-project" / "results").exists()


def test_unauthenticated_gh_blocks_pr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings, cases_root, _projects = _setup(tmp_path, mode=OpenFOAMMode.DOCKER)
    case = _write_case(cases_root)
    repo = settings.projects_root.parent.parent
    _init_git(repo)
    monkeypatch.setattr("vcfd.archive.shutil.which", lambda _name: "/usr/bin/gh")

    def fake_run(argv, cwd):  # noqa: ANN001
        args = list(argv)
        if args[:2] == ["git", "status"]:
            return CommandResult(0, "", args)
        if args[:3] == ["gh", "auth", "status"]:
            return CommandResult(1, "You are not logged into any GitHub hosts.", args)
        return CommandResult(0, "", args)

    monkeypatch.setattr("vcfd.archive.default_run", fake_run)
    result = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
    )
    assert result["success"] is False
    assert "not authenticated" in result["summary"]


def _mock_pr(tmp_path: Path, *, auto_merge: bool) -> dict:
    settings, cases_root, projects_root = _setup(tmp_path, mode=OpenFOAMMode.MOCK)
    case = _write_case(cases_root)
    result = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        auto_merge=auto_merge,
        confirm=True,
    )
    assert result["success"] is True
    dest = projects_root / "demo-project" / "results" / "2026-12-24_voice_run"
    assert (dest / "RESULTS.md").is_file()
    return result


def test_mock_git_gh_sequence_without_auto_merge(tmp_path: Path) -> None:
    result = _mock_pr(tmp_path, auto_merge=False)
    data = result["data"]
    commands = data["commands"]
    assert commands[0] == [
        "git",
        "worktree",
        "add",
        "-b",
        "results/demo-project/2026-12-24_voice_run",
        "<worktree>",
        "origin/master",
    ]
    assert commands[1][0:3] == ["git", "add", "--"]
    staged = commands[1][3:]
    assert "cases/projects/demo-project/results/2026-12-24_voice_run" in staged
    assert ".gitignore" in staged
    assert "cases/projects/.gitignore" in staged
    assert "cases/projects/demo-project/case.yaml" in staged
    assert "cases/projects/demo-project/README.md" in staged
    assert commands[2][0:2] == ["git", "commit"]
    assert commands[3] == ["git", "rev-parse", "HEAD"]
    assert commands[4] == [
        "git",
        "push",
        "-u",
        "origin",
        "results/demo-project/2026-12-24_voice_run",
    ]
    assert commands[5][:6] == ["gh", "pr", "create", "--base", "master", "--head"]
    assert all(isinstance(part, str) for cmd in commands for part in cmd)
    assert data["pr_url"].startswith("https://github.com/")
    assert data["branch"] == "results/demo-project/2026-12-24_voice_run"
    assert data["commit_sha"]
    assert data["archived_files"]
    assert data["mock"] is True
    assert not any(cmd[:3] == ["gh", "pr", "merge"] for cmd in commands)


def test_mock_git_gh_sequence_with_auto_merge(tmp_path: Path) -> None:
    result = _mock_pr(tmp_path, auto_merge=True)
    commands = result["data"]["commands"]
    merge = commands[-1]
    assert merge[0:3] == ["gh", "pr", "merge"]
    assert merge[-2:] == ["--squash", "--auto"]
    assert result["data"]["pr_url"] in merge
    assert result["data"]["auto_merge"] is True
