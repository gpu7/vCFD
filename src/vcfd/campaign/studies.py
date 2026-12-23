"""Case-study registry. Studies 2 and 3 reuse the harness once they exist."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from vcfd.campaign.airway_mesh import (
    AIRWAY_LEVELS,
    AirwayMeshLevel,
)
from vcfd.campaign.airway_mesh import (
    apply_level as apply_airway_level,
)
from vcfd.campaign.airway_mesh import (
    level_for as airway_level_for,
)
from vcfd.campaign.inhaler_mesh import (
    INHALER_LEVELS,
    InhalerMeshLevel,
)
from vcfd.campaign.inhaler_mesh import (
    apply_level as apply_inhaler_level,
)
from vcfd.campaign.inhaler_mesh import (
    level_for as inhaler_level_for,
)
from vcfd.campaign.pipe_mesh import PIPE_LEVELS, PipeMeshLevel, apply_level, level_for


def find_repo_root() -> Path:
    """Locate the checkout. Installed wheels still run from the repo cwd."""
    here = Path(__file__).resolve()
    for parent in (here, *here.parents):
        if (parent / "pyproject.toml").is_file() and (parent / "cases" / "projects").is_dir():
            return parent
    cwd = Path.cwd()
    if (cwd / "pyproject.toml").is_file() and (cwd / "cases" / "projects").is_dir():
        return cwd
    raise FileNotFoundError("Could not find the vCFD repository root.")


REPO_ROOT = find_repo_root()


@dataclass(frozen=True)
class MeshLevel:
    name: str
    target_cells: int
    cells: int


@dataclass(frozen=True)
class Study:
    study_id: str
    title: str
    project: str
    built: bool
    mesh_levels: tuple[MeshLevel, ...]
    compare: str


def _pipe_levels() -> tuple[MeshLevel, ...]:
    return tuple(
        MeshLevel(level.name, level.target_cells, level.cells) for level in PIPE_LEVELS
    )


def _airway_levels() -> tuple[MeshLevel, ...]:
    return tuple(
        MeshLevel(level.name, level.target_cells, level.cells) for level in AIRWAY_LEVELS
    )


def _inhaler_levels() -> tuple[MeshLevel, ...]:
    return tuple(
        MeshLevel(level.name, level.target_cells, level.cells) for level in INHALER_LEVELS
    )


STUDIES: dict[str, Study] = {
    "1": Study(
        study_id="1",
        title="Validated 3-D laminar pipe",
        project="laminar-pipe-flow-case2-3d",
        built=True,
        mesh_levels=_pipe_levels(),
        compare="hagen_poiseuille",
    ),
    "2": Study(
        study_id="2",
        title="3-D branching airway",
        project="branching-airway-3d",
        built=True,
        mesh_levels=_airway_levels(),
        compare="flow_split",
    ),
    "3": Study(
        study_id="3",
        title="3-D inhaler swirl passage",
        project="inhaler-passage-3d",
        built=True,
        mesh_levels=_inhaler_levels(),
        compare="swirl",
    ),
}


def get_study(study_id: str) -> Study:
    try:
        study = STUDIES[str(study_id)]
    except KeyError as exc:
        raise ValueError("Case study must be 1, 2, or 3.") from exc
    if not study.built:
        raise ValueError(
            f"Case Study #{study.study_id} ({study.title}) is not built yet. "
            "The harness is ready for it; this study is not built yet."
        )
    return study


def project_dir(study: Study, repo_root: Path | None = None) -> Path:
    root = repo_root or REPO_ROOT
    return root / "cases" / "projects" / study.project


def apply_study_mesh(study: Study, case_dir: Path, mesh_level: str) -> MeshLevel:
    if study.study_id == "1":
        level: PipeMeshLevel = level_for(mesh_level)
        apply_level(case_dir, level)
        return MeshLevel(level.name, level.target_cells, level.cells)
    if study.study_id == "2":
        airway: AirwayMeshLevel = airway_level_for(mesh_level)
        apply_airway_level(case_dir, airway)
        return MeshLevel(airway.name, airway.target_cells, airway.cells)
    if study.study_id == "3":
        inhaler: InhalerMeshLevel = inhaler_level_for(mesh_level)
        apply_inhaler_level(case_dir, inhaler)
        return MeshLevel(inhaler.name, inhaler.target_cells, inhaler.cells)
    raise ValueError(f"Mesh generation for Case Study #{study.study_id} is not built yet.")
