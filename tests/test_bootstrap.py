"""Tests for the bootstrap module acceptance criteria."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from harness.context.snapshot import (
    DomainProfile,
    bootstrap,
    second_working_day_after_month_end,
)


# ---------------------------------------------------------------------------
# Business-day guard
# ---------------------------------------------------------------------------


def test_second_working_day_returns_false_on_wrong_day() -> None:
    # Jan 1 2024 is a Monday; 2nd working day after Dec 2023 month-end
    # would be Jan 2. Jan 4 is the 3rd working day and should return False.
    is_day, period = second_working_day_after_month_end(date(2024, 1, 4), "UK")
    assert not is_day
    assert period == "2023-12"


def test_second_working_day_returns_true_on_correct_day() -> None:
    # Jan 1 = UK bank holiday; Jan 2 = 1st working day; Jan 3 = 2nd working day
    is_day, period = second_working_day_after_month_end(date(2024, 1, 3), "UK")
    # Jan 1 = bank holiday; Jan 2 = 1st working day; Jan 3 = 2nd working day
    assert is_day
    assert period == "2023-12"


# ---------------------------------------------------------------------------
# DomainProfile
# ---------------------------------------------------------------------------


def test_domain_profile_loads_and_hashes(tmp_path: Path) -> None:
    yaml_content = """
name: TestProfile
version: "1.0.0"
authority_tiers:
  bank_direct: tier_1
  ocr_scan: tier_3
recency_half_life_days: 90
abstention_confidence_threshold: 0.85
materiality_threshold_usd: 5000.0
named_controls:
  - feed_completeness
  - fx_accuracy
  - ar_matching_threshold
  - tax_review_gate
  - equity_data_access_logging
  - unmatched_item_sla
  - structured_memo_standard
  - duplicate_posting_check
  - variance_materiality_gate
  - reconciliation_platform_upload
hitl_triggers:
  - action: certification_confirm
    reason: Financial close
entity_country: UK
per_item_budget_ceiling_usd: 800.0
min_tier_for_certification: tier_1
"""
    profile_file = tmp_path / "profile.yaml"
    profile_file.write_text(yaml_content)
    profile = DomainProfile.load(profile_file)
    assert profile.profile_hash != ""
    assert len(profile.profile_hash) == 16
    assert len(profile.named_controls) == 10
    assert profile.abstention_confidence_threshold == 0.85


# ---------------------------------------------------------------------------
# Bootstrap hard-fail cases
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_bootstrap_exits_on_wrong_day(tmp_path: Path) -> None:
    """bootstrap() raises SystemExit when not the 2nd working day."""
    with patch.dict(
        "os.environ",
        {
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
        },
    ):
        from harness.config.schema import HarnessConfig

        cfg = HarnessConfig()

    profile_path = tmp_path / "profile.yaml"
    profile_path.write_text(
        "name: T\nversion: '1.0'\nauthority_tiers: {}\n"
        "named_controls: [a,b,c,d,e,f,g,h,i,j]\nhitl_triggers: []\n"
    )
    with pytest.raises(SystemExit, match="idempotency guard"):
        # Use a date that is definitely not the 2nd working day
        await bootstrap(cfg, profile_path=profile_path, today=date(2024, 6, 15))


@pytest.mark.asyncio
async def test_bootstrap_exits_when_erp_down(tmp_path: Path) -> None:
    """bootstrap() raises SystemExit when ERP GL is unreachable."""
    with patch.dict(
        "os.environ",
        {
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
        },
    ):
        from harness.config.schema import HarnessConfig

        cfg = HarnessConfig()

    # Jan 3 2024 is the 2nd working day after Dec 2023 month-end (UK)
    target_day = date(2024, 1, 3)

    profile_path = tmp_path / "profile.yaml"
    profile_path.write_text(
        "name: T\nversion: '1.0'\nauthority_tiers: {}\n"
        "named_controls: [a,b,c,d,e,f,g,h,i,j]\nhitl_triggers: []\n"
        "entity_country: UK\n"
    )

    with (
        patch("harness.context.snapshot.probe_mailbox", new=AsyncMock(return_value=(True, [], []))),
        patch("harness.context.snapshot.probe_erp_gl", new=AsyncMock(return_value=False)),
        patch("harness.context.snapshot.probe_blackline", new=AsyncMock(return_value=True)),
        patch("harness.context.snapshot.probe_folder", new=AsyncMock(return_value=True)),
        pytest.raises(SystemExit, match="ERP GL.*unreachable"),
    ):
        await bootstrap(cfg, profile_path=profile_path, today=target_day)
