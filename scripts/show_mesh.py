#!/usr/bin/env python3
"""Open an OpenFOAM .foam file in ParaView as a wireframe in a solid color.

ParaView 6.2 rejects a data filename next to ``--script``. The GUI launch is::

    /Applications/ParaView-6.2.0.app/Contents/MacOS/paraview --script=<this-file>

with ``VCFD_PARAVIEW_FOAM`` set to the ``.foam`` path. A manual run can pass
that path as the first argument instead.
"""

from __future__ import annotations

import os
import sys


def foam_path() -> str:
    """Return the .foam path from argv or VCFD_PARAVIEW_FOAM."""
    for arg in sys.argv[1:]:
        if not arg.startswith("-"):
            return arg
    env = os.environ.get("VCFD_PARAVIEW_FOAM", "").strip()
    if env:
        return env
    raise SystemExit("Usage: show_mesh.py <case.foam>")


def main() -> None:
    foam = foam_path()
    from paraview.simple import (
        ColorBy,
        GetActiveViewOrCreate,
        OpenFOAMReader,
        Render,
        ResetCamera,
        Show,
    )

    reader = OpenFOAMReader(FileName=foam)
    reader.MeshRegions = ["internalMesh"]
    view = GetActiveViewOrCreate("RenderView")
    display = Show(reader, view)
    # Default view: Wireframe, Solid Color (no scalar coloring).
    display.SetRepresentationType("Wireframe")
    ColorBy(display, None)
    ResetCamera(view)
    Render(view)


if __name__ == "__main__":
    main()
