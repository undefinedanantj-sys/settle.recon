"""Tests for Phase 7 — MCP tool wrappers with stage allowlists."""
from __future__ import annotations

from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from harness.tools.erp_connector import (
    GLBalanceInput,
    VILInput,
    check_stage_allowlist,
    extract_gl_balance,
)


def test_stage_allowlist_blocks_upload_in_extract_stage():
    with pytest.raises(PermissionError, match="not allowed in stage"):
        check_stage_allowlist("extract", "upload_blackline")


def test_stage_allowlist_allows_correct_tool():
    # Should not raise
    check_stage_allowlist("extract", "extract_gl_balance")
    check_stage_allowlist("investigate", "create_vil")
    check_stage_allowlist("certify", "upload_blackline")


@pytest.mark.asyncio
async def test_ssrf_guard_called_in_extract_gl():
    """validate_url must be called before any HTTP request."""
    inp = GLBalanceInput(account_id="ACC-001", period="2024-01", stage="extract")

    config = MagicMock()
    config.erp_gl_base_url = "https://graph.microsoft.com/gl"
    config.erp_api_key = "test-key"

    mock_response = MagicMock()
    mock_response.json.return_value = {"balance": "10000.00"}
    mock_response.raise_for_status = MagicMock()

    with patch("harness.tools.erp_connector.validate_url") as mock_validate, \
         patch("httpx.AsyncClient") as mock_client_cls:

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client_cls.return_value.__aexit__ = AsyncMock(return_value=None)

        evidence = await extract_gl_balance(inp, config)

        mock_validate.assert_called_once_with(config.erp_gl_base_url)
        assert evidence.source_id == "erp:gl:ACC-001:2024-01"
        assert evidence.source_type == "gl_balance"
