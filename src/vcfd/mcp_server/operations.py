"""Background operations for MCP calls that can outlast a voice-session timeout.

Work runs on a daemon thread and survives the tool call. A server restart
does not resume an in-flight thread; the persisted record is marked failed
so a later status check can report that exactly.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

ProgressFn = Callable[[str], None]
WorkFn = Callable[[ProgressFn], dict[str, Any]]


class OperationState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


ACTIVE_STATES = {OperationState.QUEUED, OperationState.RUNNING}


@dataclass
class OperationRecord:
    operation_id: str
    kind: str
    key: str
    state: OperationState = OperationState.QUEUED
    step: str = "queued"
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    error: str | None = None
    result: dict[str, Any] | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def elapsed_sec(self) -> float:
        end = self.finished_at if self.finished_at is not None else time.time()
        start = self.started_at or self.created_at
        return max(0.0, end - start)

    def to_dict(self, *, include_result: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "operation_id": self.operation_id,
            "kind": self.kind,
            "key": self.key,
            "state": self.state.value,
            "step": self.step,
            "elapsed_sec": round(self.elapsed_sec(), 3),
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "error": self.error,
            "meta": dict(self.meta),
        }
        if include_result:
            payload["result"] = self.result
        if self.result and isinstance(self.result.get("data"), dict):
            data = self.result["data"]
            for name in (
                "commit_sha",
                "pushed",
                "pr_url",
                "pr_number",
                "branch",
                "files_pulled",
                "bytes_pulled",
                "file_count",
            ):
                if name in data:
                    payload[name] = data[name]
        return payload


class OperationManager:
    """Filesystem-backed operation tracker with in-process worker threads."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._records: dict[str, OperationRecord] = {}
        self._load_existing()

    def _path(self, operation_id: str) -> Path:
        return self.root / f"{operation_id}.json"

    def _load_existing(self) -> None:
        if not self.root.exists():
            return
        for path in self.root.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                data["state"] = OperationState(data["state"])
                rec = OperationRecord(
                    operation_id=data["operation_id"],
                    kind=data["kind"],
                    key=data["key"],
                    state=data["state"],
                    step=data.get("step") or data["state"],
                    created_at=float(data.get("created_at") or time.time()),
                    started_at=data.get("started_at"),
                    finished_at=data.get("finished_at"),
                    error=data.get("error"),
                    result=data.get("result"),
                    meta=data.get("meta") or {},
                )
            except Exception:
                continue
            if rec.state in ACTIVE_STATES:
                rec.state = OperationState.FAILED
                rec.step = "failed"
                rec.finished_at = time.time()
                rec.error = "The server restarted before this operation finished."
                self._persist(rec)
            self._records[rec.operation_id] = rec

    def _persist(self, rec: OperationRecord) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        payload = rec.to_dict(include_result=True)
        self._path(rec.operation_id).write_text(
            json.dumps(payload, indent=2),
            encoding="utf-8",
        )

    def get(self, operation_id: str) -> OperationRecord | None:
        with self._lock:
            return self._records.get(operation_id)

    def find_active(self, key: str) -> OperationRecord | None:
        with self._lock:
            matches = [
                rec
                for rec in self._records.values()
                if rec.key == key and rec.state in ACTIVE_STATES
            ]
        if not matches:
            return None
        matches.sort(key=lambda rec: rec.created_at, reverse=True)
        return matches[0]

    def list_recent(self, limit: int = 20) -> list[OperationRecord]:
        with self._lock:
            records = list(self._records.values())
        records.sort(key=lambda rec: rec.created_at, reverse=True)
        return records[: max(1, min(limit, 100))]

    def set_step(self, operation_id: str, step: str) -> None:
        with self._lock:
            rec = self._records.get(operation_id)
            if rec is None or rec.state not in ACTIVE_STATES:
                return
            rec.step = step
            self._persist(rec)

    def start(
        self,
        *,
        kind: str,
        key: str,
        work: WorkFn,
        step: str = "queued",
        meta: dict[str, Any] | None = None,
    ) -> tuple[OperationRecord, bool]:
        """Start work, or return the active operation for the same key.

        The boolean is True when this call started a new operation.
        """
        with self._lock:
            for rec in self._records.values():
                if rec.key == key and rec.state in ACTIVE_STATES:
                    return rec, False
            operation_id = uuid.uuid4().hex[:12]
            rec = OperationRecord(
                operation_id=operation_id,
                kind=kind,
                key=key,
                state=OperationState.QUEUED,
                step=step,
                meta=meta or {},
            )
            self._records[operation_id] = rec
            self._persist(rec)

        def _run() -> None:
            with self._lock:
                current = self._records.get(operation_id)
                if current is None:
                    return
                current.state = OperationState.RUNNING
                current.started_at = time.time()
                if current.step == "queued":
                    current.step = "running"
                self._persist(current)

            def progress(next_step: str) -> None:
                self.set_step(operation_id, next_step)

            try:
                result = work(progress)
            except Exception as exc:  # noqa: BLE001 — surface the exact failure
                result = {
                    "summary": str(exc),
                    "success": False,
                    "data": {},
                    "warnings": [],
                }
            succeeded = bool(result.get("success", False))
            with self._lock:
                current = self._records.get(operation_id)
                if current is None:
                    return
                current.result = result
                current.finished_at = time.time()
                if succeeded:
                    current.state = OperationState.SUCCEEDED
                    current.step = "done"
                    current.error = None
                else:
                    current.state = OperationState.FAILED
                    current.step = "failed"
                    current.error = str(result.get("summary") or "Operation failed.")
                self._persist(current)

        threading.Thread(target=_run, name=f"vcfd-op-{operation_id}", daemon=True).start()
        return rec, True
