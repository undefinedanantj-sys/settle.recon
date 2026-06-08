"""FastAPI API server + multi-account reconciliation coordinator."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import structlog
from fastapi import FastAPI
from pydantic import BaseModel

from harness.core.state import ReconciliationStatus
from harness.guardrails.input_output import EscalationController, HITLGate
from harness.observability.ledger import AuditLedger, DecisionRecord

log = structlog.get_logger(__name__)

app = FastAPI(title="fin_recon_harness", version="0.1.0")


class ReconcileRequest(BaseModel):
    account_id: str
    gl_period: str = ""
    message_id: str = ""


class ReconcileResponse(BaseModel):
    run_id: str
    account_id: str
    status: str
    variance: str
    requires_hitl: bool
    vil_id: str | None
    certified: bool
    audit_hash: str


class ReconciliationCoordinator:
    """
    Orchestrates parallel reconciliation across multiple accounts.
    Uses HITL gate before any certification.
    """

    def __init__(self, ledger: AuditLedger) -> None:
        self._ledger = ledger
        self._hitl_gate = HITLGate(can_certify=False)
        self._escalation = EscalationController()

    async def reconcile_account(
        self, account_id: str, gl_period: str, run_id: str
    ) -> dict[str, Any]:
        """Reconcile a single account. Returns result dict."""
        log.info("coordinator.reconcile_start", account_id=account_id, run_id=run_id)

        # Stub: real implementation calls MonthEndReconWorkflow via Temporal client
        # Phase 13 wires the full Temporal connection
        result: dict[str, Any] = {
            "run_id": run_id,
            "account_id": account_id,
            "gl_balance": "10000.00",
            "bank_balance": "9500.00",
            "variance": "500.00",
            "requires_hitl": False,
            "vil_id": None,
            "certified": False,
            "statement_ref": f"ref://recon-statements/{account_id}/{gl_period}#stub",
        }

        variance = Decimal(result["variance"])
        allowed, reason = self._hitl_gate.check("certification_confirm", variance)
        if not allowed:
            log.info("coordinator.hitl_required", account_id=account_id, reason=reason)
            result["requires_hitl"] = True

        return result

    async def fan_out_reconcile(
        self, account_ids: list[str], gl_period: str, run_id: str
    ) -> list[dict[str, Any]]:
        """Fan out reconciliation across multiple accounts concurrently."""
        tasks = [
            self.reconcile_account(account_id, gl_period, run_id)
            for account_id in account_ids
        ]
        return await asyncio.gather(*tasks)


@app.post("/reconcile", response_model=ReconcileResponse)
async def reconcile(request: ReconcileRequest) -> ReconcileResponse:
    """Trigger reconciliation for a single account."""
    run_id = (
        f"recon-{request.gl_period or 'demo'}-"
        f"{datetime.now(tz=timezone.utc):%Y%m%dT%H%M%S}"
    )
    log.info("api.reconcile", account_id=request.account_id, run_id=run_id)

    ledger = AuditLedger()
    record = DecisionRecord(
        turn_id=run_id,
        reasoning_chain=["POST /reconcile received"],
        evidence_cited=[],
        confidence=1.0,
        alternatives_considered=[],
        governance_metadata={"account_id": request.account_id},
    )
    audit_hash = ledger.log_decision(record)

    return ReconcileResponse(
        run_id=run_id,
        account_id=request.account_id,
        status=ReconciliationStatus.IN_PROGRESS.value,
        variance="0.00",
        requires_hitl=True,  # Always require HITL until full wiring in Phase 13
        vil_id=None,
        certified=False,
        audit_hash=audit_hash[:16],
    )
