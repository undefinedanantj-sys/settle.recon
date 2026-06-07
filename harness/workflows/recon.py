"""
Durable month-end reconciliation pipeline using Temporal.
Stages: extract → download → compute_variance → investigate → certify
Checkpointed after every stage side-effect.
Idempotency keys: SHA-256(run_id + stage + tool + canonical-json-args).
Large results offloaded to MinIO as ref://bucket/key#sha256.
"""
from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

import structlog
from temporalio import activity, workflow
from temporalio.common import RetryPolicy

log = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Idempotency key helper
# ---------------------------------------------------------------------------

def make_idempotency_key(
    run_id: str, stage: str, tool: str, args: dict
) -> str:
    """SHA-256 of (run_id, stage, tool, canonical-json-args)."""
    canonical = json.dumps(
        {"run_id": run_id, "stage": stage, "tool": tool, "args": args},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Large-result offload reference
# ---------------------------------------------------------------------------

@dataclass
class S3Ref:
    """Pointer to a large result stored in MinIO/S3. Kept in checkpoint state."""
    bucket: str
    key: str
    sha256: str

    def to_uri(self) -> str:
        return f"ref://{self.bucket}/{self.key}#{self.sha256}"

    @classmethod
    def from_uri(cls, uri: str) -> "S3Ref":
        # ref://bucket/key#sha256
        body = uri.removeprefix("ref://")
        key_part, sha = body.rsplit("#", 1)
        bucket, key = key_part.split("/", 1)
        return cls(bucket=bucket, key=key, sha256=sha)


# ---------------------------------------------------------------------------
# Activity input/output types
# ---------------------------------------------------------------------------

@dataclass
class ExtractGLInput:
    run_id: str
    account_id: str
    gl_period: str
    erp_gl_base_url: str

@dataclass
class ExtractGLOutput:
    account_id: str
    gl_balance: str          # Decimal as string — Temporal serialises via JSON
    gl_period: str
    source_ref: str          # S3Ref URI if large; raw value if small

@dataclass
class DownloadStatementInput:
    run_id: str
    account_id: str
    gl_period: str
    message_id: str

@dataclass
class DownloadStatementOutput:
    account_id: str
    bank_balance: str        # Decimal as string
    statement_ref: str       # S3Ref URI to raw statement bytes

@dataclass
class ComputeVarianceInput:
    run_id: str
    account_id: str
    gl_balance: str
    bank_balance: str

@dataclass
class ComputeVarianceOutput:
    variance: str            # Decimal as string
    requires_investigation: bool
    requires_hitl: bool      # True when abs(variance) > materiality_threshold

@dataclass
class InvestigateInput:
    run_id: str
    account_id: str
    variance: str
    gl_balance: str
    bank_balance: str

@dataclass
class InvestigateOutput:
    vil_id: str
    reason_code: str
    first_pass_analysis: str
    confidence: float

@dataclass
class CertifyInput:
    run_id: str
    account_id: str
    gl_period: str

@dataclass
class CertifyOutput:
    certified: bool
    blackline_upload_ref: str

# ---------------------------------------------------------------------------
# Activities (non-deterministic work — safe to retry)
# ---------------------------------------------------------------------------

MATERIALITY_THRESHOLD = Decimal("5000.00")

_RETRY_POLICY = RetryPolicy(
    initial_interval=timedelta(seconds=1),
    maximum_interval=timedelta(seconds=60),
    maximum_attempts=5,
    backoff_coefficient=2.0,
)

@activity.defn
async def extract_gl_balance(inp: ExtractGLInput) -> ExtractGLOutput:
    """Extract GL closing balance from ERP for the given period."""
    idempotency_key = make_idempotency_key(
        inp.run_id, "extract", "extract_gl_balance", {"account": inp.account_id, "period": inp.gl_period}
    )
    log.info("activity.extract_gl.start", account_id=inp.account_id, idempotency_key=idempotency_key)
    # ERP call — real implementation hits inp.erp_gl_base_url
    # Returning stub value; Phase 7 (tools) wires the real connector
    return ExtractGLOutput(
        account_id=inp.account_id,
        gl_balance="10000.00",  # stub
        gl_period=inp.gl_period,
        source_ref=f"erp:gl:{inp.account_id}:{inp.gl_period}",
    )


@activity.defn
async def download_bank_statement(inp: DownloadStatementInput) -> DownloadStatementOutput:
    """Download and parse bank statement from O365 mailbox attachment."""
    idempotency_key = make_idempotency_key(
        inp.run_id, "download", "download_bank_statement", {"account": inp.account_id, "msg": inp.message_id}
    )
    log.info("activity.download_statement.start", account_id=inp.account_id, idempotency_key=idempotency_key)
    # Real implementation: call Microsoft Graph attachment endpoint
    # Stub value; Phase 7 wires the real connector
    return DownloadStatementOutput(
        account_id=inp.account_id,
        bank_balance="9500.00",  # stub
        statement_ref=f"ref://recon-statements/{inp.account_id}/{inp.gl_period}#stub",
    )


@activity.defn
async def compute_variance(inp: ComputeVarianceInput) -> ComputeVarianceOutput:
    """Compute variance between GL and bank balances. Decimal arithmetic only."""
    gl = Decimal(inp.gl_balance)
    bank = Decimal(inp.bank_balance)
    variance = gl - bank

    requires_hitl = abs(variance) > MATERIALITY_THRESHOLD
    log.info(
        "activity.compute_variance",
        account_id=inp.account_id,
        requires_hitl=requires_hitl,
        nonzero=variance != 0,
    )
    return ComputeVarianceOutput(
        variance=str(variance),
        requires_investigation=variance != 0,
        requires_hitl=requires_hitl,
    )


@activity.defn
async def investigate_variance(inp: InvestigateInput) -> InvestigateOutput:
    """First-pass automated variance analysis (LLM-backed in Phase 8)."""
    variance = Decimal(inp.variance)
    reason = "TIMING_DIFF" if abs(variance) < Decimal("1000") else "MATERIAL_DIFF"
    return InvestigateOutput(
        vil_id=make_idempotency_key(inp.run_id, "vil", "create_vil", {"account": inp.account_id}),
        reason_code=reason,
        first_pass_analysis=f"Variance of {inp.variance} detected. Automated analysis: {reason}.",
        confidence=0.75 if abs(variance) < Decimal("1000") else 0.5,
    )


@activity.defn
async def certify_account(inp: CertifyInput) -> CertifyOutput:
    """Upload certification to BlackLine. Only called after all control gates pass."""
    idempotency_key = make_idempotency_key(
        inp.run_id, "certify", "upload_blackline", {"account": inp.account_id, "period": inp.gl_period}
    )
    log.info("activity.certify.start", account_id=inp.account_id, idempotency_key=idempotency_key)
    # Real BlackLine upload in Phase 7; stub here
    return CertifyOutput(
        certified=True,
        blackline_upload_ref=f"blackline:cert:{inp.account_id}:{inp.gl_period}",
    )


# ---------------------------------------------------------------------------
# Workflow definition
# ---------------------------------------------------------------------------

@workflow.defn
class MonthEndReconWorkflow:
    """
    Durable month-end reconciliation workflow.
    State is checkpointed by Temporal after each activity.
    Resume: same workflow_id → Temporal replays history, skips completed activities.
    """

    @workflow.run
    async def run(
        self,
        run_id: str,
        account_id: str,
        gl_period: str,
        erp_gl_base_url: str,
        message_id: str,
    ) -> dict:
        # Stage 1: Extract GL balance
        gl_result = await workflow.execute_activity(
            extract_gl_balance,
            ExtractGLInput(
                run_id=run_id,
                account_id=account_id,
                gl_period=gl_period,
                erp_gl_base_url=erp_gl_base_url,
            ),
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=_RETRY_POLICY,
        )

        # Stage 2: Download bank statement
        stmt_result = await workflow.execute_activity(
            download_bank_statement,
            DownloadStatementInput(
                run_id=run_id,
                account_id=account_id,
                gl_period=gl_period,
                message_id=message_id,
            ),
            start_to_close_timeout=timedelta(seconds=60),
            retry_policy=_RETRY_POLICY,
        )

        # Stage 3: Compute variance
        variance_result = await workflow.execute_activity(
            compute_variance,
            ComputeVarianceInput(
                run_id=run_id,
                account_id=account_id,
                gl_balance=gl_result.gl_balance,
                bank_balance=stmt_result.bank_balance,
            ),
            start_to_close_timeout=timedelta(seconds=10),
            retry_policy=_RETRY_POLICY,
        )

        # Stage 4: Investigate variance (if non-zero)
        vil_result = None
        if variance_result.requires_investigation:
            vil_result = await workflow.execute_activity(
                investigate_variance,
                InvestigateInput(
                    run_id=run_id,
                    account_id=account_id,
                    variance=variance_result.variance,
                    gl_balance=gl_result.gl_balance,
                    bank_balance=stmt_result.bank_balance,
                ),
                start_to_close_timeout=timedelta(seconds=120),
                retry_policy=_RETRY_POLICY,
            )

        # Stage 5: Certify (only if no HITL required and no unresolved VILs)
        cert_result = None
        if not variance_result.requires_hitl and not variance_result.requires_investigation:
            cert_result = await workflow.execute_activity(
                certify_account,
                CertifyInput(run_id=run_id, account_id=account_id, gl_period=gl_period),
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=_RETRY_POLICY,
            )

        return {
            "run_id": run_id,
            "account_id": account_id,
            "gl_balance": gl_result.gl_balance,
            "bank_balance": stmt_result.bank_balance,
            "variance": variance_result.variance,
            "requires_hitl": variance_result.requires_hitl,
            "vil_id": vil_result.vil_id if vil_result else None,
            "certified": cert_result.certified if cert_result else False,
            "statement_ref": stmt_result.statement_ref,
        }
