"""Security guardrails, HITL gate, PII scrubbing, and input validation."""
from __future__ import annotations

import re
from decimal import Decimal
from enum import Enum
from typing import Any
from urllib.parse import urlparse

import structlog
from pydantic import BaseModel, field_validator

log = structlog.get_logger(__name__)

ALLOWED_DOMAINS: frozenset[str] = frozenset({"graph.microsoft.com", "api.blackline.net"})
MATERIALITY_THRESHOLD = Decimal("5000.00")


class EscalationTier(str, Enum):
    AUTO_CERTIFY = "auto_certify"
    TEAM_MEMBER = "team_member"
    SENIOR_ACCOUNTANT = "senior_accountant"
    BLOCKED = "blocked"


class ReconciliationResult(BaseModel):
    account_id: str
    gl_balance: Decimal
    bank_balance: Decimal
    variance: Decimal
    vil_reason: str = ""
    confidence_score: float

    @field_validator("variance", mode="before")
    @classmethod
    def validate_variance_math(cls, v: Any, info: Any) -> Decimal:
        # F1: Numerical integrity — variance must equal gl_balance - bank_balance
        data = info.data
        if "gl_balance" in data and "bank_balance" in data:
            expected = Decimal(str(data["gl_balance"])) - Decimal(str(data["bank_balance"]))
            v_decimal = Decimal(str(v))
            if v_decimal != expected:
                raise ValueError(
                    f"Numerical confabulation: variance {v_decimal} != "
                    f"gl {data['gl_balance']} - bank {data['bank_balance']} = {expected}"
                )
        return Decimal(str(v))


class EscalationController:
    """Routes reconciliation results to appropriate human approval tier."""

    def evaluate(self, result: ReconciliationResult) -> EscalationTier:
        if abs(result.variance) > MATERIALITY_THRESHOLD:
            log.info("escalation.senior_accountant", account_id=result.account_id)
            return EscalationTier.SENIOR_ACCOUNTANT
        if result.confidence_score < 0.85:
            log.info("escalation.team_member", account_id=result.account_id)
            return EscalationTier.TEAM_MEMBER
        return EscalationTier.AUTO_CERTIFY


HITL_ACTIONS: frozenset[str] = frozenset({
    "certification_confirm",
    "journal_entry_post",
    "fx_rate_override",
    "equity_account_access",
    "variance_above_materiality",
})


class HITLGate:
    """Blocks any write action that requires human approval."""

    def __init__(self, can_certify: bool = False) -> None:
        self._can_certify = can_certify

    def check(self, action: str, variance: Decimal | None = None) -> tuple[bool, str]:
        """Returns (allowed, reason). allowed=False means HITL required."""
        if action in HITL_ACTIONS:
            log.warning("hitl_gate.blocked", action=action)
            return False, f"HITL required for action: {action}"
        if variance is not None and abs(variance) > MATERIALITY_THRESHOLD:
            log.warning("hitl_gate.variance_blocked", nonzero=True)
            return False, f"Variance exceeds materiality threshold ${MATERIALITY_THRESHOLD}"
        if not self._can_certify and action in {"upload_blackline", "certify_account"}:
            return False, "can_certify=False on ReconcilerContext"
        return True, "ok"


def validate_url(url: str) -> None:
    """SSRF guard — only allow known safe domains."""
    parsed = urlparse(url)
    if parsed.hostname not in ALLOWED_DOMAINS:
        raise PermissionError(f"SSRF blocked: domain '{parsed.hostname}' not in allowlist")


def scrub_pii(text: str) -> str:
    """
    Basic PII scrubbing for log lines.
    Production: replace with Presidio analyzer pipeline.
    """
    # Mask IBANs, account numbers (simplified)
    text = re.sub(r"\b[A-Z]{2}\d{2}[A-Z0-9]{4}\d{7,19}\b", "[IBAN_REDACTED]", text)
    text = re.sub(r"\b\d{8,20}\b", "[ACCT_REDACTED]", text)
    return text
