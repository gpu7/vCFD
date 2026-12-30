"""Wait for background MCP operations unless a test asks for the raw return."""

from __future__ import annotations

import time
from typing import Any

import pytest

from vcfd.mcp_server import server as srv

_SLOW_TOOLS = (
    "generate_cad_geometry",
    "generate_mesh",
    "check_mesh",
    "export_for_paraview",
    "visualize_case",
    "paraview_capture",
    "build_run_artifacts",
    "archive_case_results",
    "upload_client_inputs",
    "fetch_client_inputs",
    "apply_client_inputs",
    "archive_client_results",
)


def finish_operation(result: dict[str, Any], *, timeout: float = 30.0) -> dict[str, Any]:
    data = result.get("data") or {}
    operation_id = data.get("operation_id")
    state = data.get("state")
    if not operation_id or state not in {"queued", "running"}:
        return result
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = srv.get_operation_status(str(operation_id))
        current = (status.get("data") or {}).get("state")
        if current in {"succeeded", "failed"}:
            final = (status.get("data") or {}).get("result")
            if isinstance(final, dict) and "summary" in final:
                return final
            return status
        time.sleep(0.02)
    raise AssertionError(f"operation {operation_id} did not finish")


@pytest.fixture(autouse=True)
def _await_slow_mcp_tools(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    if request.node.get_closest_marker("raw_operation"):
        return
    for name in _SLOW_TOOLS:
        original = getattr(srv, name)

        def wrapper(*args: Any, _original: Any = original, **kwargs: Any) -> dict[str, Any]:
            return finish_operation(_original(*args, **kwargs))

        monkeypatch.setattr(srv, name, wrapper)
