"""Locate a FreeCADCmd executable for headless CAD generation."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

MAC_CANDIDATES = (
    "/Applications/FreeCAD.app/Contents/Resources/bin/FreeCADCmd",
    "/Applications/FreeCAD.app/Contents/MacOS/FreeCADCmd",
)
PATH_NAMES = ("FreeCADCmd", "freecadcmd")


class FreeCADNotFoundError(FileNotFoundError):
    """Raised when FreeCADCmd cannot be resolved in non-mock mode."""


def discover_freecad_cmd(explicit: str | None = None) -> str | None:
    """Return a FreeCADCmd path, or None if none of the known locations exist.

    Order: explicit / VCFD_FREECAD_CMD, PATH names, then the Mac app bundle.
    """
    requested = (explicit or os.environ.get("VCFD_FREECAD_CMD") or "").strip()
    if requested:
        path = Path(requested).expanduser()
        if path.is_file() and os.access(path, os.X_OK):
            return str(path.resolve())
        found = shutil.which(requested)
        if found:
            return found
        raise FreeCADNotFoundError(
            f"VCFD_FREECAD_CMD is set to '{requested}', but that executable was not found."
        )

    for name in PATH_NAMES:
        found = shutil.which(name)
        if found:
            return found
    for candidate in MAC_CANDIDATES:
        path = Path(candidate)
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


def require_freecad_cmd(explicit: str | None = None) -> str:
    found = discover_freecad_cmd(explicit)
    if found:
        return found
    raise FreeCADNotFoundError(
        "FreeCADCmd was not found. Install FreeCAD or set VCFD_FREECAD_CMD "
        "to the FreeCADCmd executable. Mock mode (VCFD_OPENFOAM_MODE=mock) "
        "writes placeholder CAD and STL files without FreeCAD."
    )
