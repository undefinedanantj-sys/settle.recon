"""FastAPI API server + multi-account reconciliation coordinator."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from harness.core.state import ReconciliationStatus
from harness.guardrails.input_output import EscalationController, HITLGate
from harness.observability.ledger import AuditLedger, DecisionRecord

log = structlog.get_logger(__name__)

_STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="fin_recon_harness", version="0.1.0")

# Allow browser fetches from any local dev origin (UI is served from same origin in prod)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8000", "http://127.0.0.1:8000"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

# Serve static assets (JS/CSS) from /static/
if _STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")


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


class PushJERequest(BaseModel):
    """Journal-entry export payload from the Settle Reconciliation UI."""
    account_id: str
    period: str
    entries: list[dict[str, Any]]
    message_id: str = ""


class PushJEResponse(BaseModel):
    job_id: str
    status: str          # "queued" | "hitl_required" | "rejected"
    hitl_required: bool
    audit_hash: str
    message: str


class LockPeriodRequest(BaseModel):
    period: str
    account_ids: list[str]


class LockPeriodResponse(BaseModel):
    period: str
    locked: bool
    hitl_required: bool
    audit_hash: str


@app.get("/")
async def serve_ui() -> FileResponse:
    """Serve the Settle Reconciliation single-page UI."""
    index = _STATIC_DIR / "index.html"
    return FileResponse(str(index), media_type="text/html")


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": "0.1.0"}


@app.post("/api/push-je", response_model=PushJEResponse)
async def push_journal_entry(request: PushJERequest) -> PushJEResponse:
    """
    Receive journal-entry export from UI (pushJE action).
    Always requires HITL — journal_entry_post is a hard trigger.
    """
    job_id = f"je-{request.period}-{datetime.now(tz=timezone.utc):%Y%m%dT%H%M%S}"
    log.info("api.push_je", account_id=request.account_id, job_id=job_id)

    ledger = AuditLedger()
    record = DecisionRecord(
        turn_id=job_id,
        reasoning_chain=["POST /api/push-je received", "HITL gate: journal_entry_post"],
        evidence_cited=[],
        confidence=1.0,
        alternatives_considered=[],
        governance_metadata={
            "account_id": request.account_id,
            "period": request.period,
            "entry_count": len(request.entries),
        },
    )
    audit_hash = ledger.log_decision(record)

    # journal_entry_post is always a HITL trigger — cannot be auto-executed
    return PushJEResponse(
        job_id=job_id,
        status="hitl_required",
        hitl_required=True,
        audit_hash=audit_hash[:16],
        message="Journal entry queued for human review. A senior accountant will approve.",
    )


@app.post("/api/lock-period", response_model=LockPeriodResponse)
async def lock_period(request: LockPeriodRequest) -> LockPeriodResponse:
    """
    Lock a reconciliation period (lockPeriod UI action).
    certification_confirm is a hard HITL trigger.
    """
    job_id = f"lock-{request.period}-{datetime.now(tz=timezone.utc):%Y%m%dT%H%M%S}"
    log.info("api.lock_period", period=request.period, accounts=len(request.account_ids))

    ledger = AuditLedger()
    record = DecisionRecord(
        turn_id=job_id,
        reasoning_chain=["POST /api/lock-period received", "HITL gate: certification_confirm"],
        evidence_cited=[],
        confidence=1.0,
        alternatives_considered=[],
        governance_metadata={"period": request.period, "account_ids": request.account_ids},
    )
    audit_hash = ledger.log_decision(record)

    return LockPeriodResponse(
        period=request.period,
        locked=False,          # Not locked until HITL approves
        hitl_required=True,
        audit_hash=audit_hash[:16],
    )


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
