"""Compact case-results archive for cases/projects/<name>/results/.

Dry-run by default. confirm=true writes a size-capped allow-list bundle.
open_pr=true then commits from an isolated git worktree and opens a GitHub
PR, leaving the caller's checkout and branch untouched. Mock mode records
the git/gh argv lists and does not touch the network.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from vcfd.config import OpenFOAMMode, Settings
from vcfd.deliverables import write_client_deliverables
from vcfd.mcp_server.responses import fail, ok

PROJECT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
RUN_LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,48}$")
RUN_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_BUNDLE_BYTES = 10 * 1024 * 1024
MAX_NOTES_CHARS = 2000
LOG_TAIL_BYTES = MAX_FILE_BYTES

ROOT_JSON_NAMES = frozenset(
    {"job.json", "vcfd.json", "validation.json", "validation_summary.json"}
)
ANALYSIS_SUFFIXES = frozenset({".csv", ".json", ".md", ".txt", ".png", ".svg", ".dat", ".pdf"})
ANALYSIS_DIRS = ("postProcessing", "figures", "analysis", "renders")
BUILD_RUN_ARTIFACT_NAMES = frozenset(
    {
        "residuals.csv",
        "continuity.csv",
        "profile.csv",
        "mesh_convergence.json",
        "residuals.svg",
        "profile.svg",
    }
)
VALIDATION_JSON_CAP_NOTE = (
    "compact validation_summary.json was archived instead"
)
BLOCKED_DIR_NAMES = frozenset({"vtk", "polymesh", "dynamiccode"})
BLOCKED_SUFFIXES = frozenset(
    {".vtk", ".vtu", ".vtp", ".stl", ".msh", ".zip", ".tar", ".tgz", ".gz", ".bz2", ".xz"}
)
TIME_DIR_RE = re.compile(r"^[0-9]+(\.[0-9]+)?$")
PR_URL_RE = re.compile(r"https://github\.com/[^\s]+/pull/\d+")
PR_NUMBER_RE = re.compile(r"/pull/(\d+)")
ARCHIVE_WORKTREE_MARK = "vcfd-archive-wt-"
DEFAULT_ARCHIVE_GIT_TIMEOUT_SEC = 300
MIN_ARCHIVE_GIT_TIMEOUT_SEC = 30
MAX_ARCHIVE_GIT_TIMEOUT_SEC = 900
TIMEOUT_RETURNCODE = 124

CommandRunner = Callable[[Sequence[str], Path], "CommandResult"]
ProgressFn = Callable[[str], None]


def archive_step_for_argv(argv: Sequence[str]) -> str | None:
    """Map a git/gh argv to a short archive step name."""
    args = [str(part) for part in argv]
    if args[:2] == ["git", "worktree"]:
        return "preparing worktree"
    if args[:2] == ["git", "add"]:
        return "staging files"
    if args[:2] == ["git", "commit"]:
        return "committing"
    if args[:2] == ["git", "push"]:
        return "pushing"
    if args[:3] == ["gh", "pr", "create"] or args[:3] == ["gh", "pr", "list"]:
        return "opening PR"
    if args[:3] == ["gh", "pr", "merge"]:
        return "requesting auto-merge"
    if args[:2] == ["gh", "auth"]:
        return "checking GitHub auth"
    return None


class ArchiveGitError(RuntimeError):
    """Git/GitHub archive failure, including commit and push state."""

    def __init__(
        self,
        message: str,
        *,
        pushed: bool = False,
        commit_sha: str = "",
        committed: bool = False,
    ) -> None:
        super().__init__(message)
        self.pushed = pushed
        self.commit_sha = commit_sha
        self.committed = committed or bool(commit_sha)


@dataclass
class CommandResult:
    returncode: int
    output: str
    argv: list[str]


@dataclass
class PlannedFile:
    source: Path
    relative: str
    size: int
    action: str  # copy | tail
    dest_relative: str


@dataclass
class SkippedFile:
    path: str
    reason: str
    size: int | None = None


@dataclass
class ArchivePlan:
    case_dir: Path
    case_name: str
    project_name: str
    run_label: str
    run_date: str
    folder_name: str
    dest_dir: Path
    dest_rel: str
    repo_root: Path
    files: list[PlannedFile] = field(default_factory=list)
    skipped: list[SkippedFile] = field(default_factory=list)
    gitignore_lines: list[str] = field(default_factory=list)
    projects_gitignore_lines: list[str] = field(default_factory=list)
    branch: str = ""
    summary_notes: str = ""
    open_pr: bool = True
    auto_merge: bool = False
    deliverables: bool = False
    total_bytes: int = 0


def archive_git_timeout_sec() -> int:
    """Seconds allowed for each archive git/gh command. Default is five minutes."""
    raw = os.environ.get("VCFD_ARCHIVE_GIT_TIMEOUT_SEC", "").strip()
    if not raw:
        return DEFAULT_ARCHIVE_GIT_TIMEOUT_SEC
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_ARCHIVE_GIT_TIMEOUT_SEC
    return max(MIN_ARCHIVE_GIT_TIMEOUT_SEC, min(value, MAX_ARCHIVE_GIT_TIMEOUT_SEC))


def _decode_captured(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def default_run(argv: Sequence[str], cwd: Path) -> CommandResult:
    timeout = archive_git_timeout_sec()
    try:
        proc = subprocess.run(
            list(argv),
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        return CommandResult(127, str(exc), list(argv))
    except subprocess.TimeoutExpired as exc:
        captured = _decode_captured(exc.stdout) + _decode_captured(exc.stderr)
        message = f"timed out after {timeout} seconds"
        if captured.strip():
            message = f"{message}. {captured.strip()}"
        return CommandResult(TIMEOUT_RETURNCODE, message, list(argv))
    out = (proc.stdout or "") + (proc.stderr or "")
    return CommandResult(proc.returncode, out, list(argv))


def _command_error(action: str, result: CommandResult) -> str:
    detail = result.output.strip()
    if result.returncode == TIMEOUT_RETURNCODE:
        timeout = archive_git_timeout_sec()
        message = f"{action} timed out after {timeout} seconds."
        if detail and detail != f"timed out after {timeout} seconds":
            extra = detail
            prefix = f"timed out after {timeout} seconds. "
            if extra.startswith(prefix):
                extra = extra[len(prefix) :]
            return f"{message} {extra}".strip()
        return message
    if detail:
        return f"{action} failed. {detail}"
    return f"{action} failed."


def validate_project_name(name: str) -> str:
    if not name or not PROJECT_NAME_RE.match(name):
        raise ValueError(
            "Invalid project_name. Use 1–64 chars: letters, digits, underscore, hyphen; "
            "must start with alphanumeric."
        )
    return name


def validate_run_label(label: str) -> str:
    if not label or not RUN_LABEL_RE.match(label):
        raise ValueError(
            "Invalid run_label. Use 1–49 chars: letters, digits, underscore, hyphen; "
            "must start with alphanumeric."
        )
    return label


def validate_run_date(value: str | None) -> str:
    if value is None or value == "":
        return date.today().isoformat()
    if not RUN_DATE_RE.match(value):
        raise ValueError("Invalid run_date. Use YYYY-MM-DD.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Invalid run_date. Use a real calendar date YYYY-MM-DD.") from exc
    return parsed.isoformat()


def infer_repo_root(projects_root: Path, cases_root: Path) -> Path:
    for start in (projects_root.resolve(), cases_root.resolve(), Path.cwd().resolve()):
        for candidate in (start, *start.parents):
            if (candidate / ".git").exists():
                return candidate
            if (candidate / ".gitignore").is_file() and (candidate / "cases").is_dir():
                return candidate
    projects = projects_root.resolve()
    if projects.name == "projects" and projects.parent.name == "cases":
        return projects.parent.parent
    return Path.cwd().resolve()


def _is_under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def resolve_archive_case_dir(
    case_dir: str,
    *,
    cases_root: Path,
    projects_root: Path,
    repo_root: Path,
    extra_roots: tuple[Path, ...] | list[Path] | None = None,
) -> Path:
    if not isinstance(case_dir, str) or not case_dir.strip():
        raise ValueError("case_dir is required.")
    raw = case_dir.strip()
    if "\x00" in raw:
        raise ValueError("case_dir contains an illegal character.")
    candidate = Path(raw)
    search: list[Path] = []
    if candidate.is_absolute():
        search.append(candidate)
    else:
        search.extend(
            [
                Path.cwd() / candidate,
                cases_root / candidate,
                repo_root / candidate,
            ]
        )
        if "/" not in raw and "\\" not in raw:
            search.append(cases_root / raw)
            for root in extra_roots or ():
                search.append(root / raw)
    allowed = [cases_root.resolve(), projects_root.resolve(), repo_root.resolve()]
    for root in extra_roots or ():
        try:
            allowed.append(root.resolve())
        except OSError:
            continue
    allowed_t = tuple(allowed)
    last_error = "case_dir is not inside the workspace or repository."
    for item in search:
        try:
            resolved = item.resolve()
        except OSError:
            continue
        if not any(_is_under(resolved, root) or resolved == root for root in allowed_t):
            last_error = "Path escapes the workspace/repo jail."
            continue
        if resolved.is_dir():
            return resolved
        last_error = f"Case directory '{raw}' was not found."
    raise ValueError(last_error)


def _blocked_dir(name: str) -> bool:
    lowered = name.lower()
    if lowered in BLOCKED_DIR_NAMES:
        return True
    if lowered.startswith("processor"):
        return True
    if TIME_DIR_RE.match(name) and name not in {"0", "0.orig"}:
        return True
    return False


def _blocked_file(path: Path) -> str | None:
    name = path.name.lower()
    suffixes = "".join(path.suffixes).lower()
    if name.endswith(".tar.gz") or name.endswith(".tar.bz2") or name.endswith(".tar.xz"):
        return "archive files are excluded"
    if path.suffix.lower() in BLOCKED_SUFFIXES or suffixes in {".tar.gz"}:
        return f"{path.suffix.lower() or 'blocked'} files are excluded"
    return None


def _is_log_name(name: str) -> bool:
    return name == "solver.log" or name.startswith("log.")


def _analysis_allowed(path: Path) -> bool:
    return path.suffix.lower() in ANALYSIS_SUFFIXES


def _safe_source(case_dir: Path, path: Path) -> bool:
    try:
        resolved = path.resolve()
    except OSError:
        return False
    return _is_under(resolved, case_dir) and resolved.is_file()


def collect_bundle_files(case_dir: Path) -> tuple[list[PlannedFile], list[SkippedFile]]:
    planned: list[PlannedFile] = []
    skipped: list[SkippedFile] = []
    seen: set[str] = set()

    def skip(path: Path, reason: str, size: int | None = None) -> None:
        rel = str(path.relative_to(case_dir)) if _is_under(path, case_dir) else str(path)
        skipped.append(SkippedFile(path=rel, reason=reason, size=size))

    def consider(path: Path, dest_relative: str, *, allow_log: bool) -> None:
        if dest_relative in seen:
            return
        if not _safe_source(case_dir, path):
            skip(path, "path is outside the case directory or is not a file")
            return
        blocked = _blocked_file(path)
        if blocked:
            skip(path, blocked, path.stat().st_size)
            return
        size = path.stat().st_size
        action = "copy"
        out_size = size
        if allow_log and size > MAX_FILE_BYTES:
            action = "tail"
            out_size = min(size, LOG_TAIL_BYTES)
        elif size > MAX_FILE_BYTES:
            reason = f"file exceeds the {MAX_FILE_BYTES} byte per-file cap"
            if path.name == "validation.json":
                summary = case_dir / "validation_summary.json"
                if summary.is_file() and summary.stat().st_size <= MAX_FILE_BYTES:
                    reason = f"{reason}; {VALIDATION_JSON_CAP_NOTE}"
            skip(path, reason, size)
            return
        seen.add(dest_relative)
        planned.append(
            PlannedFile(
                source=path,
                relative=str(path.relative_to(case_dir)),
                size=out_size,
                action=action,
                dest_relative=dest_relative,
            )
        )

    for child in sorted(case_dir.iterdir(), key=lambda p: p.name):
        if child.is_symlink() and not _is_under(child.resolve(), case_dir):
            skip(child, "symlink escapes the case directory")
            continue
        if child.is_dir():
            if _blocked_dir(child.name):
                skip(child, _dir_skip_reason(child.name))
            continue
        if not child.is_file():
            continue
        if child.name in ROOT_JSON_NAMES or _is_log_name(child.name):
            consider(child, child.name, allow_log=_is_log_name(child.name))
        elif _analysis_allowed(child):
            consider(child, child.name, allow_log=False)
        else:
            blocked = _blocked_file(child)
            if blocked:
                skip(child, blocked, child.stat().st_size)

    for dirname in ANALYSIS_DIRS:
        root = case_dir / dirname
        if not root.is_dir():
            continue
        if root.is_symlink() and not _is_under(root.resolve(), case_dir):
            skip(root, "symlink escapes the case directory")
            continue
        for path in sorted(root.rglob("*")):
            if path.is_dir():
                if _blocked_dir(path.name):
                    skip(path, _dir_skip_reason(path.name))
                continue
            if not path.is_file():
                continue
            rel = path.relative_to(case_dir)
            if any(_blocked_dir(part) for part in rel.parts[:-1]):
                skip(path, "inside an excluded directory")
                continue
            if _is_log_name(path.name):
                consider(path, str(rel), allow_log=True)
            elif (
                _analysis_allowed(path)
                or path.name in ROOT_JSON_NAMES
                or (dirname == "analysis" and path.name in BUILD_RUN_ARTIFACT_NAMES)
            ):
                consider(path, str(rel), allow_log=False)
            else:
                blocked = _blocked_file(path)
                skip(path, blocked or "not on the compact allow-list", path.stat().st_size)

    for child in sorted(case_dir.iterdir(), key=lambda p: p.name):
        if child.is_dir() and _blocked_dir(child.name):
            # Already recorded when walking root dirs; keep one skip entry.
            continue
        if child.is_dir() and child.name in {"constant", "system", "0", "0.orig", "cad"}:
            skip(child, "OpenFOAM case dictionaries and mesh data are not archived")

    # Nested heavy paths that the root walk skipped as directories.
    for heavy in (
        case_dir / "VTK",
        case_dir / "constant" / "polyMesh",
        case_dir / "postProcessing" / "VTK",
    ):
        if heavy.exists():
            rel = str(heavy.relative_to(case_dir))
            if not any(item.path == rel for item in skipped):
                skip(heavy, _dir_skip_reason(heavy.name))

    planned, skipped = _apply_bundle_cap(planned, skipped)
    return planned, skipped


def _dir_skip_reason(name: str) -> str:
    lowered = name.lower()
    if lowered == "vtk":
        return "VTK/ is excluded"
    if lowered.startswith("processor"):
        return "processor directories are excluded"
    if lowered == "polymesh":
        return "constant/polyMesh/ is excluded"
    if TIME_DIR_RE.match(name):
        return "solved time directories are excluded"
    return "directory is excluded"


def _apply_bundle_cap(
    planned: list[PlannedFile], skipped: list[SkippedFile]
) -> tuple[list[PlannedFile], list[SkippedFile]]:
    kept: list[PlannedFile] = []
    total = 0
    for item in planned:
        if total + item.size > MAX_BUNDLE_BYTES:
            skipped.append(
                SkippedFile(
                    path=item.relative,
                    reason=f"bundle would exceed the {MAX_BUNDLE_BYTES} byte total cap",
                    size=item.size,
                )
            )
            continue
        kept.append(item)
        total += item.size
    return kept, skipped


def gitignore_exception_lines(project_name: str, folder_name: str) -> tuple[list[str], list[str]]:
    root_lines = [
        f"!cases/projects/{project_name}/results/",
        f"cases/projects/{project_name}/results/*",
        f"!cases/projects/{project_name}/results/{folder_name}/",
        f"!cases/projects/{project_name}/results/{folder_name}/**",
    ]
    project_lines = [
        f"!{project_name}/results/{folder_name}/",
        f"!{project_name}/results/{folder_name}/**",
    ]
    return root_lines, project_lines


def _read_lines(path: Path) -> list[str]:
    if not path.is_file():
        return []
    return path.read_text(encoding="utf-8").splitlines()


def planned_gitignore_additions(
    repo_root: Path, project_name: str, folder_name: str
) -> tuple[list[str], list[str]]:
    root_needed, project_needed = gitignore_exception_lines(project_name, folder_name)
    root_existing = set(_read_lines(repo_root / ".gitignore"))
    project_existing = set(_read_lines(repo_root / "cases" / "projects" / ".gitignore"))
    # Never re-append the catch-all results/* ignore if it is already present:
    # a later copy would hide earlier named run folders.
    root_add = [line for line in root_needed if line not in root_existing]
    project_add = [line for line in project_needed if line not in project_existing]
    return root_add, project_add


def _append_unique_lines(path: Path, lines: list[str], header: str) -> list[str]:
    existing = _read_lines(path)
    existing_set = set(existing)
    to_add = [line for line in lines if line not in existing_set]
    if not to_add:
        return []
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if text and not text.endswith("\n"):
        text += "\n"
    if header and header not in existing:
        text += f"{header}\n"
    text += "\n".join(to_add) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return to_add


def _load_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _metric_lines(case_dir: Path) -> list[str]:
    lines: list[str] = []
    job = _load_json(case_dir / "job.json")
    if job:
        lines.append(
            f"- job.json: id `{job.get('job_id', 'unknown')}`, "
            f"state `{job.get('state', 'unknown')}`, "
            f"returncode `{job.get('returncode')}`"
        )
        meta = job.get("meta") if isinstance(job.get("meta"), dict) else {}
        if meta.get("solver"):
            lines.append(f"- solver: `{meta['solver']}`")
    vcfd = _load_json(case_dir / "vcfd.json")
    if vcfd:
        lines.append(
            f"- vcfd.json: case `{vcfd.get('name', case_dir.name)}`, "
            f"project `{vcfd.get('project', '')}`, solver `{vcfd.get('solver', '')}`"
        )
    compact = _load_json(case_dir / "validation_summary.json")
    if compact:
        lines.extend(_summary_metric_lines(compact))
    else:
        validation = _load_json(case_dir / "validation.json")
        if validation:
            data = (
                validation.get("data") if isinstance(validation.get("data"), dict) else validation
            )
            summary = validation.get("summary")
            if isinstance(summary, str) and summary.strip():
                lines.append(f"- validation summary: {summary.strip()}")
            for key in (
                "validating",
                "openfoam_mode",
                "u_max_rel_error",
                "delta_p_rel_error",
                "delta_p_sampled_pa",
                "delta_p_analytical_pa",
            ):
                if key in data:
                    lines.append(f"- {key}: `{data[key]}`")
    if not lines:
        lines.append(
            "- No job.json, vcfd.json, validation.json, or validation_summary.json "
            "metrics were present."
        )
    return lines


def _summary_metric_lines(compact: dict[str, Any]) -> list[str]:
    lines = ["- validation_summary.json: compact comparison record"]
    spoken = compact.get("summary")
    if isinstance(spoken, str) and spoken.strip():
        lines.append(f"- validation summary: {spoken.strip()}")
    for key in ("validating", "openfoam_mode", "reference", "geometry", "time", "n_points"):
        if compact.get(key) is not None:
            lines.append(f"- {key}: `{compact[key]}`")
    u_max = compact.get("u_max") if isinstance(compact.get("u_max"), dict) else {}
    if u_max.get("sampled") is not None:
        lines.append(
            f"- axis/window Umax: sampled `{u_max.get('sampled')}`, "
            f"analytical `{u_max.get('analytical')}`, "
            f"rel error `{u_max.get('rel_error')}`, "
            f"x window `{u_max.get('sample_x_min')}`–`{u_max.get('sample_x_max')}`"
        )
    dpdx = compact.get("dpdx") if isinstance(compact.get("dpdx"), dict) else {}
    if dpdx.get("sampled_pa_per_m") is not None:
        lines.append(
            f"- dp/dx: sampled `{dpdx.get('sampled_pa_per_m')}` Pa/m, "
            f"analytical `{dpdx.get('analytical_pa_per_m')}` Pa/m, "
            f"rel error `{dpdx.get('rel_error')}`, "
            f"planes `{dpdx.get('planes_m')}`"
        )
    drop = compact.get("pressure_drop") if isinstance(compact.get("pressure_drop"), dict) else {}
    if drop.get("sampled_pa") is not None:
        lines.append(
            f"- pressure drop: sampled `{drop.get('sampled_pa')}` Pa, "
            f"analytical `{drop.get('analytical_pa')}` Pa, "
            f"rel error `{drop.get('rel_error')}`"
        )
    mass = compact.get("mass_balance") if isinstance(compact.get("mass_balance"), dict) else {}
    if mass.get("inlet_phi") is not None or mass.get("outlet_phi") is not None:
        lines.append(
            f"- mass balance: inlet `{mass.get('inlet_phi')}`, "
            f"outlet `{mass.get('outlet_phi')}`, "
            f"rel error `{mass.get('rel_error')}`"
        )
    profile = (
        compact.get("profile_errors") if isinstance(compact.get("profile_errors"), dict) else {}
    )
    if profile.get("max_rel_error") is not None:
        lines.append(
            f"- profile errors: max abs `{profile.get('max_abs_error')}`, "
            f"mean abs `{profile.get('mean_abs_error')}`, "
            f"max rel `{profile.get('max_rel_error')}` "
            f"({profile.get('rel_error_normalization')})"
        )
    inputs = (
        compact.get("analytical_inputs")
        if isinstance(compact.get("analytical_inputs"), dict)
        else {}
    )
    if inputs:
        lines.append(
            f"- analytical inputs: D `{inputs.get('diameter_m')}` m, "
            f"R `{inputs.get('radius_m')}` m, L `{inputs.get('length_m')}` m, "
            f"nu `{inputs.get('nu')}`, rho `{inputs.get('rho')}`, "
            f"U_bulk `{inputs.get('u_bulk')}`, Re `{inputs.get('re')}`"
        )
    return lines


def render_results_md(plan: ArchivePlan) -> str:
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    included = [item.dest_relative for item in plan.files]
    included.append("RESULTS.md")
    if plan.deliverables:
        included.extend(["HANDOFF.md", "REPORT.pdf"])
    notes = plan.summary_notes.strip()
    body = [
        f"# {plan.project_name} — {plan.run_label} {plan.run_date}",
        "",
        f"Compact results archived from workspace case `{plan.case_name}`.",
        "",
        f"- Project: `{plan.project_name}`",
        f"- Run date: `{plan.run_date}`",
        f"- Run label: `{plan.run_label}`",
        f"- Source case: `{plan.case_name}`",
        f"- Archived at: `{stamp}`",
        "",
        "## Metrics",
        "",
        *_metric_lines(plan.case_dir),
        "",
    ]
    if notes:
        body.extend(["## Notes", "", notes, ""])
    body.extend(["## Included artifacts", ""])
    for name in included:
        body.append(f"- `{name}`")
    if plan.skipped:
        body.extend(["", "## Skipped", ""])
        for item in plan.skipped:
            size = f" ({item.size} bytes)" if item.size is not None else ""
            body.append(f"- `{item.path}`: {item.reason}{size}")
    body.append("")
    return "\n".join(body)


def _write_tailed_log(source: Path, dest: Path) -> int:
    data = source.read_bytes()
    tail = data[-LOG_TAIL_BYTES:]
    header = (
        f"# Truncated by archive_case_results. Original size {len(data)} bytes. "
        f"Showing the last {len(tail)} bytes.\n"
    ).encode()
    dest.write_bytes(header + tail)
    return dest.stat().st_size


def _ensure_public_project_meta(path: Path, project_name: str) -> None:
    existing = _load_json(path) or {}
    if existing.get("classification") == "private_client" or existing.get("client_id"):
        raise ValueError(
            "Refusing to archive into a project marked as private client work."
        )
    if (
        existing.get("classification") == "public_demo"
        and existing.get("approved_public") is True
        and path.is_file()
    ):
        return
    payload = dict(existing)
    payload["name"] = payload.get("name") or project_name
    payload["project"] = payload.get("project") or project_name
    payload["classification"] = "public_demo"
    payload["approved_public"] = True
    payload.pop("client_id", None)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _update_case_yaml(path: Path, project_name: str, dest_rel: str, run_date: str) -> None:
    latest = f"results/{dest_rel.split('/')[-1]}"
    status = f"results archived {run_date}"
    if not path.is_file():
        path.write_text(
            (f"name: {project_name}\nstatus: {status}\nlatest_results: {latest}\n"),
            encoding="utf-8",
        )
        return
    text = path.read_text(encoding="utf-8")
    if re.search(r"^status:", text, re.MULTILINE):
        text = re.sub(r"^status:.*$", f"status: {status}", text, count=1, flags=re.MULTILINE)
    else:
        text = text.rstrip() + f"\nstatus: {status}\n"
    if re.search(r"^latest_results:", text, re.MULTILINE):
        text = re.sub(
            r"^latest_results:.*$",
            f"latest_results: {latest}",
            text,
            count=1,
            flags=re.MULTILINE,
        )
    else:
        text = text.rstrip() + f"\nlatest_results: {latest}\n"
    path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")


def _update_readme(
    path: Path, project_name: str, folder_name: str, run_date: str, label: str
) -> None:
    marker = f"results/{folder_name}/"
    bullet = f"- `{run_date}` `{label}`: [`{marker}RESULTS.md`]({marker}RESULTS.md)"
    if not path.is_file():
        path.write_text(
            f"# {project_name}\n\n## Results\n\n{bullet}\n",
            encoding="utf-8",
        )
        return
    text = path.read_text(encoding="utf-8")
    if marker in text:
        return
    if re.search(r"^## Results\s*$", text, re.MULTILINE):
        text = text.rstrip() + f"\n\n{bullet}\n"
    else:
        text = text.rstrip() + f"\n\n## Results\n\n{bullet}\n"
    path.write_text(text, encoding="utf-8")


def build_plan(
    settings: Settings,
    *,
    case_dir: str,
    project_name: str,
    run_label: str = "voice_run",
    run_date: str | None = None,
    summary_notes: str = "",
    open_pr: bool = True,
    auto_merge: bool = False,
    deliverables: bool = False,
) -> ArchivePlan:
    project = validate_project_name(project_name)
    label = validate_run_label(run_label)
    day = validate_run_date(run_date)
    notes = summary_notes or ""
    if len(notes) > MAX_NOTES_CHARS:
        raise ValueError(f"summary_notes must be at most {MAX_NOTES_CHARS} characters.")
    repo_root = infer_repo_root(settings.projects_root, settings.cases_root)
    extra_roots: list[Path] = []
    try:
        from vcfd.case_access import client_roots_for

        extra_roots = client_roots_for(settings)
    except Exception:
        extra_roots = [settings.client_cases_root]
    resolved = resolve_archive_case_dir(
        case_dir,
        cases_root=settings.cases_root,
        projects_root=settings.projects_root,
        repo_root=repo_root,
        extra_roots=extra_roots,
    )
    folder = f"{day}_{label}"
    dest_rel = f"cases/projects/{project}/results/{folder}"
    dest_dir = (settings.projects_root / project / "results" / folder).resolve()
    projects_root = settings.projects_root.resolve()
    if not _is_under(dest_dir, projects_root):
        raise ValueError("Destination escapes cases/projects.")
    files, skipped = collect_bundle_files(resolved)
    root_add, project_add = planned_gitignore_additions(repo_root, project, folder)
    total = sum(item.size for item in files)
    return ArchivePlan(
        case_dir=resolved,
        case_name=resolved.name,
        project_name=project,
        run_label=label,
        run_date=day,
        folder_name=folder,
        dest_dir=dest_dir,
        dest_rel=dest_rel,
        repo_root=repo_root,
        files=files,
        skipped=skipped,
        gitignore_lines=root_add,
        projects_gitignore_lines=project_add,
        branch=f"results/{project}/{folder}",
        summary_notes=notes,
        open_pr=open_pr,
        auto_merge=auto_merge,
        deliverables=deliverables,
        total_bytes=total,
    )


def _deliverable_paths(plan: ArchivePlan) -> dict[str, Any]:
    if not plan.deliverables:
        return {"deliverables": False}
    return {
        "deliverables": True,
        "report_pdf": f"{plan.dest_rel}/REPORT.pdf",
        "handoff_md": f"{plan.dest_rel}/HANDOFF.md",
    }


def preview_payload(
    plan: ArchivePlan, branch_status: dict[str, Any] | None = None
) -> dict[str, Any]:
    status = branch_status or {}
    return {
        "dry_run": True,
        "destination": plan.dest_rel,
        "files_to_copy": [
            {
                "path": item.dest_relative,
                "source": item.relative,
                "bytes": item.size,
                "action": item.action,
            }
            for item in plan.files
        ],
        "skipped": [
            {"path": item.path, "reason": item.reason, "bytes": item.size} for item in plan.skipped
        ],
        "gitignore_exceptions": plan.gitignore_lines,
        "projects_gitignore_exceptions": plan.projects_gitignore_lines,
        "branch": plan.branch,
        "branch_exists_local": bool(status.get("local")),
        "branch_exists_origin": bool(status.get("origin")),
        "existing_pr_url": status.get("pr_url"),
        "existing_pr_state": status.get("pr_state"),
        "pr_plan": {
            "open_pr": plan.open_pr,
            "auto_merge": plan.auto_merge,
            "base": "master",
            "head": plan.branch,
            "title": f"Archive {plan.project_name} results {plan.folder_name}",
        },
        "total_bytes": plan.total_bytes,
        "max_file_bytes": MAX_FILE_BYTES,
        "max_bundle_bytes": MAX_BUNDLE_BYTES,
        "deliverables": plan.deliverables,
        "generated_files": ["HANDOFF.md", "REPORT.pdf"] if plan.deliverables else [],
    }


def _validation_skip_note(plan: ArchivePlan) -> str | None:
    skipped_full = any(
        item.path == "validation.json" and VALIDATION_JSON_CAP_NOTE in item.reason
        for item in plan.skipped
    )
    has_summary = any(item.dest_relative == "validation_summary.json" for item in plan.files)
    if skipped_full and has_summary:
        return (
            "validation.json exceeds the per-file cap and was skipped; "
            "the compact validation_summary.json was archived instead."
        )
    return None


def preview_summary(plan: ArchivePlan) -> str:
    n_files = len(plan.files)
    n_skip = len(plan.skipped)
    action = "open a pull request" if plan.open_pr else "write the local bundle only"
    note = _validation_skip_note(plan)
    return (
        f"Preview for archiving '{plan.case_name}' into {plan.dest_rel}. "
        f"{n_files} file(s) would be copied ({plan.total_bytes} bytes), "
        f"{n_skip} skipped. Call again with confirm=true to write the bundle"
        + (f" and {action}." if plan.open_pr else ".")
        + (
            " deliverables=true will also write HANDOFF.md and REPORT.pdf."
            if plan.deliverables
            else ""
        )
        + (f" {note}" if note else "")
        + " Dry-run writes nothing."
    )


def write_bundle(plan: ArchivePlan) -> list[str]:
    dest = plan.dest_dir
    dest.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for item in plan.files:
        target = dest / item.dest_relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if item.action == "tail":
            _write_tailed_log(item.source, target)
        else:
            shutil.copy2(item.source, target)
        written.append(item.dest_relative)
    results_md = dest / "RESULTS.md"
    results_md.write_text(render_results_md(plan), encoding="utf-8")
    written.append("RESULTS.md")
    if plan.deliverables:
        write_client_deliverables(
            dest,
            case_dir=plan.case_dir,
            project_name=plan.project_name,
            case_name=plan.case_name,
            run_label=plan.run_label,
            run_date=plan.run_date,
            summary_notes=plan.summary_notes,
            included_files=written,
        )
        written.extend(["HANDOFF.md", "REPORT.pdf"])

    project_dir = plan.dest_dir.parent.parent
    project_dir.mkdir(parents=True, exist_ok=True)
    _update_case_yaml(
        project_dir / "case.yaml",
        plan.project_name,
        plan.dest_rel,
        plan.run_date,
    )
    _update_readme(
        project_dir / "README.md",
        plan.project_name,
        plan.folder_name,
        plan.run_date,
        plan.run_label,
    )
    _ensure_public_project_meta(project_dir / "vcfd.json", plan.project_name)
    root_needed, project_needed = gitignore_exception_lines(plan.project_name, plan.folder_name)
    _append_unique_lines(
        plan.repo_root / ".gitignore",
        root_needed,
        f"# Compact results for {plan.project_name} {plan.folder_name}.",
    )
    _append_unique_lines(
        plan.repo_root / "cases" / "projects" / ".gitignore",
        project_needed,
        f"# Compact results for {plan.project_name} {plan.folder_name}.",
    )
    return written


def _staged_archive_paths(plan: ArchivePlan) -> list[str]:
    return [
        plan.dest_rel,
        ".gitignore",
        "cases/projects/.gitignore",
        f"cases/projects/{plan.project_name}/case.yaml",
        f"cases/projects/{plan.project_name}/README.md",
        f"cases/projects/{plan.project_name}/vcfd.json",
    ]


def git_pr_commands(
    plan: ArchivePlan, commit_message: str, pr_title: str, pr_body: str
) -> list[list[str]]:
    stage = _staged_archive_paths(plan)
    commands = [
        ["git", "worktree", "add", "--no-track", "-b", plan.branch, "<worktree>", "origin/master"],
        ["git", "add", "--", *stage],
        ["git", "commit", "-m", commit_message],
        ["git", "rev-parse", "HEAD"],
        ["git", "push", "-u", "origin", plan.branch],
        [
            "gh",
            "pr",
            "create",
            "--base",
            "master",
            "--head",
            plan.branch,
            "--title",
            pr_title,
            "--body",
            pr_body,
        ],
    ]
    if plan.auto_merge:
        commands.append(["gh", "pr", "merge", "<pr_url>", "--squash", "--auto"])
    return commands


def _gh_ready(run: CommandRunner, repo_root: Path) -> str | None:
    which = shutil.which("gh")
    if not which:
        probe = run(["gh", "--version"], repo_root)
        if probe.returncode != 0:
            return (
                "GitHub CLI `gh` is not available. Install gh and run `gh auth login` "
                "before archive_case_results can open a pull request."
            )
    auth = run(["gh", "auth", "status"], repo_root)
    if auth.returncode != 0:
        return (
            "GitHub CLI `gh` is not authenticated. Run `gh auth login` and retry. "
            + auth.output.strip()
        )
    return None


def _parse_pr_url(output: str) -> str | None:
    match = PR_URL_RE.search(output)
    return match.group(0) if match else None


def _parse_pr_number(url: str | None) -> int | None:
    if not url:
        return None
    match = PR_NUMBER_RE.search(url)
    if not match:
        return None
    return int(match.group(1))


def _git_ref_exists(run: CommandRunner, repo_root: Path, ref: str) -> bool:
    result = run(["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], repo_root)
    return result.returncode == 0


def _repo_has_git(repo_root: Path) -> bool:
    return (repo_root / ".git").exists()


def _local_branch_exists(run: CommandRunner, repo_root: Path, branch: str) -> bool:
    result = run(
        ["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"],
        repo_root,
    )
    return result.returncode == 0


def _origin_tracking_branch_exists(run: CommandRunner, repo_root: Path, branch: str) -> bool:
    result = run(
        ["git", "show-ref", "--verify", "--quiet", f"refs/remotes/origin/{branch}"],
        repo_root,
    )
    return result.returncode == 0


def _origin_branch_exists(run: CommandRunner, repo_root: Path, branch: str) -> bool:
    """Read-only origin check. ls-remote does not update local refs."""
    listed = run(["git", "ls-remote", "--heads", "origin", f"refs/heads/{branch}"], repo_root)
    if listed.returncode == 0:
        return bool(listed.output.strip())
    return _origin_tracking_branch_exists(run, repo_root, branch)


def _lookup_branch_pr(
    run: CommandRunner, repo_root: Path, branch: str
) -> tuple[str | None, str | None, int | None]:
    listed = run(
        [
            "gh",
            "pr",
            "list",
            "--head",
            branch,
            "--state",
            "all",
            "--limit",
            "5",
            "--json",
            "url,state,number",
        ],
        repo_root,
    )
    if listed.returncode != 0 or not listed.output.strip():
        return None, None, None
    try:
        rows = json.loads(listed.output)
    except json.JSONDecodeError:
        url = _parse_pr_url(listed.output)
        return url, None, _parse_pr_number(url)
    if not isinstance(rows, list):
        return None, None, None
    open_row = None
    first_row = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        if first_row is None:
            first_row = row
        if str(row.get("state", "")).upper() == "OPEN":
            open_row = row
            break
    chosen = open_row or first_row
    if not chosen:
        return None, None, None
    url = chosen.get("url")
    state = chosen.get("state")
    number = chosen.get("number")
    url_text = str(url) if url else None
    try:
        number_int = int(number) if number is not None else _parse_pr_number(url_text)
    except (TypeError, ValueError):
        number_int = _parse_pr_number(url_text)
    return (url_text, str(state) if state else None, number_int)


def inspect_archive_branch(
    run: CommandRunner,
    repo_root: Path,
    branch: str,
    *,
    lookup_pr: bool = True,
) -> dict[str, Any]:
    """Read-only branch and pull-request status for an archive destination."""
    status: dict[str, Any] = {
        "local": False,
        "origin": False,
        "pr_url": None,
        "pr_state": None,
        "pr_number": None,
    }
    if not _repo_has_git(repo_root):
        return status
    status["local"] = _local_branch_exists(run, repo_root, branch)
    status["origin"] = _origin_branch_exists(run, repo_root, branch)
    if lookup_pr and (status["local"] or status["origin"]):
        url, state, number = _lookup_branch_pr(run, repo_root, branch)
        status["pr_url"] = url
        status["pr_state"] = state
        status["pr_number"] = number
    return status


def _branch_location_phrase(status: dict[str, Any]) -> str:
    local = bool(status.get("local"))
    origin = bool(status.get("origin"))
    if local and origin:
        return "locally and on origin"
    if local:
        return "locally"
    if origin:
        return "on origin"
    return ""


def existing_branch_preview_warning(plan: ArchivePlan, status: dict[str, Any]) -> str | None:
    if not status.get("local") and not status.get("origin"):
        return None
    where = _branch_location_phrase(status)
    location = f" {where}" if where else ""
    message = (
        f"The git branch {plan.branch} already exists{location}. "
        "Confirm will reuse that branch for this project and run_label."
    )
    pr_url = status.get("pr_url")
    pr_state = str(status.get("pr_state") or "").upper()
    if pr_url and pr_state == "OPEN":
        message += f" Pull request {pr_url} is already open for that branch."
    elif pr_url:
        message += f" Pull request {pr_url} already exists for that branch."
    return message


def existing_branch_confirm_error(plan: ArchivePlan, status: dict[str, Any]) -> str:
    where = _branch_location_phrase(status)
    location = f" {where}" if where else ""
    message = (
        f"The git branch {plan.branch} already exists{location}, "
        f"but it does not contain an archive commit for {plan.dest_rel}."
    )
    pr_url = status.get("pr_url")
    pr_state = str(status.get("pr_state") or "").upper()
    if pr_url and pr_state == "OPEN":
        message += f" Pull request {pr_url} is already open for that branch."
    elif pr_url:
        message += f" Pull request {pr_url} already exists for that branch."
    message += " The existing branch was left unchanged."
    return message


def confirm_failure_payload(
    plan: ArchivePlan, branch_status: dict[str, Any] | None = None
) -> dict[str, Any]:
    payload = preview_payload(plan, branch_status)
    payload["dry_run"] = False
    return payload


def _local_branch_sha(run: CommandRunner, repo_root: Path, branch: str) -> str:
    if not _local_branch_exists(run, repo_root, branch):
        return ""
    return _rev_parse(run, repo_root, branch)


def _confirm_failure_data(
    plan: ArchivePlan, run: CommandRunner, exc: BaseException
) -> dict[str, Any]:
    branch_status = inspect_archive_branch(run, plan.repo_root, plan.branch)
    payload = confirm_failure_payload(plan, branch_status)
    sha = ""
    pushed = False
    committed = False
    if isinstance(exc, ArchiveGitError):
        sha = exc.commit_sha
        pushed = exc.pushed
        committed = exc.committed
    if not sha:
        sha = _local_branch_sha(run, plan.repo_root, plan.branch)
        if sha and _commit_has_archive_dest(run, plan.repo_root, plan.branch, plan.dest_rel):
            committed = True
    remote_sha = _remote_branch_sha(run, plan.repo_root, plan.branch)
    if sha and remote_sha == sha:
        pushed = True
    payload.update(
        {
            "commit_sha": sha,
            "committed": committed,
            "pushed": pushed,
            "branch": plan.branch,
            "branch_kept": bool(branch_status.get("local")),
            "pr_url": branch_status.get("pr_url"),
            "pr_number": branch_status.get("pr_number"),
            "error": str(exc),
        }
    )
    return payload


def _confirm_failure_summary(plan: ArchivePlan, run: CommandRunner, exc: BaseException) -> str:
    data = _confirm_failure_data(plan, run, exc)
    parts: list[str] = []
    if data.get("committed") and data.get("commit_sha"):
        parts.append(f"Committed {data['commit_sha']}.")
    else:
        parts.append("No archive commit was created.")
    parts.append("Pushed: yes." if data.get("pushed") else "Pushed: no.")
    if data.get("pr_url"):
        number = data.get("pr_number")
        label = (
            f"Pull request {number}: {data['pr_url']}."
            if number
            else f"Pull request {data['pr_url']}."
        )
        parts.append(label)
    else:
        parts.append("No pull request URL was returned.")
    parts.append(str(exc).rstrip(".") + ".")
    if data.get("branch_kept") and data.get("committed") and not data.get("pushed"):
        parts.append(f"The local branch {plan.branch} was kept.")
    parts.append("The temporary worktree was removed.")
    return " ".join(parts)


def _confirm_success_summary(plan: ArchivePlan, git_data: dict[str, Any]) -> str:
    sha = git_data.get("commit_sha") or ""
    pushed = bool(git_data.get("pushed"))
    pr_url = git_data.get("pr_url") or ""
    pr_number = git_data.get("pr_number") or _parse_pr_number(pr_url)
    reused = bool(git_data.get("reused_pr"))
    summary = (
        f"Archived compact results for '{plan.case_name}' into {plan.dest_rel}. "
        f"Committed {sha}. "
        + ("Pushed: yes. " if pushed else "Pushed: no. ")
    )
    if pr_url and reused:
        if pr_number:
            summary += f"Pull request {pr_number} already exists: {pr_url}."
        else:
            summary += f"Pull request already exists: {pr_url}."
    elif pr_url:
        if pr_number:
            summary += f"Pull request {pr_number}: {pr_url}."
        else:
            summary += f"Pull request {pr_url}."
    else:
        summary += "No pull request URL was returned."
    return summary


def resolve_archive_base_ref(run: CommandRunner, repo_root: Path) -> str:
    """Pick a clean worktree start: origin/master, else master, else HEAD."""
    run(["git", "fetch", "origin", "master"], repo_root)
    if _git_ref_exists(run, repo_root, "origin/master"):
        return "origin/master"
    if _git_ref_exists(run, repo_root, "master"):
        return "master"
    return "HEAD"


def worktree_archive_plan(plan: ArchivePlan, worktree_root: Path) -> ArchivePlan:
    """Copy plan paths into an isolated worktree; keep case_dir on the source case."""
    root = worktree_root.resolve()
    return replace(
        plan,
        repo_root=root,
        dest_dir=(root / plan.dest_rel).resolve(),
    )


def _worktree_is_registered(run: CommandRunner, repo_root: Path, worktree_dir: Path) -> bool:
    listed = run(["git", "worktree", "list", "--porcelain"], repo_root)
    if listed.returncode != 0:
        return False
    try:
        target = worktree_dir.resolve()
    except OSError:
        target = worktree_dir
    for line in listed.output.splitlines():
        if not line.startswith("worktree "):
            continue
        registered = Path(line[len("worktree ") :])
        try:
            if registered.resolve() == target:
                return True
        except OSError:
            if registered == worktree_dir:
                return True
    return False


def _cleanup_archive_worktree(run: CommandRunner, repo_root: Path, worktree_dir: Path) -> None:
    # A stale hook may have created a worktree .venv. Drop it before git removes
    # the checkout so a large leftover environment cannot linger in /tmp.
    venv_dir = worktree_dir / ".venv"
    if venv_dir.exists():
        shutil.rmtree(venv_dir, ignore_errors=True)
    if worktree_dir.exists() or _worktree_is_registered(run, repo_root, worktree_dir):
        run(["git", "worktree", "remove", "--force", str(worktree_dir)], repo_root)
    run(["git", "worktree", "prune"], repo_root)
    if worktree_dir.exists():
        shutil.rmtree(worktree_dir, ignore_errors=True)


def _delete_created_archive_branch(run: CommandRunner, repo_root: Path, branch: str) -> None:
    run(["git", "branch", "-D", branch], repo_root)


def _rev_parse(run: CommandRunner, repo_root: Path, ref: str) -> str:
    result = run(["git", "rev-parse", "--verify", ref], repo_root)
    if result.returncode != 0 or not result.output.strip():
        return ""
    return result.output.strip().splitlines()[-1]


def _commit_has_archive_dest(run: CommandRunner, repo_root: Path, ref: str, dest_rel: str) -> bool:
    result = run(["git", "cat-file", "-e", f"{ref}:{dest_rel}/RESULTS.md"], repo_root)
    return result.returncode == 0


def _branch_unique_commit_count(
    run: CommandRunner, repo_root: Path, branch: str, base_ref: str
) -> int:
    result = run(["git", "rev-list", "--count", f"{base_ref}..{branch}"], repo_root)
    if result.returncode != 0:
        return 0
    try:
        return int(result.output.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return 0


def _remote_branch_sha(run: CommandRunner, repo_root: Path, branch: str) -> str:
    listed = run(["git", "ls-remote", "--heads", "origin", f"refs/heads/{branch}"], repo_root)
    if listed.returncode != 0 or not listed.output.strip():
        return ""
    return listed.output.strip().split()[0]


def _iter_worktrees(run: CommandRunner, repo_root: Path) -> list[dict[str, str]]:
    listed = run(["git", "worktree", "list", "--porcelain"], repo_root)
    if listed.returncode != 0:
        return []
    items: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for line in listed.output.splitlines():
        if line.startswith("worktree "):
            if current:
                items.append(current)
            current = {"path": line[len("worktree ") :], "branch": ""}
        elif line.startswith("branch "):
            current["branch"] = line[len("branch ") :]
    if current:
        items.append(current)
    return items


def _release_leftover_archive_worktrees(
    run: CommandRunner, repo_root: Path, branch: str
) -> None:
    wanted = f"refs/heads/{branch}"
    for item in _iter_worktrees(run, repo_root):
        path = Path(item.get("path") or "")
        item_branch = item.get("branch") or ""
        if ARCHIVE_WORKTREE_MARK not in str(path):
            continue
        if item_branch and item_branch != wanted:
            continue
        _cleanup_archive_worktree(run, repo_root, path)
        parent = path.parent
        if parent.name.startswith(ARCHIVE_WORKTREE_MARK) and parent.exists():
            shutil.rmtree(parent, ignore_errors=True)
    run(["git", "worktree", "prune"], repo_root)


def _detach_master_upstream(run: CommandRunner, repo_root: Path, branch: str) -> None:
    upstream = run(
        ["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", f"{branch}@{{upstream}}"],
        repo_root,
    )
    name = upstream.output.strip()
    if name in {"origin/master", "master", "origin/main", "main"}:
        run(["git", "branch", "--unset-upstream", branch], repo_root)


def _ensure_based_on_master(run: CommandRunner, worktree_dir: Path, base_ref: str) -> None:
    ancestor = run(["git", "merge-base", "--is-ancestor", base_ref, "HEAD"], worktree_dir)
    if ancestor.returncode == 0:
        return
    rebased = run(["git", "rebase", base_ref], worktree_dir)
    if rebased.returncode != 0:
        run(["git", "rebase", "--abort"], worktree_dir)
        raise ArchiveGitError(
            f"Could not rebase the existing archive branch onto {base_ref}. "
            f"{rebased.output.strip()}".strip()
        )


def _branch_is_reusable(
    run: CommandRunner,
    repo_root: Path,
    ref: str,
    dest_rel: str,
    base_ref: str,
) -> bool:
    sha = _rev_parse(run, repo_root, ref)
    if not sha:
        return False
    if _commit_has_archive_dest(run, repo_root, ref, dest_rel):
        return True
    return _branch_unique_commit_count(run, repo_root, ref, base_ref) == 0


def _planned_written(plan: ArchivePlan) -> list[str]:
    written = [item.dest_relative for item in plan.files]
    written.append("RESULTS.md")
    if plan.deliverables:
        written.extend(["HANDOFF.md", "REPORT.pdf"])
    return written


def _keep_or_delete_archive_branch(
    run: CommandRunner,
    repo_root: Path,
    branch: str,
    base_ref: str,
    *,
    created_branch: bool,
) -> bool:
    """Keep a branch that holds an unpushed commit. Return True if the branch remains."""
    if not _local_branch_exists(run, repo_root, branch):
        return False
    unique = _branch_unique_commit_count(run, repo_root, branch, base_ref)
    if unique > 0:
        return True
    if created_branch:
        _delete_created_archive_branch(run, repo_root, branch)
        return _local_branch_exists(run, repo_root, branch)
    return True


def _push_archive_branch(
    plan: ArchivePlan, run: CommandRunner, repo_root: Path, sha: str
) -> None:
    remote_sha = _remote_branch_sha(run, plan.repo_root, plan.branch)
    if sha and remote_sha == sha:
        return
    pushed = run(["git", "push", "-u", "origin", plan.branch], repo_root)
    if pushed.returncode == 0:
        return
    remote_after = _remote_branch_sha(run, plan.repo_root, plan.branch)
    if sha and remote_after == sha:
        return
    raise ArchiveGitError(
        _command_error("git push", pushed),
        pushed=False,
        commit_sha=sha,
        committed=bool(sha),
    )


def _open_or_reuse_pr(
    plan: ArchivePlan,
    run: CommandRunner,
    repo_root: Path,
    *,
    title: str,
    body: str,
    sha: str,
) -> tuple[str, int | None, bool]:
    url, _state, number = _lookup_branch_pr(run, plan.repo_root, plan.branch)
    if url:
        return url, number or _parse_pr_number(url), True
    created = run(
        [
            "gh",
            "pr",
            "create",
            "--base",
            "master",
            "--head",
            plan.branch,
            "--title",
            title,
            "--body",
            body,
        ],
        repo_root,
    )
    pr_url = _parse_pr_url(created.output)
    if created.returncode != 0 or not pr_url:
        reused_url, _reused_state, reused_number = _lookup_branch_pr(
            run, plan.repo_root, plan.branch
        )
        if reused_url:
            return reused_url, reused_number or _parse_pr_number(reused_url), True
        if created.returncode != 0:
            raise ArchiveGitError(
                _command_error("gh pr create", created),
                pushed=True,
                commit_sha=sha,
                committed=True,
            )
        raise ArchiveGitError(
            f"gh pr create did not return a pull request URL. {created.output.strip()}",
            pushed=True,
            commit_sha=sha,
            committed=True,
        )
    return pr_url, _parse_pr_number(pr_url), False


def _maybe_auto_merge(
    plan: ArchivePlan, run: CommandRunner, repo_root: Path, pr_url: str, sha: str
) -> str:
    if not plan.auto_merge:
        return ""
    merged = run(["gh", "pr", "merge", pr_url, "--squash", "--auto"], repo_root)
    if merged.returncode != 0:
        raise ArchiveGitError(
            _command_error("gh pr merge --auto", merged),
            pushed=True,
            commit_sha=sha,
            committed=True,
        )
    return merged.output


def _git_result_payload(
    plan: ArchivePlan,
    *,
    commands: list[list[str]],
    pr_url: str,
    pr_number: int | None,
    sha: str,
    pushed: bool,
    reused_pr: bool,
    merge_output: str = "",
) -> dict[str, Any]:
    return {
        "mock": False,
        "commands": commands,
        "branch": plan.branch,
        "pr_url": pr_url,
        "pr_number": pr_number,
        "commit_sha": sha,
        "committed": bool(sha),
        "pushed": pushed,
        "reused_pr": reused_pr,
        "auto_merge": plan.auto_merge,
        "merge_output": merge_output,
    }


def _pr_messages(plan: ArchivePlan) -> tuple[str, str, str]:
    title = f"Archive {plan.project_name} results {plan.folder_name}"
    body = (
        f"Compact results for `{plan.project_name}` from case `{plan.case_name}`.\n\n"
        f"Bundle: `{plan.dest_rel}/`\n"
    )
    commit_message = f"Archive compact results for {plan.project_name} {plan.folder_name}."
    return title, body, commit_message


def execute_git_pr(
    plan: ArchivePlan,
    *,
    run: CommandRunner,
    mock: bool,
) -> dict[str, Any]:
    title, body, commit_message = _pr_messages(plan)
    commands = git_pr_commands(plan, commit_message, title, body)
    recorded = [list(cmd) for cmd in commands]
    if mock:
        mock_url = "https://github.com/gpu7/vCFD/pull/0"
        if plan.auto_merge:
            recorded[-1] = ["gh", "pr", "merge", mock_url, "--squash", "--auto"]
        return {
            "mock": True,
            "commands": recorded,
            "branch": plan.branch,
            "pr_url": mock_url,
            "pr_number": 0,
            "commit_sha": "0" * 40,
            "committed": True,
            "pushed": False,
            "auto_merge": plan.auto_merge,
        }

    gh_error = _gh_ready(run, plan.repo_root)
    if gh_error:
        raise ArchiveGitError(gh_error)

    stage = ["git", "add", "--", *_staged_archive_paths(plan)]
    added = run(stage, plan.repo_root)
    if added.returncode != 0:
        raise ArchiveGitError(_command_error("git add", added))

    from vcfd.repo_guard import guard_archive_repo

    guard_archive_repo(plan.repo_root, stage="staged")

    committed = run(["git", "commit", "-m", commit_message], plan.repo_root)
    if committed.returncode != 0:
        raise ArchiveGitError(_command_error("git commit", committed))

    sha = _rev_parse(run, plan.repo_root, "HEAD")

    try:
        guard_archive_repo(plan.repo_root, stage="push", base_ref="origin/master")
    except RuntimeError as exc:
        raise ArchiveGitError(str(exc), commit_sha=sha, committed=True) from exc

    _detach_master_upstream(run, plan.repo_root, plan.branch)
    _push_archive_branch(plan, run, plan.repo_root, sha)
    pr_url, pr_number, reused_pr = _open_or_reuse_pr(
        plan, run, plan.repo_root, title=title, body=body, sha=sha
    )
    merge_output = _maybe_auto_merge(plan, run, plan.repo_root, pr_url, sha)
    if plan.auto_merge:
        recorded = git_pr_commands(plan, commit_message, title, body)
        recorded[-1] = ["gh", "pr", "merge", pr_url, "--squash", "--auto"]

    return _git_result_payload(
        plan,
        commands=recorded if plan.auto_merge else [list(cmd) for cmd in commands],
        pr_url=pr_url,
        pr_number=pr_number,
        sha=sha,
        pushed=True,
        reused_pr=reused_pr,
        merge_output=merge_output,
    )


def _prepare_archive_worktree(
    plan: ArchivePlan,
    run: CommandRunner,
    worktree_dir: Path,
    base_ref: str,
    branch_status: dict[str, Any],
    *,
    retried: bool = False,
) -> tuple[bool, list[str]]:
    """Create or reuse a worktree for this archive branch. Return (created_branch, add argv)."""
    _release_leftover_archive_worktrees(run, plan.repo_root, plan.branch)
    if worktree_dir.exists():
        _cleanup_archive_worktree(run, plan.repo_root, worktree_dir)
    if branch_status.get("local"):
        if not _branch_is_reusable(
            run, plan.repo_root, plan.branch, plan.dest_rel, base_ref
        ):
            raise ArchiveGitError(existing_branch_confirm_error(plan, branch_status))
        argv = ["git", "worktree", "add", str(worktree_dir), plan.branch]
        added = run(argv, plan.repo_root)
        if added.returncode != 0:
            raise ArchiveGitError(
                f"Could not reuse archive worktree for {plan.branch}. {added.output.strip()}"
            )
        return False, argv
    if branch_status.get("origin"):
        fetched = run(["git", "fetch", "origin", plan.branch], plan.repo_root)
        if fetched.returncode != 0:
            raise ArchiveGitError(_command_error("git fetch", fetched))
        origin_ref = f"origin/{plan.branch}"
        if not _branch_is_reusable(run, plan.repo_root, origin_ref, plan.dest_rel, base_ref):
            raise ArchiveGitError(existing_branch_confirm_error(plan, branch_status))
        argv = [
            "git",
            "worktree",
            "add",
            "--no-track",
            "-b",
            plan.branch,
            str(worktree_dir),
            origin_ref,
        ]
        added = run(argv, plan.repo_root)
        if added.returncode != 0:
            raise ArchiveGitError(
                f"Could not create archive worktree for {plan.branch}. {added.output.strip()}"
            )
        return True, argv
    argv = [
        "git",
        "worktree",
        "add",
        "--no-track",
        "-b",
        plan.branch,
        str(worktree_dir),
        base_ref,
    ]
    added = run(argv, plan.repo_root)
    if added.returncode != 0:
        raced = inspect_archive_branch(run, plan.repo_root, plan.branch)
        if not retried and (raced["local"] or raced["origin"]):
            return _prepare_archive_worktree(
                plan, run, worktree_dir, base_ref, raced, retried=True
            )
        raise ArchiveGitError(
            f"Could not create archive worktree for {plan.branch}. {added.output.strip()}"
        )
    return True, argv


def _push_existing_archive_pr(
    plan: ArchivePlan,
    run: CommandRunner,
    branch_status: dict[str, Any],
    base_ref: str,
) -> dict[str, Any]:
    """Return an existing PR for this head, pushing a local archive commit if needed."""
    title, body, _commit_message = _pr_messages(plan)
    sha = ""
    pushed = bool(branch_status.get("origin"))
    if branch_status.get("local"):
        if not _branch_is_reusable(
            run, plan.repo_root, plan.branch, plan.dest_rel, base_ref
        ) and not branch_status.get("origin"):
            raise ArchiveGitError(existing_branch_confirm_error(plan, branch_status))
        sha = _rev_parse(run, plan.repo_root, plan.branch)
        _detach_master_upstream(run, plan.repo_root, plan.branch)
        remote_sha = _remote_branch_sha(run, plan.repo_root, plan.branch)
        if sha and remote_sha != sha:
            _push_archive_branch(plan, run, plan.repo_root, sha)
        pushed = True
    elif branch_status.get("origin"):
        run(["git", "fetch", "origin", plan.branch], plan.repo_root)
        sha = _rev_parse(run, plan.repo_root, f"origin/{plan.branch}") or _remote_branch_sha(
            run, plan.repo_root, plan.branch
        )
        pushed = True
    pr_url = str(branch_status.get("pr_url") or "")
    pr_number = branch_status.get("pr_number")
    if not pr_url:
        pr_url, pr_number, _reused = _open_or_reuse_pr(
            plan, run, plan.repo_root, title=title, body=body, sha=sha
        )
    merge_output = _maybe_auto_merge(plan, run, plan.repo_root, pr_url, sha)
    recorded = [
        ["git", "push", "-u", "origin", plan.branch],
        [
            "gh",
            "pr",
            "list",
            "--head",
            plan.branch,
            "--state",
            "all",
            "--limit",
            "5",
            "--json",
            "url,state,number",
        ],
    ]
    if plan.auto_merge:
        recorded.append(["gh", "pr", "merge", pr_url, "--squash", "--auto"])
    return _git_result_payload(
        plan,
        commands=recorded,
        pr_url=pr_url,
        pr_number=int(pr_number) if pr_number is not None else _parse_pr_number(pr_url),
        sha=sha,
        pushed=pushed,
        reused_pr=True,
        merge_output=merge_output,
    )


def archive_open_pr_in_worktree(
    plan: ArchivePlan,
    *,
    run: CommandRunner,
) -> tuple[list[str], dict[str, Any]]:
    """Write the bundle in a temporary worktree, push a PR branch, then clean up."""
    gh_error = _gh_ready(run, plan.repo_root)
    if gh_error:
        raise RuntimeError(gh_error)

    title, body, commit_message = _pr_messages(plan)
    created_branch = False
    pushed = False
    base_ref = "origin/master"
    with tempfile.TemporaryDirectory(prefix=ARCHIVE_WORKTREE_MARK) as tmp_name:
        worktree_dir = Path(tmp_name) / "checkout"
        try:
            _release_leftover_archive_worktrees(run, plan.repo_root, plan.branch)
            base_ref = resolve_archive_base_ref(run, plan.repo_root)
            branch_status = inspect_archive_branch(run, plan.repo_root, plan.branch)
            if branch_status.get("pr_url"):
                git_data = _push_existing_archive_pr(plan, run, branch_status, base_ref)
                pushed = bool(git_data.get("pushed"))
                return _planned_written(plan), git_data
            created_branch, add_argv = _prepare_archive_worktree(
                plan, run, worktree_dir, base_ref, branch_status
            )
            _detach_master_upstream(run, plan.repo_root, plan.branch)
            wt_plan = worktree_archive_plan(plan, worktree_dir)
            dest_committed = _commit_has_archive_dest(
                run, worktree_dir, "HEAD", plan.dest_rel
            )
            if dest_committed:
                _ensure_based_on_master(run, worktree_dir, base_ref)
                written = _planned_written(plan)
                sha = _rev_parse(run, worktree_dir, "HEAD")
                from vcfd.repo_guard import guard_archive_repo

                try:
                    guard_archive_repo(worktree_dir, stage="push", base_ref="origin/master")
                except RuntimeError as exc:
                    raise ArchiveGitError(str(exc), commit_sha=sha, committed=True) from exc
                _push_archive_branch(plan, run, worktree_dir, sha)
                pushed = True
                pr_url, pr_number, reused_pr = _open_or_reuse_pr(
                    plan, run, worktree_dir, title=title, body=body, sha=sha
                )
                merge_output = _maybe_auto_merge(plan, run, worktree_dir, pr_url, sha)
                recorded = [
                    add_argv,
                    ["git", "rev-parse", "HEAD"],
                    ["git", "push", "-u", "origin", plan.branch],
                    [
                        "gh",
                        "pr",
                        "create",
                        "--base",
                        "master",
                        "--head",
                        plan.branch,
                        "--title",
                        title,
                        "--body",
                        body,
                    ],
                ]
                if reused_pr:
                    recorded[-1] = [
                        "gh",
                        "pr",
                        "list",
                        "--head",
                        plan.branch,
                        "--state",
                        "all",
                        "--limit",
                        "5",
                        "--json",
                        "url,state,number",
                    ]
                if plan.auto_merge:
                    recorded.append(["gh", "pr", "merge", pr_url, "--squash", "--auto"])
                git_data = _git_result_payload(
                    plan,
                    commands=recorded,
                    pr_url=pr_url,
                    pr_number=pr_number,
                    sha=sha,
                    pushed=True,
                    reused_pr=reused_pr,
                    merge_output=merge_output,
                )
                return written, git_data
            written = write_bundle(wt_plan)
            try:
                git_data = execute_git_pr(wt_plan, run=run, mock=False)
            except ArchiveGitError as exc:
                pushed = exc.pushed
                raise
            pushed = True
            recorded = [
                add_argv,
                ["git", "add", "--", *_staged_archive_paths(plan)],
                ["git", "commit", "-m", commit_message],
                ["git", "rev-parse", "HEAD"],
                ["git", "push", "-u", "origin", plan.branch],
                [
                    "gh",
                    "pr",
                    "create",
                    "--base",
                    "master",
                    "--head",
                    plan.branch,
                    "--title",
                    title,
                    "--body",
                    body,
                ],
            ]
            if plan.auto_merge:
                recorded.append(["gh", "pr", "merge", git_data["pr_url"], "--squash", "--auto"])
            git_data["commands"] = recorded
            return written, git_data
        finally:
            _cleanup_archive_worktree(run, plan.repo_root, worktree_dir)
            _release_leftover_archive_worktrees(run, plan.repo_root, plan.branch)
            if not pushed:
                _keep_or_delete_archive_branch(
                    run,
                    plan.repo_root,
                    plan.branch,
                    base_ref,
                    created_branch=created_branch,
                )


def archive_case_results(
    settings: Settings,
    *,
    case_dir: str,
    project_name: str,
    run_label: str = "voice_run",
    run_date: str | None = None,
    summary_notes: str = "",
    open_pr: bool = True,
    auto_merge: bool = False,
    confirm: bool = False,
    deliverables: bool = False,
    run: CommandRunner | None = None,
    progress: ProgressFn | None = None,
) -> dict[str, Any]:
    def note(step: str) -> None:
        if progress is not None:
            progress(step)

    base_runner = run or default_run

    def runner(argv: Sequence[str], cwd: Path) -> CommandResult:
        step = archive_step_for_argv(argv)
        if step:
            note(step)
        return base_runner(argv, cwd)
    if not isinstance(confirm, bool):
        return fail("confirm must be true or false.")
    if not isinstance(open_pr, bool):
        return fail("open_pr must be true or false.")
    if not isinstance(auto_merge, bool):
        return fail("auto_merge must be true or false.")
    if not isinstance(deliverables, bool):
        return fail("deliverables must be true or false.")
    try:
        plan = build_plan(
            settings,
            case_dir=case_dir,
            project_name=project_name,
            run_label=run_label,
            run_date=run_date,
            summary_notes=summary_notes,
            open_pr=open_pr,
            auto_merge=auto_merge,
            deliverables=deliverables,
        )
        from vcfd.publication import guard_archive_publication

        guard_archive_publication(
            settings,
            case_dir=plan.case_dir,
            project_name=plan.project_name,
        )
    except (FileNotFoundError, ValueError) as exc:
        return fail(str(exc))

    if not confirm:
        branch_status = inspect_archive_branch(runner, plan.repo_root, plan.branch)
        warning = existing_branch_preview_warning(plan, branch_status) if plan.open_pr else None
        summary = preview_summary(plan)
        warnings: list[str] = []
        if warning:
            summary = f"{summary} {warning}"
            warnings.append(warning)
        return ok(summary, data=preview_payload(plan, branch_status), warnings=warnings)

    mock = settings.openfoam_mode == OpenFOAMMode.MOCK
    if open_pr and not mock:
        gh_error = _gh_ready(runner, plan.repo_root)
        if gh_error:
            return fail(gh_error, data=confirm_failure_payload(plan))
        try:
            note("writing bundle")
            written, git_data = archive_open_pr_in_worktree(plan, run=runner)
        except (RuntimeError, ValueError) as exc:
            return fail(
                _confirm_failure_summary(plan, runner, exc),
                data=_confirm_failure_data(plan, runner, exc),
            )
        archived = [f"{plan.dest_rel}/{name}" for name in written]
        data = {
            "dry_run": False,
            "destination": plan.dest_rel,
            "archived_files": archived,
            "skipped": preview_payload(plan)["skipped"],
            "open_pr": open_pr,
            "auto_merge": auto_merge,
            "branch": plan.branch,
            "mock": mock,
        }
        data.update(_deliverable_paths(plan))
        data.update(git_data)
        summary = _confirm_success_summary(plan, git_data)
        if plan.deliverables:
            summary += " Wrote HANDOFF.md and REPORT.pdf."
        note = _validation_skip_note(plan)
        if note:
            summary += f" {note}"
        if auto_merge:
            summary += " Auto-merge was requested."
        return ok(summary, data=data)

    try:
        note("writing bundle")
        written = write_bundle(plan)
    except ValueError as exc:
        return fail(str(exc), data=preview_payload(plan))
    archived = [f"{plan.dest_rel}/{name}" for name in written]
    data = {
        "dry_run": False,
        "destination": plan.dest_rel,
        "archived_files": archived,
        "skipped": preview_payload(plan)["skipped"],
        "open_pr": open_pr,
        "auto_merge": auto_merge,
        "branch": plan.branch if open_pr else None,
        "mock": mock,
    }
    data.update(_deliverable_paths(plan))
    if not open_pr:
        summary = (
            f"Archived compact results for '{plan.case_name}' into {plan.dest_rel}. "
            "No git branch or pull request was created."
        )
        if plan.deliverables:
            summary += " Wrote HANDOFF.md and REPORT.pdf."
        note = _validation_skip_note(plan)
        if note:
            summary += f" {note}"
        return ok(summary, data=data)

    try:
        git_data = execute_git_pr(plan, run=runner, mock=mock)
    except RuntimeError as exc:
        return fail(str(exc), data={**data, "bundle_written": True})
    data.update(git_data)
    summary = (
        f"Archived compact results for '{plan.case_name}' into {plan.dest_rel}. "
        f"Pull request {git_data['pr_url']} on branch {git_data['branch']}."
    )
    if plan.deliverables:
        summary += " Wrote HANDOFF.md and REPORT.pdf."
    note = _validation_skip_note(plan)
    if note:
        summary += f" {note}"
    if mock:
        summary += " Mock mode recorded the git and gh commands and did not push."
    if auto_merge:
        summary += " Auto-merge was requested."
    return ok(summary, data=data)
