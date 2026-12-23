"""Campaign wall-clock budget shared by all three case studies."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from vcfd.campaign.constants import CAMPAIGN_BUDGET_SEC


class BudgetExceeded(RuntimeError):
    """The 2-hour openfoam-gpu campaign cap has been reached."""


def load_budget(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {
            "budget_sec": CAMPAIGN_BUDGET_SEC,
            "used_sec": 0.0,
            "runs": [],
            "stopped": False,
            "stop_reason": None,
        }
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Campaign budget file is not a JSON object.")
    return data


def remaining_sec(state: dict[str, Any]) -> float:
    return float(state["budget_sec"]) - float(state["used_sec"])


def charge(state: dict[str, Any], seconds: float, label: str) -> dict[str, Any]:
    """Add elapsed compute time. Stop when the campaign cap is hit."""
    if seconds < 0:
        raise ValueError("Elapsed seconds must be non-negative.")
    used = float(state["used_sec"]) + float(seconds)
    state["used_sec"] = used
    runs = list(state.get("runs") or [])
    runs.append({"label": label, "seconds": float(seconds), "used_sec": used})
    state["runs"] = runs
    if used >= float(state["budget_sec"]):
        state["stopped"] = True
        state["stop_reason"] = (
            f"Campaign budget of {state['budget_sec']} s was reached "
            f"after {used:.1f} s of openfoam-gpu compute."
        )
    return state


def assert_can_start(state: dict[str, Any], needed_sec: float = 1.0) -> None:
    if state.get("stopped"):
        raise BudgetExceeded(str(state.get("stop_reason") or "Campaign budget exhausted."))
    left = remaining_sec(state)
    if left < needed_sec:
        raise BudgetExceeded(
            f"Campaign budget has {left:.1f} s left, which is below {needed_sec:.1f} s."
        )


def save_budget(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
