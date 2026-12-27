"""Publication guards for archive_case_results and static case-study pages.

Pages under web/cases/ are written by hand. This module is the reusable
check that later git hooks and CI can call. It refuses anything that is
not an approved public demo.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from vcfd.case_access import client_roots_for, public_demos_for, repo_root_for
from vcfd.classification import (
    ClassificationError,
    PublicDemos,
    require_approved_public_project,
    require_publishable_case,
)
from vcfd.config import Settings, get_settings

WEB_SKIP = frozenset({"_template"})


def guard_archive_publication(
    settings: Settings,
    *,
    case_dir: Path,
    project_name: str,
) -> None:
    demos = public_demos_for(settings)
    require_approved_public_project(project_name, demos)
    require_publishable_case(
        case_dir,
        demos=demos,
        projects_root=settings.projects_root,
        client_roots=_safe_client_roots(settings),
    )


def validate_web_case_pages(
    web_root: Path,
    *,
    demos: PublicDemos,
    projects_root: Path,
) -> list[str]:
    """Return human-readable errors for unpublished or unapproved case pages."""
    errors: list[str] = []
    cases_dir = web_root / "cases"
    if not cases_dir.is_dir():
        return [f"Missing web cases directory: {cases_dir}"]
    for path in sorted(cases_dir.iterdir()):
        if not path.is_dir() or path.name.startswith(".") or path.name in WEB_SKIP:
            continue
        if path.is_symlink():
            errors.append(f"web/cases/{path.name} is a symlink.")
            continue
        try:
            require_approved_public_project(path.name, demos)
        except ClassificationError as exc:
            errors.append(str(exc))
            continue
        project_dir = projects_root / path.name
        if not project_dir.is_dir():
            errors.append(
                f"web/cases/{path.name} has no matching approved project under cases/projects/."
            )
            continue
        try:
            require_publishable_case(
                project_dir,
                demos=demos,
                projects_root=projects_root,
            )
        except ClassificationError as exc:
            errors.append(f"{path.name}: {exc}")
    return errors


def validate_repo_publication(settings: Settings | None = None) -> list[str]:
    cfg = settings or get_settings()
    repo = repo_root_for(cfg)
    return validate_web_case_pages(
        repo / "web",
        demos=public_demos_for(cfg),
        projects_root=cfg.projects_root,
    )


def public_workspace_case_names(settings: Settings) -> list[str]:
    names: list[str] = []
    root = settings.cases_root
    if not root.is_dir():
        return names
    demos = public_demos_for(settings)
    client_roots = _safe_client_roots(settings)
    for path in sorted(root.iterdir()):
        if not path.is_dir() or path.name.startswith("."):
            continue
        try:
            require_publishable_case(
                path,
                demos=demos,
                projects_root=settings.projects_root,
                client_roots=client_roots,
            )
        except ClassificationError:
            continue
        names.append(path.name)
    return names


def _safe_client_roots(settings: Settings) -> list[Path]:
    try:
        return client_roots_for(settings)
    except Exception:
        return [settings.client_cases_root]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="vcfd-publication",
        description="Refuse publication of anything that is not an approved public demo.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check-web", help="Validate web/cases pages against the public allow-list")
    sub.add_parser(
        "public-workspace-cases",
        help="Print workspace case names that are approved public demos",
    )
    args = parser.parse_args(argv)
    settings = get_settings()
    if args.command == "check-web":
        errors = validate_repo_publication(settings)
        if errors:
            for item in errors:
                print(item, file=sys.stderr)
            return 1
        print("All web case pages map to approved public demos.")
        return 0
    for name in public_workspace_case_names(settings):
        print(name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
