"""Locate Gmsh for STEP to MSH v2.2 meshing."""

from __future__ import annotations

import importlib.util
import os
import shutil
from pathlib import Path

HOMEBREW_CANDIDATES = (
    "/opt/homebrew/bin/gmsh",
    "/usr/local/bin/gmsh",
)
PATH_NAMES = ("gmsh",)


class GmshNotFoundError(FileNotFoundError):
    """Raised when neither the Gmsh Python API nor a gmsh executable is available."""


def python_gmsh_available() -> bool:
    """True when the gmsh Python package can be imported."""
    return importlib.util.find_spec("gmsh") is not None


def discover_gmsh_cmd(explicit: str | None = None) -> str | None:
    """Return a gmsh executable path, or None if none of the known locations exist.

    Order: explicit / VCFD_GMSH_CMD, PATH, then Homebrew locations.
    """
    requested = (explicit or os.environ.get("VCFD_GMSH_CMD") or "").strip()
    if requested:
        path = Path(requested).expanduser()
        if path.is_file() and os.access(path, os.X_OK):
            return str(path.resolve())
        found = shutil.which(requested)
        if found:
            return found
        raise GmshNotFoundError(
            f"VCFD_GMSH_CMD is set to '{requested}', but that executable was not found."
        )

    for name in PATH_NAMES:
        found = shutil.which(name)
        if found:
            return found
    for candidate in HOMEBREW_CANDIDATES:
        path = Path(candidate)
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


def require_gmsh(explicit: str | None = None) -> tuple[str | None, bool]:
    """Return (cli_path_or_None, python_api_available).

    A VCFD_GMSH_CMD / explicit path forces the CLI. Otherwise the Python API
    is preferred, then a discovered gmsh executable.
    """
    requested = (explicit or os.environ.get("VCFD_GMSH_CMD") or "").strip()
    if requested:
        return discover_gmsh_cmd(explicit), False
    if python_gmsh_available():
        return discover_gmsh_cmd(None), True
    found = discover_gmsh_cmd(None)
    if found:
        return found, False
    raise GmshNotFoundError(
        "Gmsh was not found. Install the gmsh Python package or the gmsh "
        "executable, or set VCFD_GMSH_CMD to the gmsh executable. Mock mode "
        "(VCFD_OPENFOAM_MODE=mock) writes a placeholder MSH v2.2 file without Gmsh."
    )
