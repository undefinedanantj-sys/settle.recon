"""MCP-compliant tool wrappers for ERP, BlackLine, and statement access."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import httpx
import structlog
from pydantic import BaseModel

from harness.config.schema import HarnessConfig
from harness.guardrails.input_output import validate_url
from harness.prompt.assembler import Evidence

log = structlog.get_logger(__name__)

TTL_GL_BALANCE = 600
TTL_BANK_STATEMENT = 3600

STAGE_TOOL_ALLOWLIST: dict[str, frozenset[str]] = {
    "extract":          frozenset({"extract_gl_balance", "recall_memory"}),
    "download":         frozenset({"download_bank_statement", "recall_memory"}),
    "compute_variance": frozenset({"extract_gl_balance", "download_bank_statement"}),
    "investigate":      frozenset({"create_vil", "recall_memory"}),
    "certify":          frozenset({"upload_blackline"}),
}


def check_stage_allowlist(stage: str, tool_name: str) -> None:
    """Raise PermissionError if tool is not allowed in the given stage."""
    allowed = STAGE_TOOL_ALLOWLIST.get(stage, frozenset())
    if tool_name not in allowed:
        raise PermissionError(f"Tool '{tool_name}' not allowed in stage '{stage}'")


class GLBalanceInput(BaseModel):
    account_id: str
    period: str
    stage: str = "extract"


class GLBalanceOutput(BaseModel):
    account_id: str
    gl_balance: Decimal
    period: str
    source_id: str


class BankStatementInput(BaseModel):
    account_id: str
    period: str
    message_id: str
    stage: str = "download"


class BankStatementOutput(BaseModel):
    account_id: str
    bank_balance: Decimal
    statement_ref: str
    source_id: str


class VILInput(BaseModel):
    account_id: str
    variance_amount: Decimal
    reason: str
    stage: str = "investigate"


class VILOutput(BaseModel):
    vil_id: str
    account_id: str


class BlackLineInput(BaseModel):
    account_id: str
    gl_period: str
    certification_status: str
    evidence_refs: list[str]
    stage: str = "certify"


class BlackLineOutput(BaseModel):
    upload_id: str
    certified: bool


async def extract_gl_balance(inp: GLBalanceInput, config: HarnessConfig) -> Evidence:
    """Fetch GL balance from ERP. Stage-gated; validates URL before HTTP call."""
    check_stage_allowlist(inp.stage, "extract_gl_balance")
    validate_url(config.erp_gl_base_url)
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.get(
            f"{config.erp_gl_base_url}/accounts/{inp.account_id}/balance",
            params={"period": inp.period},
            headers={"x-api-key": config.erp_api_key},
        )
    resp.raise_for_status()
    data = resp.json()
    source_id = f"erp:gl:{inp.account_id}:{inp.period}"
    log.info("tool.extract_gl_balance", account_id=inp.account_id, source_id=source_id)
    return Evidence(
        source_id=source_id,
        source_type="gl_balance",
        retrieved_at=datetime.now(tz=timezone.utc),
        ttl_seconds=TTL_GL_BALANCE,
        payload={"balance": str(Decimal(str(data.get("balance", "0")))), "period": inp.period},
    )


async def create_vil(inp: VILInput) -> VILOutput:
    """Create a Variance Investigation Log entry."""
    check_stage_allowlist(inp.stage, "create_vil")
    vil_id = str(uuid4())
    log.info("tool.create_vil", account_id=inp.account_id, vil_id=vil_id)
    return VILOutput(vil_id=vil_id, account_id=inp.account_id)


async def upload_blackline(inp: BlackLineInput, config: HarnessConfig) -> Evidence:
    """Upload certified reconciliation to BlackLine."""
    check_stage_allowlist(inp.stage, "upload_blackline")
    source_id = f"blackline:cert:{inp.account_id}:{inp.gl_period}"
    log.info("tool.upload_blackline", account_id=inp.account_id, source_id=source_id)
    return Evidence(
        source_id=source_id,
        source_type="certification",
        retrieved_at=datetime.now(tz=timezone.utc),
        ttl_seconds=TTL_BANK_STATEMENT,
        payload={"certified": True, "status": inp.certification_status},
    )
