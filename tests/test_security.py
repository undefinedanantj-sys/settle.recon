"""Tests for Phase 6 — security guardrails, HITL gate, SSRF guard."""
from __future__ import annotations

from decimal import Decimal

import pytest

from harness.guardrails.input_output import (
    EscalationController,
    EscalationTier,
    HITLGate,
    ReconciliationResult,
    validate_url,
)


def _make_result(**kwargs) -> ReconciliationResult:
    defaults = dict(
        account_id="ACC-001",
        gl_balance=Decimal("10000.00"),
        bank_balance=Decimal("9500.00"),
        variance=Decimal("500.00"),
        confidence_score=0.90,
    )
    defaults.update(kwargs)
    return ReconciliationResult(**defaults)


def test_reconciliation_result_valid():
    r = _make_result()
    assert r.variance == Decimal("500.00")


def test_reconciliation_result_invalid_variance():
    with pytest.raises(ValueError, match="Numerical confabulation"):
        ReconciliationResult(
            account_id="ACC-001",
            gl_balance=Decimal("10000.00"),
            bank_balance=Decimal("9500.00"),
            variance=Decimal("999.00"),  # wrong — should be 500
            confidence_score=0.90,
        )


def test_hitl_gate_blocks_certification_confirm():
    gate = HITLGate(can_certify=True)
    allowed, reason = gate.check("certification_confirm")
    assert allowed is False
    assert "HITL required" in reason


def test_hitl_gate_blocks_large_variance():
    gate = HITLGate(can_certify=True)
    allowed, reason = gate.check("read_balance", variance=Decimal("6000.00"))
    assert allowed is False
    assert "materiality" in reason


def test_hitl_gate_allows_safe_action():
    gate = HITLGate(can_certify=True)
    allowed, reason = gate.check("read_balance")
    assert allowed is True
    assert reason == "ok"


def test_escalation_senior_on_large_variance():
    controller = EscalationController()
    result = _make_result(
        gl_balance=Decimal("20000.00"),
        bank_balance=Decimal("10000.00"),
        variance=Decimal("10000.00"),
        confidence_score=0.90,
    )
    tier = controller.evaluate(result)
    assert tier == EscalationTier.SENIOR_ACCOUNTANT


def test_escalation_team_on_low_confidence():
    controller = EscalationController()
    result = _make_result(
        gl_balance=Decimal("10000.00"),
        bank_balance=Decimal("9800.00"),
        variance=Decimal("200.00"),
        confidence_score=0.70,
    )
    tier = controller.evaluate(result)
    assert tier == EscalationTier.TEAM_MEMBER


def test_ssrf_guard_blocks_unknown_domain():
    with pytest.raises(PermissionError, match="SSRF blocked"):
        validate_url("https://evil.example.com/steal")
