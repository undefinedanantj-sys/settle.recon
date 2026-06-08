"""Tests for Phase 10 — SHA-256 hash-chain audit ledger."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from harness.observability.ledger import AuditLedger, DecisionRecord


def _make_record(turn_id: str = "step-001") -> DecisionRecord:
    return DecisionRecord(
        turn_id=turn_id,
        reasoning_chain=["GL balance matches bank balance."],
        evidence_cited=["erp:gl:ACC-001:2024-01"],
        confidence=0.9,
        alternatives_considered=["timing difference"],
        governance_metadata={"account_id": "ACC-001"},
    )


def test_decision_record_hash_changes_with_content():
    r1 = _make_record("step-001")
    r2 = _make_record("step-002")
    assert r1.compute_hash() != r2.compute_hash()


def test_chain_links_prev_hash():
    with tempfile.TemporaryDirectory() as tmpdir:
        ledger = AuditLedger(Path(tmpdir))
        h1 = ledger.log_decision(_make_record("step-001"))
        r2 = _make_record("step-002")
        h2 = ledger.log_decision(r2)
        # Second record's prev_hash must equal first record's hash
        stored = DecisionRecord.model_validate_json(
            (Path(tmpdir) / "step-002.json").read_text()
        )
        assert stored.prev_hash == h1
        assert ledger.last_hash == h2
        assert ledger.chain_length == 2


def test_tampered_record_fails_verification():
    with tempfile.TemporaryDirectory() as tmpdir:
        ledger = AuditLedger(Path(tmpdir))
        ledger.log_decision(_make_record("step-001"))

        # Tamper: overwrite the stored JSON with corrupted content
        record_path = Path(tmpdir) / "step-001.json"
        data = json.loads(record_path.read_text())
        data["confidence"] = 0.0  # mutate a field
        record_path.write_text(json.dumps(data))

        assert ledger.verify_chain(Path(tmpdir)) is False


def test_fresh_chain_verifies_clean():
    with tempfile.TemporaryDirectory() as tmpdir:
        ledger = AuditLedger(Path(tmpdir))
        ledger.log_decision(_make_record("step-001"))
        ledger.log_decision(_make_record("step-002"))
        assert ledger.verify_chain(Path(tmpdir)) is True
