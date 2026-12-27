"""Publication guards for archive_case_results and static case-study pages.

Pages under web/cases/ are written by hand. This module is the reusable
check that later git hooks and CI can call. It refuses anything that is
not an approved public demo.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from vcfd.case_access import client_roots_for, public_demos_for, repo_root_for
from vcfd.classification import (
    PUBLIC_DEMO,
    ClassificationError,
    PublicDemos,
    approved_public_source,
    classification_fields,
    read_raw_meta,
    require_approved_public_project,
    require_publishable_case,
    stamp_meta,
)
from vcfd.config import Settings, get_settings
from vcfd.mcp_server.cases import write_meta

WEB_SKIP = frozenset({"_template"})


def json_dumps(payload: dict[str, object]) -> str:
    return json.dumps(payload, indent=2)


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


def public_project_names(settings: Settings) -> list[str]:
    demos = public_demos_for(settings)
    if not demos.projects:
        raise ClassificationError(
            "Public demo allow-list is missing or empty. Shared S3 sync fails closed."
        )
    names: list[str] = []
    for name in sorted(demos.projects):
        project_dir = settings.projects_root / name
        if not project_dir.is_dir():
            continue
        require_publishable_case(
            project_dir,
            demos=demos,
            projects_root=settings.projects_root,
            client_roots=_safe_client_roots(settings),
        )
        names.append(name)
    if not names:
        raise ClassificationError(
            "No approved public projects are publishable. Shared S3 sync fails closed."
        )
    return names


def _has_client_indicator(meta: dict) -> bool:
    client_id = meta.get("client_id")
    if isinstance(client_id, str) and client_id.strip():
        return True
    if meta.get("classification") == "private_client":
        return True
    if meta.get("approved_public") is False and client_id:
        return True
    return False


def migrate_public_workspace(settings: Settings, *, confirm: bool = False) -> dict[str, object]:
    """Stamp unmarked public workspace runs that came from an approved source."""
    demos = public_demos_for(settings)
    candidates: list[str] = []
    stamped: list[str] = []
    root = settings.cases_root
    if root.is_dir():
        for path in sorted(root.iterdir()):
            if not path.is_dir() or path.name.startswith("."):
                continue
            meta = read_raw_meta(path)
            if meta.get("classification"):
                continue
            if _has_client_indicator(meta):
                continue
            if not approved_public_source(meta, demos):
                continue
            candidates.append(path.name)
            if confirm:
                write_meta(
                    path,
                    stamp_meta(
                        meta,
                        classification_fields(
                            classification=PUBLIC_DEMO,
                            approved_public=True,
                        ),
                    ),
                )
                stamped.append(path.name)
    return {
        "dry_run": not confirm,
        "candidates": candidates,
        "stamped": stamped,
    }


def filter_downloaded_workspace(source: Path, dest: Path, settings: Settings) -> list[str]:
    kept: list[str] = []
    if not source.is_dir():
        return kept
    dest.mkdir(parents=True, exist_ok=True)
    demos = public_demos_for(settings)
    client_roots = _safe_client_roots(settings)
    for path in sorted(source.iterdir()):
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
        target = dest / path.name
        if target.exists():
            continue
        shutil.copytree(path, target)
        kept.append(path.name)
    return kept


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
    sub.add_parser(
        "public-projects",
        help="Print approved public project names that are publishable",
    )
    migrate = sub.add_parser(
        "migrate-public-workspace",
        help="Stamp unmarked workspace runs copied from an approved public source",
    )
    migrate.add_argument(
        "--confirm",
        action="store_true",
        help="Write public_demo stamps. Default is a preview.",
    )
    filt = sub.add_parser(
        "filter-downloaded-workspace",
        help="Copy only approved public demos from a download directory",
    )
    filt.add_argument("--source", type=Path, required=True)
    filt.add_argument("--dest", type=Path, required=True)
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
    try:
        if args.command == "public-projects":
            for name in public_project_names(settings):
                print(name)
            return 0
        if args.command == "migrate-public-workspace":
            result = migrate_public_workspace(settings, confirm=bool(args.confirm))
            print(json_dumps(result))
            return 0
        if args.command == "filter-downloaded-workspace":
            kept = filter_downloaded_workspace(args.source, args.dest, settings)
            for name in kept:
                print(name)
            return 0
        for name in public_workspace_case_names(settings):
            print(name)
        return 0
    except ClassificationError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
