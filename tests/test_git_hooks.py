"""Git hooks reuse the main worktree environment and still run the guard."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HOOKS = REPO / "scripts" / "git-hooks"


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "main"
    repo.mkdir()
    (repo / "README.md").write_text("main\n", encoding="utf-8")
    (repo / "src").mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "vcfd@example.test")
    _git(repo, "config", "user.name", "vCFD Test")
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "init")
    return repo


def _write_stub_python(venv_python: Path, marker: Path) -> None:
    venv_python.parent.mkdir(parents=True)
    venv_python.write_text(
        "#!/usr/bin/env python3\n"
        "import os, sys\n"
        f"marker = {str(marker)!r}\n"
        "with open(marker, 'w', encoding='utf-8') as handle:\n"
        "    handle.write(sys.argv[0] + '\\n')\n"
        "    handle.write(os.getcwd() + '\\n')\n"
        "    handle.write(' '.join(sys.argv[1:]) + '\\n')\n",
        encoding="utf-8",
    )
    venv_python.chmod(venv_python.stat().st_mode | stat.S_IEXEC)


def test_pre_push_from_worktree_reuses_main_venv(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    marker = tmp_path / "hook-ran.txt"
    stub = repo / ".venv" / "bin" / "python"
    _write_stub_python(stub, marker)
    worktree = tmp_path / "vcfd-archive-wt" / "checkout"
    worktree.parent.mkdir()
    _git(repo, "worktree", "add", "--detach", str(worktree), "HEAD")
    hook = HOOKS / "pre-push"
    env = os.environ.copy()
    env["PATH"] = "/usr/bin:/bin"
    ran = subprocess.run(
        ["bash", str(hook)],
        cwd=worktree,
        input="",
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert ran.returncode == 0, ran.stderr
    recorded = marker.read_text(encoding="utf-8").splitlines()
    assert Path(recorded[0]).resolve() == stub.resolve()
    assert Path(recorded[1]).resolve() == worktree.resolve()
    assert "vcfd.repo_guard check-push" in recorded[2]
    assert not (worktree / ".venv").exists()


def test_pre_commit_from_worktree_reuses_main_venv(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    marker = tmp_path / "hook-ran.txt"
    stub = repo / ".venv" / "bin" / "python"
    _write_stub_python(stub, marker)
    worktree = tmp_path / "checkout"
    _git(repo, "worktree", "add", "--detach", str(worktree), "HEAD")
    hook = HOOKS / "pre-commit"
    env = os.environ.copy()
    env["PATH"] = "/usr/bin:/bin"
    ran = subprocess.run(
        ["bash", str(hook)],
        cwd=worktree,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert ran.returncode == 0, ran.stderr
    recorded = marker.read_text(encoding="utf-8").splitlines()
    assert Path(recorded[0]).resolve() == stub.resolve()
    assert "vcfd.repo_guard check-staged" in recorded[2]
    assert not (worktree / ".venv").exists()


def test_installed_pre_push_still_runs_guard_from_archive_worktree(tmp_path: Path) -> None:
    worktree = tmp_path / "checkout"
    subprocess.run(
        ["git", "worktree", "add", "--detach", str(worktree), "HEAD"],
        cwd=REPO,
        check=True,
        capture_output=True,
        text=True,
    )
    try:
        hook = HOOKS / "pre-push"
        ran = subprocess.run(
            ["bash", str(hook)],
            cwd=worktree,
            input="",
            capture_output=True,
            text=True,
            check=False,
        )
        assert ran.returncode == 0, ran.stderr
        assert not (worktree / ".venv").exists()
    finally:
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(worktree)],
            cwd=REPO,
            check=False,
            capture_output=True,
            text=True,
        )
