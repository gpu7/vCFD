"""Read Curle observer files written by OpenFOAM v2506."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_POSITION = re.compile(
    r"Position\s*:?\s*\(\s*([eE0-9.+-]+)\s+([eE0-9.+-]+)\s+([eE0-9.+-]+)\s*\)"
)
_OBSERVER_NAME = re.compile(r"observer(\d+)(?:\.dat)?")


def read_curle_observers(case_dir: Path) -> list[dict[str, Any]]:
    """Latest p(Curle) sample for each observer file under postProcessing/.

    OpenFOAM v2506 writes observer0.dat, observer1.dat, and so on.
    A missing directory or an unreadable file yields an empty list.
    """
    root = case_dir / "postProcessing"
    if not root.is_dir():
        return []
    best: dict[int, dict[str, Any]] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        match = _OBSERVER_NAME.fullmatch(path.name)
        if not match:
            continue
        sample = _parse_observer(path, int(match.group(1)))
        if sample is None:
            continue
        previous = best.get(sample["observer"])
        if previous is None or _later(sample, previous):
            best[sample["observer"]] = sample
    return [best[key] for key in sorted(best)]


def _later(sample: dict[str, Any], previous: dict[str, Any]) -> bool:
    time = sample.get("time")
    previous_time = previous.get("time")
    if time is None:
        return False
    if previous_time is None:
        return True
    return float(time) >= float(previous_time)


def _parse_observer(path: Path, index: int) -> dict[str, Any] | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    position: list[float] | None = None
    last: tuple[float, float] | None = None
    for line in text.splitlines():
        found = _POSITION.search(line)
        if found:
            position = [float(found.group(i)) for i in (1, 2, 3)]
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("//"):
            continue
        parts = stripped.split()
        if len(parts) < 2:
            continue
        try:
            last = (float(parts[0]), float(parts[1]))
        except ValueError:
            continue
    if last is None and position is None:
        return None
    return {
        "observer": index,
        "position": position,
        "time": None if last is None else last[0],
        "p_curle": None if last is None else last[1],
        "path": _relative_to_case(path),
    }


def _relative_to_case(path: Path) -> str:
    for parent in path.parents:
        if parent.name == "postProcessing":
            return str(path.relative_to(parent.parent))
    return path.name
