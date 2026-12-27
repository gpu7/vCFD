"""Case classification: public demo versus private client work.

Every case is classified at creation. Unmarked cases are private unless they
are an approved public project, or a legacy workspace run copied from an
approved public template or project. Client cases cannot be promoted to
public through a normal workflow.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PUBLIC_DEMO = "public_demo"
PRIVATE_CLIENT = "private_client"
CLASSIFICATIONS = frozenset({PUBLIC_DEMO, PRIVATE_CLIENT})
CLIENT_ID_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
CLASSIFICATION_KEYS = ("classification", "approved_public", "client_id")
META_NAME = "vcfd.json"


class ClassificationError(ValueError):
    """Raised when a case cannot be classified or published safely."""


@dataclass(frozen=True)
class PublicDemos:
    templates: frozenset[str]
    projects: frozenset[str]


@dataclass(frozen=True)
class CaseClass:
    classification: str
    approved_public: bool
    client_id: str | None
    source: str

    @property
    def is_public_demo(self) -> bool:
        return self.classification == PUBLIC_DEMO

    @property
    def is_private_client(self) -> bool:
        return self.classification == PRIVATE_CLIENT

    @property
    def publishable(self) -> bool:
        return self.is_public_demo and self.approved_public


def validate_classification(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ClassificationError(
            "classification must be 'public_demo' or 'private_client'."
        )
    name = value.strip()
    if name not in CLASSIFICATIONS:
        raise ClassificationError(
            "classification must be 'public_demo' or 'private_client'."
        )
    return name


def validate_client_id(client_id: str | None) -> str:
    if not isinstance(client_id, str) or not client_id.strip():
        raise ClassificationError(
            "Private client cases require client_id. Use the dummy id from "
            "the local clients config, not a real client name in the repo."
        )
    name = client_id.strip()
    if not CLIENT_ID_RE.match(name):
        raise ClassificationError(
            "Invalid client_id. Use 1–63 chars: lowercase letters, digits, hyphen; "
            "must start with a letter."
        )
    return name


def load_public_demos(path: Path) -> PublicDemos:
    if not path.is_file():
        return PublicDemos(templates=frozenset(), projects=frozenset())
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ClassificationError(f"Could not read public demo allow-list {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ClassificationError("Public demo allow-list must be a JSON object.")
    templates = _name_set(data.get("templates"), "templates")
    projects = _name_set(data.get("projects"), "projects")
    return PublicDemos(templates=templates, projects=projects)


def _name_set(value: object, field: str) -> frozenset[str]:
    if value is None:
        return frozenset()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ClassificationError(f"Public demo allow-list '{field}' must be a list of names.")
    names = []
    for item in value:
        name = item.strip()
        if not name:
            raise ClassificationError(f"Public demo allow-list '{field}' contains an empty name.")
        names.append(name)
    return frozenset(names)


def resolve_public_demos_file(
    *,
    public_demos_file: Path,
    projects_root: Path,
    cases_root: Path,
) -> Path:
    sibling = projects_root.resolve().parent / "public_demos.json"
    if sibling.is_file():
        return sibling
    repo = _infer_repo_root(projects_root, cases_root)
    repo_file = repo / "cases" / "public_demos.json"
    if repo_file.is_file():
        return repo_file
    configured = public_demos_file.expanduser()
    if not configured.is_absolute():
        configured = (Path.cwd() / configured).resolve()
    return configured


def is_approved_public_template(name: str | None, demos: PublicDemos) -> bool:
    return bool(name) and name in demos.templates


def is_approved_public_project(name: str | None, demos: PublicDemos) -> bool:
    return bool(name) and name in demos.projects


def classification_fields(
    *,
    classification: str,
    approved_public: bool,
    client_id: str | None = None,
) -> dict[str, Any]:
    if classification not in CLASSIFICATIONS:
        raise ClassificationError(
            "classification must be 'public_demo' or 'private_client'."
        )
    payload: dict[str, Any] = {
        "classification": classification,
        "approved_public": bool(approved_public) if classification == PUBLIC_DEMO else False,
    }
    if classification == PRIVATE_CLIENT:
        payload["client_id"] = validate_client_id(client_id)
        payload["approved_public"] = False
    elif client_id:
        raise ClassificationError("Public demo cases cannot carry a client_id.")
    return payload


def stamp_meta(meta: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    stamped = dict(meta)
    for key in CLASSIFICATION_KEYS:
        stamped.pop(key, None)
    stamped.update(fields)
    return stamped


def preserve_classification(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    """Keep classification across metadata rewrites. Refuse private → public."""
    merged = dict(incoming)
    existing_class = existing.get("classification")
    incoming_class = incoming.get("classification")
    if existing_class == PRIVATE_CLIENT and incoming_class == PUBLIC_DEMO:
        raise ClassificationError(
            "Client cases cannot be converted into public demos through a normal workflow."
        )
    if existing_class in CLASSIFICATIONS:
        if incoming_class not in CLASSIFICATIONS:
            for key in CLASSIFICATION_KEYS:
                if key in existing:
                    merged[key] = existing[key]
        elif incoming_class != existing_class:
            if existing_class == PUBLIC_DEMO and incoming_class == PRIVATE_CLIENT:
                merged["classification"] = PRIVATE_CLIENT
                merged["approved_public"] = False
            else:
                raise ClassificationError(
                    "Case classification cannot be changed through a normal workflow."
                )
        elif existing_class == PRIVATE_CLIENT:
            existing_client = existing.get("client_id")
            incoming_client = incoming.get("client_id", existing_client)
            if incoming_client != existing_client:
                raise ClassificationError("client_id cannot be changed after case creation.")
            merged["client_id"] = existing_client
            merged["approved_public"] = False
        elif existing_class == PUBLIC_DEMO:
            merged["approved_public"] = bool(existing.get("approved_public"))
            merged.pop("client_id", None)
    return merged


def classify_case(
    case_dir: Path,
    *,
    demos: PublicDemos,
    projects_root: Path | None = None,
    client_roots: list[Path] | None = None,
) -> CaseClass:
    """Return the effective classification. Unmarked cases are private."""
    resolved = case_dir.resolve()
    meta = read_raw_meta(resolved)
    marked = meta.get("classification")
    client_id = meta.get("client_id") if isinstance(meta.get("client_id"), str) else None

    if _under_any(resolved, client_roots or []):
        if marked == PUBLIC_DEMO:
            raise ClassificationError(
                "A case stored in client working files cannot be classified as a public demo."
            )
        if marked == PRIVATE_CLIENT:
            return CaseClass(PRIVATE_CLIENT, False, client_id, "marked")
        return CaseClass(PRIVATE_CLIENT, False, client_id, "client_root")

    if projects_root is not None and _is_project_dir(resolved, projects_root):
        project_name = resolved.name
        if is_approved_public_project(project_name, demos):
            return CaseClass(PUBLIC_DEMO, True, None, "approved_project")
        if marked == PUBLIC_DEMO:
            return CaseClass(PUBLIC_DEMO, False, None, "unapproved_project")
        return CaseClass(PRIVATE_CLIENT, False, client_id, "unmarked_project")

    if marked == PRIVATE_CLIENT:
        return CaseClass(PRIVATE_CLIENT, False, client_id, "marked")
    if marked == PUBLIC_DEMO:
        approved = bool(meta.get("approved_public")) and _legacy_public_source(meta, demos)
        if meta.get("project") and not is_approved_public_project(str(meta.get("project")), demos):
            approved = False
        if meta.get("template") and not meta.get("project"):
            approved = approved and is_approved_public_template(str(meta.get("template")), demos)
        if not meta.get("project") and not meta.get("template"):
            approved = bool(meta.get("approved_public")) and resolved.name in demos.projects
        return CaseClass(PUBLIC_DEMO, approved, None, "marked")
    if marked not in (None, ""):
        return CaseClass(PRIVATE_CLIENT, False, client_id, "invalid_mark")

    if _legacy_public_source(meta, demos):
        return CaseClass(PUBLIC_DEMO, True, None, "legacy_public_source")
    return CaseClass(PRIVATE_CLIENT, False, client_id, "unmarked")


def require_publishable_case(
    case_dir: Path,
    *,
    demos: PublicDemos,
    projects_root: Path | None = None,
    client_roots: list[Path] | None = None,
) -> CaseClass:
    classified = classify_case(
        case_dir,
        demos=demos,
        projects_root=projects_root,
        client_roots=client_roots,
    )
    if not classified.publishable:
        raise ClassificationError(
            "Refusing to publish a case that is not an approved public demo. "
            "Unmarked cases are private. Client data stays out of the public repository."
        )
    return classified


def require_approved_public_project(project_name: str, demos: PublicDemos) -> str:
    if not is_approved_public_project(project_name, demos):
        raise ClassificationError(
            f"Project '{project_name}' is not an approved public demo. "
            "archive_case_results and webpage publication require an approved public project."
        )
    return project_name


def choose_creation_classification(
    *,
    requested: str | None,
    client_id: str | None,
    template: str | None,
    project: str | None,
    demos: PublicDemos,
) -> dict[str, Any]:
    """Decide classification at case creation. Fail closed."""
    requested = validate_classification(requested)
    source_public = False
    if project:
        source_public = is_approved_public_project(project, demos)
    elif template:
        source_public = is_approved_public_template(template, demos)

    if requested == PRIVATE_CLIENT or (requested is None and client_id):
        return classification_fields(
            classification=PRIVATE_CLIENT,
            approved_public=False,
            client_id=client_id,
        )
    if requested == PUBLIC_DEMO:
        if client_id:
            raise ClassificationError("Public demo cases cannot carry a client_id.")
        if not source_public:
            raise ClassificationError(
                "New public cases need an explicit approved public template or project. "
                "Client work cannot be designated public."
            )
        return classification_fields(classification=PUBLIC_DEMO, approved_public=True)
    if source_public and not client_id:
        return classification_fields(classification=PUBLIC_DEMO, approved_public=True)
    raise ClassificationError(
        "Classify the case at creation. Pass classification='public_demo' for an "
        "approved public template or project, or classification='private_client' "
        "with client_id for client work. Unmarked cases are private."
    )


def _legacy_public_source(meta: dict[str, Any], demos: PublicDemos) -> bool:
    project = meta.get("project")
    template = meta.get("template")
    if isinstance(project, str) and project.strip():
        return is_approved_public_project(project.strip(), demos)
    if isinstance(template, str) and template.strip():
        return is_approved_public_template(template.strip(), demos)
    return False


def _is_project_dir(case_dir: Path, projects_root: Path) -> bool:
    try:
        relative = case_dir.resolve().relative_to(projects_root.resolve())
    except ValueError:
        return False
    return len(relative.parts) == 1


def _under_any(path: Path, roots: list[Path]) -> bool:
    resolved = path.resolve()
    for root in roots:
        try:
            resolved.relative_to(root.resolve())
            return True
        except (OSError, ValueError):
            continue
    return False


def _infer_repo_root(projects_root: Path, cases_root: Path) -> Path:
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


def read_raw_meta(case_dir: Path) -> dict[str, Any]:
    path = case_dir / META_NAME
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}
