"""Tests for Phase 8 — execution orchestrator with hallucination source validation."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from harness.agents.orchestrator import EvidenceValidator, ReconciliationAgent
from harness.prompt.assembler import Evidence


def _make_evidence(source_id: str) -> Evidence:
    return Evidence(
        source_id=source_id,
        source_type="gl_balance",
        retrieved_at=datetime.now(tz=timezone.utc),
        ttl_seconds=600,
        payload={"balance": "10000.00"},
    )


def test_evidence_validator_passes_real_source_ids():
    validator = EvidenceValidator()
    cache = {"erp:gl:ACC-001:2024-01": _make_evidence("erp:gl:ACC-001:2024-01")}
    text = "GL matches. [EVIDENCE: erp:gl:ACC-001:2024-01] [CONFIDENCE: high]"
    valid, hallucinated = validator.validate_sources(text, cache)
    assert valid is True
    assert hallucinated == []


def test_evidence_validator_fails_hallucinated_source_id():
    validator = EvidenceValidator()
    cache = {"erp:gl:ACC-001:2024-01": _make_evidence("erp:gl:ACC-001:2024-01")}
    text = "Analysis. [EVIDENCE: erp:gl:FAKE-999:2024-01] [CONFIDENCE: high]"
    valid, hallucinated = validator.validate_sources(text, cache)
    assert valid is False
    assert "erp:gl:FAKE-999:2024-01" in hallucinated


def test_evidence_validator_data_missing_not_hallucinated():
    """DATA_MISSING is a sentinel value — not a hallucination."""
    validator = EvidenceValidator()
    cache: dict = {}
    text = "No data. [EVIDENCE: DATA_MISSING] [CONFIDENCE: low]"
    valid, hallucinated = validator.validate_sources(text, cache)
    assert valid is True


def test_extract_confidence_high():
    conf = ReconciliationAgent._extract_confidence(
        "Result. [BECAUSE: match] [EVIDENCE: src] [CONFIDENCE: high]"
    )
    assert conf == 0.9


def test_extract_confidence_low():
    conf = ReconciliationAgent._extract_confidence(
        "Result. [BECAUSE: unclear] [EVIDENCE: src] [CONFIDENCE: low]"
    )
    assert conf == 0.3


def test_extract_confidence_defaults_to_0_5():
    conf = ReconciliationAgent._extract_confidence("No confidence tag here.")
    assert conf == 0.5
