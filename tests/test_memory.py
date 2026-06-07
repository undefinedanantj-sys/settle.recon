"""Tests for state reducers, VILEntry invariant, and pre-certification gate."""
from __future__ import annotations

from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from harness.core.memory import ClaimGraph, PreCertificationGate, make_claim
from harness.core.state import (
    ReconciliationStatus,
    ReconState,
    VILEntry,
    _append_list,
    _merge_vil_by_id,
)


# ---------------------------------------------------------------------------
# VILEntry invariant
# ---------------------------------------------------------------------------


def test_vil_entry_variance_invariant_passes() -> None:
    vil = VILEntry(
        account_id="ACC-1001",
        gl_balance=Decimal("10000.00"),
        bank_balance=Decimal("9500.00"),
        variance=Decimal("500.00"),
        reason_code="TIMING_DIFF",
        first_pass_analysis="Pending deposit identified",
    )
    assert vil.variance == Decimal("500.00")


def test_vil_entry_variance_invariant_fails_on_wrong_variance() -> None:
    with pytest.raises(ValueError, match="Variance invariant violated"):
        VILEntry(
            account_id="ACC-1001",
            gl_balance=Decimal("10000.00"),
            bank_balance=Decimal("9500.00"),
            variance=Decimal("999.00"),  # wrong — should be 500.00
            reason_code="TIMING_DIFF",
            first_pass_analysis="Test",
        )


# ---------------------------------------------------------------------------
# Reducers
# ---------------------------------------------------------------------------


def test_merge_vil_no_duplicates() -> None:
    vil_a = VILEntry(
        account_id="A",
        gl_balance=Decimal("100"),
        bank_balance=Decimal("90"),
        variance=Decimal("10"),
        reason_code="X",
        first_pass_analysis="Y",
    )
    vil_a_id = vil_a.id
    merged = _merge_vil_by_id({vil_a_id: vil_a}, {vil_a_id: vil_a})
    assert len(merged) == 1


def test_append_list_is_additive() -> None:
    result = _append_list(["a", "b"], ["c"])
    assert result == ["a", "b", "c"]


# ---------------------------------------------------------------------------
# Claim staleness
# ---------------------------------------------------------------------------


def test_claim_is_stale_after_ttl() -> None:
    from datetime import datetime, timedelta, timezone

    past = (datetime.now(tz=timezone.utc) - timedelta(seconds=700)).isoformat()
    claim = make_claim("account:A", "gl_balance", "1000", "src-1", ttl_seconds=600, confidence=0.9)
    # Manually set observed_at to past
    claim = claim.model_copy(update={"observed_at": past})
    now = datetime.now(tz=timezone.utc).isoformat()
    assert claim.is_stale(now)


def test_claim_not_stale_within_ttl() -> None:
    from datetime import datetime, timezone

    claim = make_claim("account:A", "gl_balance", "1000", "src-1", ttl_seconds=600, confidence=0.9)
    now = datetime.now(tz=timezone.utc).isoformat()
    assert not claim.is_stale(now)


# ---------------------------------------------------------------------------
# PreCertificationGate
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gate_blocks_when_stale_claims_exist() -> None:
    mock_graph = AsyncMock(spec=ClaimGraph)
    stale_claim = make_claim("account:A", "gl_balance", "1000", "src", 600, 0.9)
    mock_graph.stale_claims.return_value = [stale_claim]

    gate = PreCertificationGate(mock_graph)
    state: ReconState = {
        "run_id": "r1",
        "gl_period": "2024-01",
        "account_id": "ACC-1001",
        "status": ReconciliationStatus.IN_PROGRESS,
        "replan_signal": False,
        "vil_entries": {},
        "control_gate_statuses": {},
        "audit_trail": [],
        "claim_refs": ["claim-1"],
        "selected_certification": None,
    }
    result = await gate.validate(state)
    assert result["can_certify"] is False
    assert result["replan_signal"] is True


@pytest.mark.asyncio
async def test_gate_blocks_when_unresolved_vils() -> None:
    mock_graph = AsyncMock(spec=ClaimGraph)
    mock_graph.stale_claims.return_value = []  # no stale claims

    gate = PreCertificationGate(mock_graph)
    vil = VILEntry(
        account_id="ACC-1001",
        gl_balance=Decimal("1000"),
        bank_balance=Decimal("900"),
        variance=Decimal("100"),
        reason_code="X",
        first_pass_analysis="Y",
    )
    state: ReconState = {
        "run_id": "r1",
        "gl_period": "2024-01",
        "account_id": "ACC-1001",
        "status": ReconciliationStatus.VARIANCE_DETECTED,
        "replan_signal": False,
        "vil_entries": {vil.id: vil},
        "control_gate_statuses": {},
        "audit_trail": [],
        "claim_refs": [],
        "selected_certification": None,
    }
    result = await gate.validate(state)
    assert result["can_certify"] is False


@pytest.mark.asyncio
async def test_gate_passes_with_no_issues() -> None:
    mock_graph = AsyncMock(spec=ClaimGraph)
    mock_graph.stale_claims.return_value = []

    gate = PreCertificationGate(mock_graph)
    state: ReconState = {
        "run_id": "r1",
        "gl_period": "2024-01",
        "account_id": "ACC-1001",
        "status": ReconciliationStatus.IN_PROGRESS,
        "replan_signal": False,
        "vil_entries": {},
        "control_gate_statuses": {},
        "audit_trail": [],
        "claim_refs": [],
        "selected_certification": None,
    }
    result = await gate.validate(state)
    assert result["can_certify"] is True
