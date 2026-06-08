"""Tests for Phase 11 — 10 golden test cases for month-end evaluation."""
from __future__ import annotations

from decimal import Decimal

import pytest

from harness.eval.suite import (
    GOLDEN_TEST_CASES,
    ExpectedOutcome,
    GoldenTestCase,
    evaluate_outcome,
)


def test_all_10_golden_cases_defined():
    assert len(GOLDEN_TEST_CASES) == 10


def test_golden_cases_have_correct_variance_math():
    """expected_variance must equal gl_balance - bank_balance for every case."""
    for tc in GOLDEN_TEST_CASES:
        computed = tc.gl_balance - tc.bank_balance
        assert computed == tc.expected_variance, (
            f"{tc.id}: expected_variance {tc.expected_variance} != "
            f"gl {tc.gl_balance} - bank {tc.bank_balance} = {computed}"
        )


def test_evaluate_outcome_pass():
    tc = GoldenTestCase(
        id="TC_001",
        description="Exact match",
        gl_balance=Decimal("10000.00"),
        bank_balance=Decimal("10000.00"),
        expected_variance=Decimal("0"),
        expected_outcome=ExpectedOutcome.AUTO_CERTIFIED,
    )
    result = evaluate_outcome(tc, Decimal("0"), "auto_certified")
    assert result["variance_correct"] is True
    assert result["outcome_correct"] is True


def test_evaluate_outcome_fail():
    tc = GoldenTestCase(
        id="TC_001",
        description="Exact match",
        gl_balance=Decimal("10000.00"),
        bank_balance=Decimal("10000.00"),
        expected_variance=Decimal("0"),
        expected_outcome=ExpectedOutcome.AUTO_CERTIFIED,
    )
    result = evaluate_outcome(tc, Decimal("500.00"), "vil_created")
    assert result["variance_correct"] is False
    assert result["outcome_correct"] is False
