"""Scale the Case Study #1 five-block O-grid without changing the topology."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_HEX = re.compile(
    r"(hex\s+\([^)]+\)\s+)\(\s*\d+\s+\d+\s+\d+\s*\)(\s+simpleGrading)",
)


@dataclass(frozen=True)
class PipeMeshLevel:
    """One rung of the pipe mesh ladder."""

    name: str
    n_side: int
    n_radial: int
    n_axial: int
    target_cells: int

    @property
    def cells(self) -> int:
        core = self.n_side * self.n_side * self.n_axial
        outer = 4 * self.n_side * self.n_radial * self.n_axial
        return core + outer


# Existing 50k mesh, then about 100k, 300k, and 1M from the same O-grid.
PIPE_LEVELS: tuple[PipeMeshLevel, ...] = (
    PipeMeshLevel("50k", 10, 10, 100, 50_000),
    PipeMeshLevel("100k", 13, 13, 118, 100_000),
    PipeMeshLevel("300k", 18, 18, 185, 300_000),
    PipeMeshLevel("1M", 27, 27, 274, 1_000_000),
)

PIPE_LEVEL_BY_NAME = {level.name: level for level in PIPE_LEVELS}


def level_for(name: str) -> PipeMeshLevel:
    try:
        return PIPE_LEVEL_BY_NAME[name]
    except KeyError as exc:
        allowed = ", ".join(PIPE_LEVEL_BY_NAME)
        raise ValueError(f"Unknown pipe mesh level {name!r}. Use one of: {allowed}.") from exc


def render_block_mesh(source: str, level: PipeMeshLevel) -> str:
    """Rewrite the five hex cell counts. Topology, arcs, and patches stay."""
    matches = list(_HEX.finditer(source))
    if len(matches) != 5:
        raise ValueError(f"Expected 5 hex blocks in the O-grid, found {len(matches)}.")
    counts = [
        (level.n_side, level.n_side, level.n_axial),
        (level.n_side, level.n_radial, level.n_axial),
        (level.n_side, level.n_radial, level.n_axial),
        (level.n_side, level.n_radial, level.n_axial),
        (level.n_side, level.n_radial, level.n_axial),
    ]
    pieces: list[str] = []
    cursor = 0
    for match, (nx, ny, nz) in zip(matches, counts, strict=True):
        pieces.append(source[cursor : match.start()])
        pieces.append(f"{match.group(1)}({nx} {ny} {nz}){match.group(2)}")
        cursor = match.end()
    pieces.append(source[cursor:])
    text = "".join(pieces)
    note = (
        f"// Campaign mesh level {level.name}: {level.cells} cells "
        f"(core {level.n_side}x{level.n_side}, radial {level.n_radial}, "
        f"axial {level.n_axial}).\n"
    )
    if "Campaign mesh level" not in text:
        text = text.replace("scale 1;", note + "scale 1;", 1)
    return text


def apply_level(case_dir: Path, level: PipeMeshLevel) -> Path:
    """Write the scaled blockMeshDict into a workspace copy of the case."""
    path = case_dir / "system" / "blockMeshDict"
    original = path.read_text(encoding="utf-8")
    path.write_text(render_block_mesh(original, level), encoding="utf-8")
    return path
