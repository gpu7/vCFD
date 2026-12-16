#!/usr/bin/env python3
"""Run the repo's MCP compare_to_analytical (gpu7/vCFD master 6091b54) on the copied channel0 case.
Read-only: the function reads fields and returns a dict; nothing is written to the case.
Env: VCFD_CASES_ROOT=<dir containing channel0>, VCFD_OPENFOAM_MODE=docker (so validating is true, as on the Mac)."""
import json, sys, os
from vcfd.mcp_server import server
name = sys.argv[1] if len(sys.argv) > 1 else "channel0"
out = {}
out["default_window"] = server.compare_to_analytical(name)
for a, b in [(5.0, 10.0), (8.0, 9.5), (0.0, 10.0)]:
    out[f"window_{a}_{b}"] = server.compare_to_analytical(name, sample_x_min=a, sample_x_max=b)
print(json.dumps(out, indent=2, default=str))
