"""archive_case_results dry-run, path jail, local bundle, and mocked git/gh."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest

from vcfd.archive import (
    MAX_FILE_BYTES,
    CommandResult,
    _cleanup_archive_worktree,
    archive_case_results,
    archive_git_timeout_sec,
    default_run,
)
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
        (repo / "cases" / "public_demos.json").write_text(
            '{"templates": ["hagen_poiseuille"], "projects": ["demo-project"]}\n',
            encoding="utf-8",
        )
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
        json.dumps(
            {
                "name": name,
                "project": "demo-project",
                "solver": "simpleFoam",
                "classification": "public_demo",
                "approved_public": True,
            }
        )
        + "\n",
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
    (analysis / "residuals.csv").write_text("iteration,Ux_initial\n1,1e-5\n", encoding="utf-8")
    (analysis / "continuity.csv").write_text(
        "iteration,local,global,cumulative\n1,1e-6,1e-7,1e-7\n", encoding="utf-8"
    )
    (analysis / "profile.csv").write_text("x,u\n0,2\n", encoding="utf-8")
    (analysis / "mesh_convergence.json").write_text('{"iterations": 2}\n', encoding="utf-8")
    (analysis / "residuals.svg").write_text("<svg></svg>\n", encoding="utf-8")
    (analysis / "profile.svg").write_text("<svg></svg>\n", encoding="utf-8")
    (case / "validation_summary.json").write_text(
        json.dumps(
            {
                "schema": "vcfd.validation_summary.v1",
                "case": name,
                "time": "500",
                "geometry": "circular_pipe_3d",
                "reference": "developed_gradient",
                "success": True,
                "validating": True,
                "openfoam_mode": "docker",
                "summary": "Compact Hagen-Poiseuille comparison.",
                "analytical_inputs": {
                    "diameter_m": 1.0,
                    "radius_m": 0.5,
                    "length_m": 10.0,
                    "nu": 0.01,
                    "rho": 1.0,
                    "u_bulk": 1.0,
                    "re": 100.0,
                },
                "u_max": {
                    "sampled": 1.98,
                    "analytical": 2.0,
                    "rel_error": 0.01,
                    "sample_x_min": 7.0,
                    "sample_x_max": 9.0,
                },
                "dpdx": {
                    "sampled_pa_per_m": -0.33,
                    "analytical_pa_per_m": -0.32,
                    "rel_error": 0.03,
                    "planes_m": [7.0, 9.0],
                },
                "pressure_drop": {
                    "sampled_pa": 3.3,
                    "analytical_pa": 3.2,
                    "rel_error": 0.03,
                },
                "mass_balance": {
                    "inlet_phi": -0.78,
                    "outlet_phi": 0.78,
                    "rel_error": 0.0,
                },
                "profile_errors": {
                    "max_abs_error": 0.02,
                    "mean_abs_error": 0.01,
                    "max_rel_error": 0.01,
                    "rel_error_normalization": "centerline_velocity",
                },
                "n_points": 4000,
                "radial_profile": [{"r": 0.1, "u": 1.9, "n_cells": 10}],
            }
        )
        + "\n",
        encoding="utf-8",
    )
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
    assert "validation_summary.json" in copied
    assert "analysis/residuals.csv" in copied
    assert "analysis/continuity.csv" in copied
    assert "analysis/profile.csv" in copied
    assert "analysis/mesh_convergence.json" in copied
    assert "analysis/residuals.svg" in copied
    assert "analysis/profile.svg" in copied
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
    bad_project = srv.archive_case_results(case_dir=str(case), project_name="../etc", confirm=False)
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
    assert (dest / "validation_summary.json").is_file()
    assert (dest / "analysis" / "residuals.csv").is_file()
    assert (dest / "analysis" / "mesh_convergence.json").is_file()
    assert "validation_summary.json" in results_text
    assert "axis/window Umax" in results_text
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
    proc = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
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
    (seed / "cases" / "public_demos.json").write_text(
        '{"templates": ["hagen_poiseuille"], "projects": ["demo-project"]}\n',
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    _git(seed, "init")
    _git(seed, "config", "user.email", "vcfd@example.test")
    _git(seed, "config", "user.name", "vCFD Test")
    _git(seed, "config", "commit.gpgsign", "false")
    _git(seed, "checkout", "-B", "master")
    _git(
        seed,
        "add",
        ".gitignore",
        "cases/projects/.gitignore",
        "README.md",
        "cases/public_demos.json",
    )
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


_STUB_PR_URL = "https://github.com/gpu7/vCFD/pull/99"
_STUB_CREATED_HEADS: set[str] = set()


def _stub_gh_runner(argv, cwd):  # noqa: ANN001
    args = list(argv)
    if args[:1] == ["gh"]:
        if args[:2] == ["gh", "--version"]:
            return CommandResult(0, "gh version 2.0.0\n", args)
        if args[:3] == ["gh", "auth", "status"]:
            return CommandResult(0, "Logged in to github.com\n", args)
        if args[:3] == ["gh", "pr", "create"]:
            if "--head" in args:
                _STUB_CREATED_HEADS.add(args[args.index("--head") + 1])
            return CommandResult(0, f"{_STUB_PR_URL}\n", args)
        if args[:3] == ["gh", "pr", "list"]:
            head = args[args.index("--head") + 1] if "--head" in args else ""
            if head in _STUB_CREATED_HEADS:
                payload = [{"url": _STUB_PR_URL, "state": "OPEN", "number": 99}]
                return CommandResult(0, json.dumps(payload) + "\n", args)
            return CommandResult(0, "[]\n", args)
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
    assert result["data"]["committed"] is True
    assert result["data"]["pushed"] is True
    assert "Committed " in result["summary"]
    assert "Pushed: yes." in result["summary"]
    assert _git_out(clone, "rev-parse", "--abbrev-ref", "HEAD").strip() == "master"
    if branch in {
        line.strip()
        for line in _git_out(clone, "branch", "--format", "%(refname:short)").splitlines()
        if line.strip()
    }:
        upstream = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", f"{branch}@{{upstream}}"],
            cwd=clone,
            capture_output=True,
            text=True,
            check=False,
        )
        if upstream.returncode == 0:
            assert upstream.stdout.strip() not in {"origin/master", "master"}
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
        "--no-track",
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
    assert "cases/projects/demo-project/vcfd.json" in staged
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


def _pdf_text(path: Path) -> str:
    return path.read_bytes().decode("latin-1", errors="replace")


def _assert_valid_report_pdf(path: Path, *, case_name: str) -> None:
    data = path.read_bytes()
    assert data.startswith(b"%PDF-")
    assert b"%%EOF" in data
    assert b"xref" in data
    assert b"trailer" in data
    assert len(data) > 200
    text = data.decode("latin-1", errors="replace")
    assert case_name in text
    assert "Professional Engineering" in text
    assert "CFD simulation and modeling" in text
    assert "v2506" in text


def test_allow_list_preserves_dat_and_pdf(tmp_path: Path) -> None:
    settings, cases_root, projects_root = _setup(tmp_path)
    case = _write_case(cases_root)
    dat = case / "postProcessing" / "inletPhi" / "0" / "surfaceFieldValue.dat"
    dat.parent.mkdir(parents=True)
    dat.write_text("# Time sum(phi)\n1 -0.1\n", encoding="utf-8")
    (case / "analysis" / "prior.pdf").write_bytes(b"%PDF-1.4\nprior\n%%EOF\n")
    preview = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_date="2026-12-24",
        confirm=False,
    )
    copied = {item["path"] for item in preview["data"]["files_to_copy"]}
    assert "postProcessing/inletPhi/0/surfaceFieldValue.dat" in copied
    assert "analysis/prior.pdf" in copied
    result = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=False,
        confirm=True,
    )
    assert result["success"] is True
    dest = projects_root / "demo-project" / "results" / "2026-12-24_voice_run"
    assert (dest / "postProcessing" / "inletPhi" / "0" / "surfaceFieldValue.dat").is_file()
    assert (dest / "analysis" / "prior.pdf").is_file()
    assert "deliverables" not in result["data"] or result["data"]["deliverables"] is False
    assert not (dest / "REPORT.pdf").exists()
    assert not (dest / "HANDOFF.md").exists()
    assert settings.projects_root == projects_root


def test_deliverables_false_keeps_default_archive(tmp_path: Path) -> None:
    _settings, cases_root, projects_root = _setup(tmp_path)
    case = _write_case(cases_root)
    result = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=False,
        confirm=True,
        deliverables=False,
    )
    assert result["success"] is True
    dest = projects_root / "demo-project" / "results" / "2026-12-24_voice_run"
    assert (dest / "RESULTS.md").is_file()
    assert not (dest / "REPORT.pdf").exists()
    assert not (dest / "HANDOFF.md").exists()
    assert "report_pdf" not in result["data"]
    assert "handoff_md" not in result["data"]


def _write_full_deliverable_inputs(case: Path) -> None:
    analysis = case / "analysis"
    analysis.mkdir(exist_ok=True)
    (analysis / "residuals.csv").write_text("iteration,Ux_initial\n1,1e-5\n", encoding="utf-8")
    (analysis / "continuity.csv").write_text(
        "iteration,local,global,cumulative\n1,1e-6,1e-7,1e-7\n", encoding="utf-8"
    )
    (analysis / "profile.csv").write_text("x,u\n0,0.2\n", encoding="utf-8")
    (analysis / "mesh_convergence.json").write_text(
        json.dumps(
            {
                "check_mesh": {
                    "present": True,
                    "passed": True,
                    "cells": 1000,
                    "max_non_orthogonality": 12.5,
                },
                "iterations": 42,
                "converged": True,
                "final_residuals": {"Ux": 1.0e-5, "p": 3.0e-5},
                "residuals_meet_control": True,
                "continuity": {"local": 1.0e-6, "global": 1.0e-7, "cumulative": 1.0e-7},
                "mass_balance": {
                    "inlet_phi": -0.1,
                    "outlet_phi": 0.1,
                    "relative": 0.0,
                },
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (case / "log.checkMesh").write_text(
        "Mesh stats\n    cells: 1000\nMax non-orthogonality = 12.5 OK.\nMesh OK.\n",
        encoding="utf-8",
    )
    renders = case / "renders"
    renders.mkdir()
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    (renders / "velocity_slice.png").write_bytes(png)
    (renders / "pressure_slice.png").write_bytes(png)
    (renders / "mesh_overview.png").write_bytes(png)
    dat = case / "postProcessing" / "outletPhi" / "0" / "surfaceFieldValue.dat"
    dat.parent.mkdir(parents=True)
    dat.write_text("# Time sum(phi)\n1 0.1\n", encoding="utf-8")


def test_deliverables_true_writes_report_and_handoff_with_full_inputs(tmp_path: Path) -> None:
    _settings, cases_root, projects_root = _setup(tmp_path)
    case = _write_case(cases_root)
    _write_full_deliverable_inputs(case)
    preview = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_date="2026-12-24",
        confirm=False,
        deliverables=True,
    )
    assert preview["success"] is True
    assert preview["data"]["deliverables"] is True
    assert preview["data"]["generated_files"] == ["HANDOFF.md", "REPORT.pdf"]
    assert "HANDOFF.md" in preview["summary"]
    result = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        summary_notes="Client package.",
        open_pr=False,
        confirm=True,
        deliverables=True,
    )
    assert result["success"] is True
    dest = projects_root / "demo-project" / "results" / "2026-12-24_voice_run"
    assert result["data"]["report_pdf"].endswith("REPORT.pdf")
    assert result["data"]["handoff_md"].endswith("HANDOFF.md")
    _assert_valid_report_pdf(dest / "REPORT.pdf", case_name="pipe_demo")
    handoff = (dest / "HANDOFF.md").read_text(encoding="utf-8")
    assert "pipe_demo" in handoff
    assert "simpleFoam" in handoff
    assert "v2506" in handoff
    assert "1000" in handoff
    assert "package_client_case.sh" in handoff
    assert "Professional Engineering (PE) design sign-off" in handoff
    assert "velocity_slice.png" in handoff
    assert "residuals.csv" in handoff
    assert (dest / "renders" / "velocity_slice.png").is_file()
    assert (dest / "analysis" / "mesh_convergence.json").is_file()
    assert (dest / "log.checkMesh").is_file()
    results_md = (dest / "RESULTS.md").read_text(encoding="utf-8")
    assert "REPORT.pdf" in results_md
    assert "HANDOFF.md" in results_md
    pdf_text = _pdf_text(dest / "REPORT.pdf")
    assert "pipe_demo" in pdf_text
    assert "simpleFoam" in pdf_text


def test_deliverables_true_degrades_with_minimal_inputs(tmp_path: Path) -> None:
    settings, cases_root, projects_root = _setup(tmp_path)
    case = cases_root / "bare_case"
    case.mkdir()
    (case / "notes.txt").write_text("minimal\n", encoding="utf-8")
    (case / "vcfd.json").write_text(
        json.dumps(
            {
                "name": "bare_case",
                "project": "demo-project",
                "classification": "public_demo",
                "approved_public": True,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    result = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="minimal",
        run_date="2026-12-24",
        open_pr=False,
        confirm=True,
        deliverables=True,
    )
    assert result["success"] is True
    dest = projects_root / "demo-project" / "results" / "2026-12-24_minimal"
    _assert_valid_report_pdf(dest / "REPORT.pdf", case_name="bare_case")
    handoff = (dest / "HANDOFF.md").read_text(encoding="utf-8")
    assert "bare_case" in handoff
    assert "not available" in handoff or "not present" in handoff
    assert "Professional Engineering (PE) design sign-off" in handoff
    assert "package_client_case.sh" in handoff
    assert result["data"]["report_pdf"].endswith("REPORT.pdf")
    assert result["data"]["handoff_md"].endswith("HANDOFF.md")


def _worktree_count(repo: Path) -> int:
    lines = [line for line in _git_out(repo, "worktree", "list").splitlines() if line.strip()]
    return len(lines)


def _local_branches(repo: Path) -> set[str]:
    output = _git_out(repo, "branch", "--format", "%(refname:short)")
    return {line.strip() for line in output.splitlines() if line.strip()}


def _fs_snapshot(repo: Path) -> dict[str, str]:
    snapshot: dict[str, str] = {}
    for path in sorted(repo.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(repo)
        if rel.parts and rel.parts[0] == ".git":
            continue
        snapshot[str(rel)] = path.read_text(encoding="utf-8", errors="replace")
    return snapshot


def test_dry_run_is_read_only_on_git_repo(tmp_path: Path) -> None:
    _STUB_CREATED_HEADS.clear()
    _remote, clone = _clone_with_bare_remote(tmp_path)
    settings, cases_root = _settings_for_clone(tmp_path, clone)
    case = _write_case(cases_root)
    before_branches = _local_branches(clone)
    before_worktrees = _worktree_count(clone)
    before_files = _fs_snapshot(clone)
    before_status = _git_out(clone, "status", "--porcelain")
    calls: list[list[str]] = []

    def recording_run(argv, cwd):  # noqa: ANN001
        calls.append(list(argv))
        return _stub_gh_runner(argv, cwd)

    preview = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=False,
        run=recording_run,
    )
    assert preview["success"] is True
    assert preview["data"]["dry_run"] is True
    assert preview["data"]["branch_exists_local"] is False
    assert preview["data"]["branch_exists_origin"] is False
    assert "Dry-run writes nothing" in preview["summary"]
    mutating = [
        cmd
        for cmd in calls
        if cmd[:2] in (["git", "worktree"], ["git", "commit"], ["git", "push"], ["git", "branch"])
        or cmd[:3] == ["gh", "pr", "create"]
        or cmd[:2] == ["git", "fetch"]
        or cmd[:2] == ["git", "checkout"]
    ]
    assert mutating == []
    assert _local_branches(clone) == before_branches
    assert _worktree_count(clone) == before_worktrees
    assert _fs_snapshot(clone) == before_files
    assert _git_out(clone, "status", "--porcelain") == before_status
    assert not (clone / "cases" / "projects" / "demo-project").exists()


def test_preview_then_confirm_same_run_label_succeeds(tmp_path: Path) -> None:
    _STUB_CREATED_HEADS.clear()
    remote, clone = _clone_with_bare_remote(tmp_path)
    settings, cases_root = _settings_for_clone(tmp_path, clone)
    case = _write_case(cases_root)
    preview = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=False,
        run=_stub_gh_runner,
    )
    assert preview["success"] is True
    assert "already exists" not in preview["summary"]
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
    _assert_worktree_archive_success(clone=clone, remote=remote, result=result)


def test_preview_warns_when_archive_branch_already_exists(tmp_path: Path) -> None:
    _STUB_CREATED_HEADS.clear()
    _remote, clone = _clone_with_bare_remote(tmp_path)
    settings, cases_root = _settings_for_clone(tmp_path, clone)
    case = _write_case(cases_root)
    branch = "results/demo-project/2026-12-24_voice_run"
    _git(clone, "branch", branch)
    before_files = _fs_snapshot(clone)
    preview = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=False,
        run=_stub_gh_runner,
    )
    assert preview["success"] is True
    assert preview["data"]["dry_run"] is True
    assert preview["data"]["branch_exists_local"] is True
    assert preview["warnings"]
    assert branch in preview["summary"]
    assert "reuse" in preview["summary"]
    assert "fresh run_label" not in preview["summary"]
    assert "Dry-run writes nothing" in preview["summary"]
    assert _fs_snapshot(clone) == before_files
    assert _worktree_count(clone) == 1
    assert branch in _local_branches(clone)


def test_confirm_returns_existing_pr_for_same_run_label(tmp_path: Path) -> None:
    _STUB_CREATED_HEADS.clear()
    remote, clone = _clone_with_bare_remote(tmp_path)
    settings, cases_root = _settings_for_clone(tmp_path, clone)
    case = _write_case(cases_root)
    first = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
        run=_stub_gh_runner,
    )
    _assert_worktree_archive_success(clone=clone, remote=remote, result=first)
    creates: list[list[str]] = []

    def recording_run(argv, cwd):  # noqa: ANN001
        args = list(argv)
        if args[:3] == ["gh", "pr", "create"]:
            creates.append(args)
        return _stub_gh_runner(argv, cwd)

    retry = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
        run=recording_run,
    )
    assert retry["success"] is True, retry["summary"]
    assert retry["data"]["pr_url"] == _STUB_PR_URL
    assert retry["data"]["reused_pr"] is True
    assert retry["data"]["pushed"] is True
    assert _STUB_PR_URL in retry["summary"]
    assert "new run_label" not in retry["summary"]
    assert creates == []
    assert _worktree_count(clone) == 1
    assert _git_out(clone, "rev-parse", "--abbrev-ref", "HEAD").strip() == "master"


def test_failed_archive_cleans_worktree_and_unpushed_branch(tmp_path: Path) -> None:
    _STUB_CREATED_HEADS.clear()
    remote, clone = _clone_with_bare_remote(tmp_path)
    settings, cases_root = _settings_for_clone(tmp_path, clone)
    case = _write_case(cases_root)
    branch = "results/demo-project/2026-12-24_voice_run"

    def fail_commit(argv, cwd):  # noqa: ANN001
        args = list(argv)
        if args[:2] == ["git", "commit"]:
            return CommandResult(1, "commit boom", args)
        return _stub_gh_runner(argv, cwd)

    failed = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
        run=fail_commit,
    )
    assert failed["success"] is False
    assert "git commit failed" in failed["summary"]
    assert failed["data"]["dry_run"] is False
    assert _worktree_count(clone) == 1
    assert branch not in _local_branches(clone)
    pushed = subprocess.run(
        ["git", "--git-dir", str(remote), "rev-parse", "--verify", branch],
        capture_output=True,
        text=True,
        check=False,
    )
    assert pushed.returncode != 0
    assert _git_out(clone, "status", "--porcelain").strip() == ""
    assert not (clone / "cases" / "projects" / "demo-project" / "results").exists()

    retry = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
        run=_stub_gh_runner,
    )
    _assert_worktree_archive_success(clone=clone, remote=remote, result=retry)


def test_preview_skips_oversized_validation_json_and_keeps_summary(tmp_path: Path) -> None:
    _settings, cases_root, projects_root = _setup(tmp_path)
    case = _write_case(cases_root)
    (case / "validation.json").write_bytes(b"x" * (MAX_FILE_BYTES + 10))
    preview = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_label="r1_tight",
        run_date="2026-12-30",
        confirm=False,
    )
    assert preview["success"] is True
    copied = {item["path"] for item in preview["data"]["files_to_copy"]}
    assert "validation_summary.json" in copied
    assert "validation.json" not in copied
    assert "analysis/residuals.csv" in copied
    assert "analysis/continuity.csv" in copied
    assert "analysis/profile.csv" in copied
    assert "analysis/mesh_convergence.json" in copied
    assert "analysis/residuals.svg" in copied
    assert "analysis/profile.svg" in copied
    skipped = {item["path"]: item["reason"] for item in preview["data"]["skipped"]}
    assert "validation.json" in skipped
    assert "per-file cap" in skipped["validation.json"]
    assert "compact validation_summary.json was archived instead" in skipped["validation.json"]
    assert "validation_summary.json was archived instead" in preview["summary"]
    result = srv.archive_case_results(
        case_dir=str(case),
        project_name="demo-project",
        run_label="r1_tight",
        run_date="2026-12-30",
        open_pr=False,
        confirm=True,
    )
    assert result["success"] is True
    dest = projects_root / "demo-project" / "results" / "2026-12-30_r1_tight"
    assert (dest / "validation_summary.json").is_file()
    assert not (dest / "validation.json").exists()
    assert (dest / "analysis" / "residuals.csv").is_file()
    results_text = (dest / "RESULTS.md").read_text(encoding="utf-8")
    assert "validation_summary.json" in results_text
    assert "compact validation_summary.json was archived instead" in results_text
    assert "axis/window Umax" in results_text
    assert "dp/dx" in results_text
    assert "validation_summary.json was archived instead" in result["summary"]


def test_archive_git_timeout_default_and_clamp(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VCFD_ARCHIVE_GIT_TIMEOUT_SEC", raising=False)
    assert archive_git_timeout_sec() == 300
    monkeypatch.setenv("VCFD_ARCHIVE_GIT_TIMEOUT_SEC", "180")
    assert archive_git_timeout_sec() == 180
    monkeypatch.setenv("VCFD_ARCHIVE_GIT_TIMEOUT_SEC", "5")
    assert archive_git_timeout_sec() == 30
    monkeypatch.setenv("VCFD_ARCHIVE_GIT_TIMEOUT_SEC", "5000")
    assert archive_git_timeout_sec() == 900
    monkeypatch.setenv("VCFD_ARCHIVE_GIT_TIMEOUT_SEC", "nope")
    assert archive_git_timeout_sec() == 300


def test_default_run_reports_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("vcfd.archive.archive_git_timeout_sec", lambda: 1)
    result = default_run(["sleep", "2"], tmp_path)
    assert result.returncode == 124
    assert "timed out after 1 seconds" in result.output


def test_slow_push_succeeds(tmp_path: Path) -> None:
    _STUB_CREATED_HEADS.clear()
    remote, clone = _clone_with_bare_remote(tmp_path)
    settings, cases_root = _settings_for_clone(tmp_path, clone)
    case = _write_case(cases_root)

    def slow_push(argv, cwd):  # noqa: ANN001
        args = list(argv)
        if args[:2] == ["git", "push"]:
            time.sleep(0.3)
        return _stub_gh_runner(argv, cwd)

    result = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
        run=slow_push,
    )
    _assert_worktree_archive_success(clone=clone, remote=remote, result=result)


def test_failed_push_keeps_unpushed_commit_and_retry_succeeds(tmp_path: Path) -> None:
    _STUB_CREATED_HEADS.clear()
    remote, clone = _clone_with_bare_remote(tmp_path)
    settings, cases_root = _settings_for_clone(tmp_path, clone)
    case = _write_case(cases_root)
    branch = "results/demo-project/2026-12-24_voice_run"

    def fail_push(argv, cwd):  # noqa: ANN001
        args = list(argv)
        if args[:2] == ["git", "push"]:
            return CommandResult(1, "push boom", args)
        return _stub_gh_runner(argv, cwd)

    failed = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
        run=fail_push,
    )
    assert failed["success"] is False
    assert failed["data"]["committed"] is True
    assert failed["data"]["commit_sha"]
    assert failed["data"]["pushed"] is False
    assert failed["data"]["branch_kept"] is True
    assert "Pushed: no." in failed["summary"]
    assert "git push failed" in failed["summary"]
    assert "new run_label" not in failed["summary"]
    assert branch in _local_branches(clone)
    assert _worktree_count(clone) == 1
    sha = _git_out(clone, "rev-parse", branch).strip()
    assert sha == failed["data"]["commit_sha"]
    pushed = subprocess.run(
        ["git", "--git-dir", str(remote), "rev-parse", "--verify", branch],
        capture_output=True,
        text=True,
        check=False,
    )
    assert pushed.returncode != 0

    retry = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
        run=_stub_gh_runner,
    )
    _assert_worktree_archive_success(clone=clone, remote=remote, result=retry)
    assert retry["data"]["commit_sha"] == sha


def test_push_timeout_keeps_branch_and_cleans_worktree(tmp_path: Path) -> None:
    _STUB_CREATED_HEADS.clear()
    remote, clone = _clone_with_bare_remote(tmp_path)
    settings, cases_root = _settings_for_clone(tmp_path, clone)
    case = _write_case(cases_root)
    branch = "results/demo-project/2026-12-24_voice_run"

    def timeout_push(argv, cwd):  # noqa: ANN001
        args = list(argv)
        if args[:2] == ["git", "push"]:
            return CommandResult(124, "timed out after 300 seconds", args)
        return _stub_gh_runner(argv, cwd)

    failed = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
        run=timeout_push,
    )
    assert failed["success"] is False
    assert "timed out" in failed["summary"]
    assert failed["data"]["committed"] is True
    assert failed["data"]["pushed"] is False
    assert branch in _local_branches(clone)
    assert _worktree_count(clone) == 1
    assert _git_out(clone, "status", "--porcelain").strip() == ""
    remote_branch = subprocess.run(
        ["git", "--git-dir", str(remote), "rev-parse", "--verify", branch],
        capture_output=True,
        text=True,
        check=False,
    )
    assert remote_branch.returncode != 0


def test_confirm_reuses_preexisting_local_archive_branch(tmp_path: Path) -> None:
    _STUB_CREATED_HEADS.clear()
    remote, clone = _clone_with_bare_remote(tmp_path)
    settings, cases_root = _settings_for_clone(tmp_path, clone)
    case = _write_case(cases_root)
    branch = "results/demo-project/2026-12-24_voice_run"
    _git(clone, "branch", branch)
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
    _assert_worktree_archive_success(clone=clone, remote=remote, result=result)


def test_confirm_reuses_preexisting_remote_branch_without_pr(tmp_path: Path) -> None:
    _STUB_CREATED_HEADS.clear()
    remote, clone = _clone_with_bare_remote(tmp_path)
    settings, cases_root = _settings_for_clone(tmp_path, clone)
    case = _write_case(cases_root)
    first = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
        run=_stub_gh_runner,
    )
    _assert_worktree_archive_success(clone=clone, remote=remote, result=first)
    branch = "results/demo-project/2026-12-24_voice_run"
    _git(clone, "branch", "-D", branch)
    _STUB_CREATED_HEADS.clear()
    retry = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
        run=_stub_gh_runner,
    )
    _assert_worktree_archive_success(clone=clone, remote=remote, result=retry)
    assert retry["data"]["pr_url"] == _STUB_PR_URL


def test_leftover_archive_worktree_is_reused_then_removed(tmp_path: Path) -> None:
    _STUB_CREATED_HEADS.clear()
    remote, clone = _clone_with_bare_remote(tmp_path)
    settings, cases_root = _settings_for_clone(tmp_path, clone)
    case = _write_case(cases_root)
    branch = "results/demo-project/2026-12-24_voice_run"

    def fail_push(argv, cwd):  # noqa: ANN001
        args = list(argv)
        if args[:2] == ["git", "push"]:
            return CommandResult(1, "push boom", args)
        return _stub_gh_runner(argv, cwd)

    failed = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
        run=fail_push,
    )
    assert failed["success"] is False
    leftover_parent = tmp_path / "vcfd-archive-wt-leftover"
    leftover = leftover_parent / "checkout"
    leftover_parent.mkdir()
    _git(clone, "worktree", "add", str(leftover), branch)
    assert _worktree_count(clone) == 2
    retry = archive_case_results(
        settings,
        case_dir=str(case),
        project_name="demo-project",
        run_label="voice_run",
        run_date="2026-12-24",
        open_pr=True,
        confirm=True,
        run=_stub_gh_runner,
    )
    _assert_worktree_archive_success(clone=clone, remote=remote, result=retry)
    assert not leftover.exists()
    assert _worktree_count(clone) == 1


def test_unrelated_existing_branch_is_not_overwritten(tmp_path: Path) -> None:
    _STUB_CREATED_HEADS.clear()
    _remote, clone = _clone_with_bare_remote(tmp_path)
    settings, cases_root = _settings_for_clone(tmp_path, clone)
    case = _write_case(cases_root)
    branch = "results/demo-project/2026-12-24_voice_run"
    _git(clone, "checkout", "-b", branch)
    (clone / "unrelated.txt").write_text("nope\n", encoding="utf-8")
    _git(clone, "add", "unrelated.txt")
    _git(clone, "commit", "-m", "unrelated")
    _git(clone, "checkout", "master")
    before = _git_out(clone, "rev-parse", branch).strip()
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
    assert "does not contain an archive commit" in result["summary"]
    assert "new run_label" not in result["summary"]
    assert _git_out(clone, "rev-parse", branch).strip() == before
    assert _worktree_count(clone) == 1


def test_archive_worktree_cleanup_removes_leftover_venv(tmp_path: Path) -> None:
    worktree = tmp_path / "checkout"
    venv = worktree / ".venv" / "lib"
    venv.mkdir(parents=True)
    (venv / "marker.txt").write_text("leftover\n", encoding="utf-8")
    _cleanup_archive_worktree(default_run, tmp_path, worktree)
    assert not worktree.exists()
    assert not venv.exists()
