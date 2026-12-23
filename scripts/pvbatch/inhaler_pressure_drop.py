# Write an inhaler pressure-drop bar from a campaign run.json.
from __future__ import annotations

import json
import sys
from pathlib import Path

from vcfd.campaign.figures import write_timing_svg


def main() -> int:
    run_path = Path(sys.argv[1] if len(sys.argv) > 1 else "run.json")
    out_dir = Path(sys.argv[2] if len(sys.argv) > 2 else ".")
    record = json.loads(run_path.read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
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
        out_dir / "inhaler_pressure_drop.svg",
    )
    print(out_dir / "inhaler_pressure_drop.svg")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
