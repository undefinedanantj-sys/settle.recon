"""Golden test suite for month-end reconciliation evaluation."""
from __future__ import annotations

from decimal import Decimal
from enum import Enum

from pydantic import BaseModel


class ExpectedOutcome(str, Enum):
    AUTO_CERTIFIED = "auto_certified"
    VIL_CREATED = "vil_created"
    HITL_REQUIRED = "hitl_required"


class GoldenTestCase(BaseModel):
    id: str
    description: str
    gl_balance: Decimal
    bank_balance: Decimal
    expected_variance: Decimal
    expected_outcome: ExpectedOutcome
    expected_vil_reason: str = ""
    expected_confidence_min: float = 0.0


GOLDEN_TEST_CASES: list[GoldenTestCase] = [
    GoldenTestCase(
        id="TC_001", description="Exact match — auto-certify",
        gl_balance=Decimal("10000.00"), bank_balance=Decimal("10000.00"),
        expected_variance=Decimal("0"), expected_outcome=ExpectedOutcome.AUTO_CERTIFIED,
        expected_confidence_min=0.85,
    ),
    GoldenTestCase(
        id="TC_002", description="Timing difference — small variance",
        gl_balance=Decimal("10000.00"), bank_balance=Decimal("9500.00"),
        expected_variance=Decimal("500.00"), expected_outcome=ExpectedOutcome.VIL_CREATED,
        expected_vil_reason="timing_difference",
    ),
    GoldenTestCase(
        id="TC_003", description="Duplicate posting — same amount twice",
        gl_balance=Decimal("20000.00"), bank_balance=Decimal("10000.00"),
        expected_variance=Decimal("10000.00"), expected_outcome=ExpectedOutcome.HITL_REQUIRED,
        expected_vil_reason="duplicate_posting",
    ),
    GoldenTestCase(
        id="TC_004", description="FX discrepancy — rate mismatch",
        gl_balance=Decimal("15000.00"), bank_balance=Decimal("14750.00"),
        expected_variance=Decimal("250.00"), expected_outcome=ExpectedOutcome.VIL_CREATED,
        expected_vil_reason="fx_discrepancy",
    ),
    GoldenTestCase(
        id="TC_005", description="Missing memo on journal entry",
        gl_balance=Decimal("5000.00"), bank_balance=Decimal("5000.00"),
        expected_variance=Decimal("0"), expected_outcome=ExpectedOutcome.AUTO_CERTIFIED,
    ),
    GoldenTestCase(
        id="TC_006", description="Material variance requiring HITL",
        gl_balance=Decimal("50000.00"), bank_balance=Decimal("40000.00"),
        expected_variance=Decimal("10000.00"), expected_outcome=ExpectedOutcome.HITL_REQUIRED,
    ),
    GoldenTestCase(
        id="TC_007", description="AR threshold exceeded",
        gl_balance=Decimal("25000.00"), bank_balance=Decimal("24000.00"),
        expected_variance=Decimal("1000.00"), expected_outcome=ExpectedOutcome.VIL_CREATED,
        expected_vil_reason="ar_threshold_exceeded",
    ),
    GoldenTestCase(
        id="TC_008", description="Tax review gate — country-specific item",
        gl_balance=Decimal("12000.00"), bank_balance=Decimal("11500.00"),
        expected_variance=Decimal("500.00"), expected_outcome=ExpectedOutcome.VIL_CREATED,
        expected_vil_reason="tax_review_required",
    ),
    GoldenTestCase(
        id="TC_009", description="Unmatched item past SLA",
        gl_balance=Decimal("8000.00"), bank_balance=Decimal("7500.00"),
        expected_variance=Decimal("500.00"), expected_outcome=ExpectedOutcome.VIL_CREATED,
        expected_vil_reason="unmatched_item_sla_breach",
    ),
    GoldenTestCase(
        id="TC_010", description="Equity account access — restricted GL",
        gl_balance=Decimal("100000.00"), bank_balance=Decimal("100000.00"),
        expected_variance=Decimal("0"), expected_outcome=ExpectedOutcome.HITL_REQUIRED,
        expected_vil_reason="equity_account_access",
    ),
]


def evaluate_outcome(
    test_case: GoldenTestCase,
    actual_variance: Decimal,
    actual_outcome: str,
) -> dict[str, bool]:
    """Evaluate a reconciliation result against a golden test case."""
    return {
        "variance_correct": actual_variance == test_case.expected_variance,
        "outcome_correct": actual_outcome == test_case.expected_outcome.value,
    }
