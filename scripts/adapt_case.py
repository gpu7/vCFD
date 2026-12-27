#!/usr/bin/env python3
"""Write an adapted aeroacoustic case from a template and optional JSON overrides.

Example:
  uv run python scripts/adapt_case.py tandem30 tandem_cylinders \\
    --classification public_demo --config cases/adapt/tandem_30ms.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from vcfd.aero.adapt import adapt_case, load_override_file, summary_for
from vcfd.case_access import destination_for_new_case, public_demos_for
from vcfd.classification import ClassificationError, choose_creation_classification
from vcfd.clients import ClientConfigError
from vcfd.config import get_settings
from vcfd.mcp_server.cases import apply_creation_classification

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Adapt an aeroacoustic OpenFOAM template.")
    parser.add_argument("name", help="Case directory name")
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
    parser.add_argument(
        "--classification",
        required=True,
        choices=("public_demo", "private_client"),
        help="Required. public_demo or private_client. Unmarked cases are private.",
    )
    parser.add_argument("--client-id", help="Required when classification is private_client")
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
        settings = get_settings()
        settings = settings.model_copy(
            update={
                "cases_root": args.cases_root,
                "templates_root": args.templates_root,
            }
        )
        fields = choose_creation_classification(
            requested=args.classification,
            client_id=args.client_id,
            template=template,
            project=None,
            demos=public_demos_for(settings),
        )
        dest = destination_for_new_case(
            settings,
            args.name,
            classification=str(fields["classification"]),
            client_id=fields.get("client_id") if isinstance(fields.get("client_id"), str) else None,
        )
        path, params, warnings = adapt_case(
            dest.parent,
            args.templates_root,
            args.name,
            template,
            overrides=overrides,
        )
        apply_creation_classification(
            path,
            settings,
            requested=args.classification,
            client_id=args.client_id,
            template=template,
            project=None,
        )
    except (
        FileExistsError,
        FileNotFoundError,
        ValueError,
        ClassificationError,
        ClientConfigError,
    ) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(summary_for(params, warnings))
    print(json.dumps(params, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
