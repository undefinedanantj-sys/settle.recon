"""
Flow-instance working memory for month-end reconciliation.
LangGraph TypedDict state with annotated reducers.
"""
from __future__ import annotations

import operator
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, TypedDict
from uuid import uuid4

from pydantic import BaseModel, Field


class ReconciliationStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    VARIANCE_DETECTED = "variance_detected"
    AWAITING_HITL = "awaiting_hitl"
    CERTIFIED = "certified"
    ABORTED = "aborted"


class VILEntry(BaseModel):
    """Variance Investigation Log entry — immutable once created."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    account_id: str
    gl_balance: Decimal  # Always Decimal — never float for financial data
    bank_balance: Decimal
    variance: Decimal
    reason_code: str
    first_pass_analysis: str
    sox_control_ids: list[str] = Field(default_factory=list)
    is_resolved: bool = False
    evidence_source_ids: list[str] = Field(default_factory=list)

    def model_post_init(self, __context: Any) -> None:
        # Invariant: variance must equal gl_balance - bank_balance
        computed = self.gl_balance - self.bank_balance
        if self.variance != computed:
            raise ValueError(
                f"Variance invariant violated: {self.variance} != "
                f"{self.gl_balance} - {self.bank_balance} = {computed}"
            )


class ControlGateStatus(BaseModel):
    control_id: str
    passed: bool
    checked_at: str  # ISO8601
    notes: str = ""


class Claim(BaseModel):
    """Typed claim in the claim graph — TTL-enforced source of truth."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    subject: str  # e.g. "account:ACC-1001"
    predicate: str  # e.g. "gl_balance"
    value: str  # Stored as string; parse to Decimal when used
    source: str  # source_id from Evidence
    observed_at: str  # ISO8601
    ttl_seconds: int
    confidence: float
    content_hash: str  # SHA-256 of value+source+observed_at

    def is_stale(self, now_iso: str) -> bool:
        from datetime import datetime, timezone

        observed = datetime.fromisoformat(self.observed_at)
        now = datetime.fromisoformat(now_iso)
        age = (now - observed).total_seconds()
        return age > self.ttl_seconds


def _merge_vil_by_id(
    existing: dict[str, VILEntry], new: dict[str, VILEntry]
) -> dict[str, VILEntry]:
    """Reducer: merge VIL entries by ID — no duplicates."""
    return {**existing, **new}


def _append_list(existing: list[str], new: list[str]) -> list[str]:
    """Reducer: append-only list."""
    return existing + new


def _overwrite(existing: Any, new: Any) -> Any:  # noqa: ARG001
    """Reducer: last-write-wins."""
    return new


class ReconState(TypedDict):
    """
    Flow-instance working memory for a single reconciliation run.
    All reducers are explicit — no implicit state mutation.
    """

    # Overwrite reducers
    run_id: Annotated[str, _overwrite]
    gl_period: Annotated[str, _overwrite]
    account_id: Annotated[str, _overwrite]
    status: Annotated[ReconciliationStatus, _overwrite]
    replan_signal: Annotated[bool, _overwrite]

    # Merge-by-ID reducers (no duplicates)
    vil_entries: Annotated[dict[str, VILEntry], _merge_vil_by_id]
    control_gate_statuses: Annotated[dict[str, ControlGateStatus], operator.ior]

    # Append-only reducers (immutable history)
    audit_trail: Annotated[list[str], _append_list]
    claim_refs: Annotated[list[str], _append_list]

    # Overwrite — latest selected certification
    selected_certification: Annotated[dict[str, Any] | None, _overwrite]
