"""Registered FastMCP tools must include every name in docs/mcp-tools.md."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from vcfd.mcp_server.server import mcp

REPO = Path(__file__).resolve().parents[1]
DOCS = REPO / "docs" / "mcp-tools.md"
_TABLE_TOOL = re.compile(r"^\| `([A-Za-z0-9_]+)` \|")


def _documented_tools() -> list[str]:
    names: list[str] = []
    in_table = False
    for line in DOCS.read_text(encoding="utf-8").splitlines():
        if line.startswith("| Tool |"):
            in_table = True
            continue
        if in_table:
            if not line.startswith("|"):
                break
            match = _TABLE_TOOL.match(line)
            if match:
                names.append(match.group(1))
    return names


def test_registered_mcp_tools_include_docs_table() -> None:
    documented = _documented_tools()
    assert documented
    assert "build_run_artifacts" in documented
    tools = asyncio.run(mcp.list_tools())
    registered = {tool.name for tool in tools}
    missing = [name for name in documented if name not in registered]
    assert missing == []
    assert "build_run_artifacts" in registered
