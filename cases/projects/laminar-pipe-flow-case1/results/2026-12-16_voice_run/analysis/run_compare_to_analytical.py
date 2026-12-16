#!/usr/bin/env python3
"""Run the repo's MCP compare_to_analytical (gpu7/vCFD master de5b189, PR #49) on a scratch copy of the channel1 case.
Since PR #49 the tool writes <case>/validation.json, so it is run on /workspace/case1_rerun/channel1, not on the staged evidence copy.
Env: VCFD_CASES_ROOT=/workspace/case1_rerun, VCFD_OPENFOAM_MODE=docker (so validating is true, as on the Mac)."""
import json, sys, hashlib
from vcfd.mcp_server import server
name = sys.argv[1] if len(sys.argv) > 1 else "channel1"
out = {}
out["default_window"] = server.compare_to_analytical(name)
written = open(f"/workspace/case1_rerun/{name}/validation.json", "rb").read()
for a, b in [(5.0, 10.0), (8.0, 9.5), (0.0, 10.0)]:
    out[f"window_{a}_{b}"] = server.compare_to_analytical(name, sample_x_min=a, sample_x_max=b)
out["_default_window_file_sha256"] = hashlib.sha256(written).hexdigest()
print(json.dumps(out, indent=2, default=str))
