"""Agentic reconciliation orchestrator — 8-phase remediation pipeline."""
from __future__ import annotations

import re
from enum import Enum
from typing import Any

import structlog
from pydantic import BaseModel

from harness.config.schema import HarnessConfig
from harness.observability.ledger import AuditLedger, DecisionRecord
from harness.prompt.assembler import ContextAssembler, Evidence, PromptContext

log = structlog.get_logger(__name__)

EVIDENCE_SOURCE_PATTERN = r'\[EVIDENCE:\s*([^\]]+)\]'


class ExecutionMode(str, Enum):
    FREE_FORM = "free_form"
    DRAFT_VERIFY = "draft_verify"
    STAGED_FLOW = "staged_flow"


class VILRecord(BaseModel):
    variance_id: str
    gl_balance: str       # Decimal stored as string
    bank_balance: str
    explanation: str      # Must include [BECAUSE/EVIDENCE/CONFIDENCE]
    audit_trail: list[str] = []
    sox_control_ids: list[str] = []


class EvidenceValidator:
    """Validates that every [EVIDENCE: source_id] in a response resolves to a real Evidence object."""

    def validate_sources(
        self, response_text: str, evidence_cache: dict[str, Evidence]
    ) -> tuple[bool, list[str]]:
        matches = re.findall(EVIDENCE_SOURCE_PATTERN, response_text)
        hallucinated = [
            src.strip()
            for src in matches
            if src.strip() != "DATA_MISSING" and src.strip() not in evidence_cache
        ]
        return len(hallucinated) == 0, hallucinated


class ReconciliationAgent:
    """
    Agentic execution engine for month-end reconciliation.
    Enforces structured output and the 8-phase remediation pipeline.
    """

    MAX_RETRIES: int = 3

    def __init__(self, config: HarnessConfig, ledger: AuditLedger) -> None:
        self._config = config
        self._assembler = ContextAssembler(config)
        self._evidence_validator = EvidenceValidator()
        self._ledger = ledger

    async def run_reconciliation_step(
        self,
        prompt_context: PromptContext,
        user_message: str,
        step_id: str,
    ) -> str:
        """
        Execute one reconciliation reasoning step.
        Validates output format + evidence source resolution.
        Emits DecisionRecord to observability ledger.
        """
        for attempt in range(1, self.MAX_RETRIES + 1):
            response_text = self._assembler.call_with_validation(
                prompt_context, user_message
            )

            valid, hallucinated = self._evidence_validator.validate_sources(
                response_text, prompt_context.evidence_cache
            )

            if valid:
                record = DecisionRecord(
                    turn_id=step_id,
                    reasoning_chain=[response_text[:500]],
                    evidence_cited=list(prompt_context.evidence_cache.keys()),
                    confidence=self._extract_confidence(response_text),
                    alternatives_considered=[],
                    governance_metadata={"step_id": step_id, "attempt": attempt},
                )
                self._ledger.log_decision(record)
                log.info(
                    "orchestrator.step_complete",
                    step_id=step_id,
                    attempt=attempt,
                    evidence_count=len(prompt_context.evidence_cache),
                )
                return response_text

            log.warning(
                "orchestrator.hallucinated_sources",
                step_id=step_id,
                attempt=attempt,
                hallucinated=hallucinated,
            )
            if attempt < self.MAX_RETRIES:
                user_message = (
                    f"Your response cited source IDs that do not exist: {hallucinated}. "
                    "Only cite source_ids from the [LIVE DATA] block provided to you. "
                    "Restate your answer using only the available evidence."
                )

        raise ValueError(
            f"Agent produced hallucinated source IDs after {self.MAX_RETRIES} attempts: "
            f"{hallucinated}"
        )

    @staticmethod
    def _extract_confidence(text: str) -> float:
        """Parse [CONFIDENCE: high|medium|low] tag from response text."""
        m = re.search(r'\[CONFIDENCE:\s*(high|medium|low)\]', text, re.IGNORECASE)
        if not m:
            return 0.5
        return {"high": 0.9, "medium": 0.6, "low": 0.3}.get(m.group(1).lower(), 0.5)
