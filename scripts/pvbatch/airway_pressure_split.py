# Write pressure-drop and flow-split bars from a campaign run.json.
#   python3 scripts/pvbatch/airway_pressure_split.py run.json out_dir
# Idealized, illustrative geometry — not patient-specific clinical data.
from __future__ import annotations

import json
import sys
from pathlib import Path

from vcfd.campaign.figures import write_airway_split_svg, write_timing_svg


def main() -> int:
    run_path = Path(sys.argv[1] if len(sys.argv) > 1 else "run.json")
    out_dir = Path(sys.argv[2] if len(sys.argv) > 2 else ".")
    record = json.loads(run_path.read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    write_airway_split_svg(
        record.get("flow_split_left"),
        record.get("flow_split_right"),
        out_dir / "airway_flow_split.svg",
    )
    write_timing_svg(
        {
            "rows": [
                {
                    "mesh_level": record.get("mesh_level"),
                    "mode": "delta_p_pa",
                    "solve_time_sec": {"median": record.get("delta_p_pa") or 0.0},
                }
            ]
        },
        out_dir / "airway_pressure_drop.svg",
    )
    print(out_dir / "airway_flow_split.svg")
    print(out_dir / "airway_pressure_drop.svg")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
