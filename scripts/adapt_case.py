#!/usr/bin/env python3
"""Write an adapted aeroacoustic case from a template and optional JSON overrides.

Example:
  uv run python scripts/adapt_case.py tandem30 tandem_cylinders \\
    --config cases/adapt/tandem_30ms.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from vcfd.aero.adapt import adapt_case, load_override_file, summary_for

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Adapt an aeroacoustic OpenFOAM template.")
    parser.add_argument("name", help="Case directory name under cases/workspace")
    parser.add_argument("template", nargs="?", help="Base template name")
    parser.add_argument("--config", type=Path, help="JSON object of parameter overrides")
    parser.add_argument("--freestream-velocity", type=float)
    parser.add_argument("--diameter", type=float)
    parser.add_argument("--spacing", type=float, help="Tandem center spacing in meters")
    parser.add_argument("--spacing-over-diameter", type=float)
    parser.add_argument("--observer-distance-diameters", type=float)
    parser.add_argument("--end-time", type=float)
    parser.add_argument("--delta-t", type=float)
    parser.add_argument("--mesh-density", choices=("coarse", "fine"))
    parser.add_argument("--reynolds-number", type=float)
    parser.add_argument("--cases-root", type=Path, default=ROOT / "cases" / "workspace")
    parser.add_argument("--templates-root", type=Path, default=ROOT / "cases" / "templates")
    args = parser.parse_args(argv)

    overrides: dict = {}
    template = args.template
    if args.config:
        loaded = load_override_file(args.config)
        template = template or loaded.pop("template", None)
        loaded.pop("name", None)
        overrides.update(loaded)
    flags = {
        "freestream_velocity": args.freestream_velocity,
        "diameter": args.diameter,
        "spacing": args.spacing,
        "spacing_over_diameter": args.spacing_over_diameter,
        "observer_distance_diameters": args.observer_distance_diameters,
        "end_time": args.end_time,
        "delta_t": args.delta_t,
        "mesh_density": args.mesh_density,
        "reynolds_number": args.reynolds_number,
    }
    overrides.update({key: value for key, value in flags.items() if value is not None})
    if not template:
        parser.error("Pass a template name or a JSON config with \"template\".")
    try:
        _path, params, warnings = adapt_case(
            args.cases_root,
            args.templates_root,
            args.name,
            template,
            overrides=overrides,
        )
    except (FileExistsError, FileNotFoundError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(summary_for(params, warnings))
    print(json.dumps(params, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
