"""Tests for Phase 9 — intent router with budget enforcement."""
from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from harness.agents.router import BudgetExceededException, IntentRouter, ReconIntent


def _make_router(model_id: str = "claude-sonnet-4-6") -> IntentRouter:
    config = MagicMock()
    config.model_id = model_id
    return IntentRouter(config)


def test_gl_match_intent_routes_to_haiku():
    router = _make_router()
    model = router.get_model_for_query("Does the GL balance match the bank balance?", "ACC-001")
    assert model == "claude-haiku-4-5"


def test_vil_analysis_routes_to_sonnet():
    router = _make_router()
    model = router.get_model_for_query("Investigate the variance in this account.", "ACC-001")
    assert model == "claude-sonnet-4-6"


def test_budget_exceeded_raises_exception():
    router = _make_router()
    # Record cost at the ceiling
    router.record_cost("ACC-001", Decimal("50.00"))
    with pytest.raises(BudgetExceededException, match="budget cap"):
        router.get_model_for_query("match gl balance", "ACC-001")


def test_low_confidence_falls_back_to_primary_model():
    primary = "claude-sonnet-4-6"
    router = _make_router(model_id=primary)
    # Query that matches nothing → UNKNOWN intent → confidence 0.40 < 0.85 threshold
    model = router.get_model_for_query("something completely unrelated xyz", "ACC-001")
    assert model == primary
