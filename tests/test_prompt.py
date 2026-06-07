"""Tests for the prompt assembler and output validator."""
from __future__ import annotations

import pytest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from harness.prompt.assembler import (
    ContextAssembler,
    Evidence,
    OutputValidator,
    PromptContext,
    TTL_GL_BALANCE,
)
from harness.prompt.templates import ATLAS_RECON_SYSTEM_PROMPT


# ---------------------------------------------------------------------------
# OutputValidator
# ---------------------------------------------------------------------------

def test_validator_passes_complete_response() -> None:
    resp = (
        "The account is certified. "
        "[BECAUSE: GL and bank balances match exactly.] "
        "[EVIDENCE: GL-ACC-1001-2024-01] "
        "[CONFIDENCE: high]"
    )
    valid, missing = OutputValidator().validate(resp)
    assert valid
    assert missing == []


def test_validator_fails_missing_evidence() -> None:
    resp = "[BECAUSE: match] [CONFIDENCE: high] but no evidence tag"
    valid, missing = OutputValidator().validate(resp)
    assert not valid
    assert "[EVIDENCE:" in missing


def test_validator_fails_all_missing() -> None:
    valid, missing = OutputValidator().validate("plain text response")
    assert not valid
    assert len(missing) == 3


def test_retry_prompt_names_missing_tags() -> None:
    prompt = OutputValidator().build_retry_prompt(["[BECAUSE:", "[EVIDENCE:"])
    assert "[BECAUSE:" in prompt
    assert "[EVIDENCE:" in prompt


# ---------------------------------------------------------------------------
# Evidence staleness
# ---------------------------------------------------------------------------

def test_fresh_evidence_not_stale() -> None:
    ev = Evidence(
        source_id="gl-001",
        source_type="gl_balance",
        retrieved_at=datetime.now(tz=timezone.utc),
        ttl_seconds=TTL_GL_BALANCE,
        payload={"balance": "10000.00"},
    )
    assert not ev.is_stale()
    assert ev.max_confidence() == "high"


def test_stale_evidence_max_confidence_medium() -> None:
    from datetime import timedelta
    old_time = datetime.now(tz=timezone.utc) - timedelta(seconds=TTL_GL_BALANCE + 1)
    ev = Evidence(
        source_id="gl-002",
        source_type="gl_balance",
        retrieved_at=old_time,
        ttl_seconds=TTL_GL_BALANCE,
        payload={"balance": "10000.00"},
    )
    assert ev.is_stale()
    assert ev.max_confidence() == "medium"


# ---------------------------------------------------------------------------
# ContextAssembler
# ---------------------------------------------------------------------------

def test_build_messages_includes_evidence_block() -> None:
    ev = Evidence(
        source_id="gl-003",
        source_type="gl_balance",
        retrieved_at=datetime.now(tz=timezone.utc),
        ttl_seconds=TTL_GL_BALANCE,
        payload={"balance": "5000.00"},
    )
    with patch.dict("os.environ", {
        "ANTHROPIC_API_KEY": "test",
        "BLACKLINE_API_KEY": "test",
        "TEMPORAL_ADDRESS": "localhost:7233",
        "NEO4J_URI": "bolt://localhost:7687",
        "GRAPH_TENANT_ID": "t",
        "GRAPH_CLIENT_ID": "c",
        "GRAPH_CLIENT_SECRET": "s",
        "ERP_GL_BASE_URL": "http://erp",
        "ERP_API_KEY": "key",
        "DATABASE_URL": "postgresql://x",
    }):
        from harness.config.schema import HarnessConfig
        config = HarnessConfig()

    assembler = ContextAssembler(config)
    messages = assembler.build_messages("What is the balance?", {"gl-003": ev})
    # Should have: live data exchange + user message
    assert any("[LIVE DATA]" in str(m.get("content", "")) for m in messages)
    user_msgs = [m for m in messages if m["role"] == "user" and "What is the balance?" in m["content"]]
    assert len(user_msgs) == 1


def test_system_prompt_contains_required_sections() -> None:
    assert "ATLAS-RECON" in ATLAS_RECON_SYSTEM_PROMPT
    assert "[BECAUSE:" in ATLAS_RECON_SYSTEM_PROMPT
    assert "[EVIDENCE:" in ATLAS_RECON_SYSTEM_PROMPT
    assert "[CONFIDENCE:" in ATLAS_RECON_SYSTEM_PROMPT
    assert "HITL REQUIRED" in ATLAS_RECON_SYSTEM_PROMPT
    assert "5,000" in ATLAS_RECON_SYSTEM_PROMPT
