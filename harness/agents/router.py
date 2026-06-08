"""Cost-optimized LLM routing with intent classification and token budget enforcement."""
from __future__ import annotations

from decimal import Decimal
from enum import Enum

import structlog

from harness.config.schema import HarnessConfig

log = structlog.get_logger(__name__)

BUDGET_PER_ACCOUNT_USD = Decimal("50.00")


class ReconIntent(str, Enum):
    GL_MATCH = "GL_MATCH"
    VIL_ANALYSIS = "VIL_ANALYSIS"
    AUDIT_LOG_QUERY = "AUDIT_LOG_QUERY"
    UNKNOWN = "UNKNOWN"


# Routing table: intent → model
INTENT_MODEL_MAP: dict[ReconIntent, str] = {
    ReconIntent.GL_MATCH: "claude-haiku-4-5",         # cheap — deterministic match
    ReconIntent.VIL_ANALYSIS: "claude-sonnet-4-6",    # expensive — complex reasoning
    ReconIntent.AUDIT_LOG_QUERY: "claude-haiku-4-5",  # cheap — structured lookup
    ReconIntent.UNKNOWN: "claude-sonnet-4-6",          # fallback to capable model
}

CONFIDENCE_THRESHOLD: float = 0.85


class BudgetExceededException(Exception):
    pass


class IntentRouter:
    """
    Classifies reconciliation intent and routes to the appropriate model tier.
    Enforces per-account token budget cap.
    """

    def __init__(self, config: HarnessConfig) -> None:
        self._config = config
        # In-memory cost tracker; Redis-backed in production
        self._account_costs: dict[str, Decimal] = {}

    def classify_intent(self, query: str) -> tuple[ReconIntent, float]:
        """
        Lightweight keyword-based intent classification.
        Production: replace with FastText model trained on reconciliation intents.
        """
        query_lower = query.lower()
        if any(k in query_lower for k in ("match", "balance", "equal", "gl", "bank")):
            return ReconIntent.GL_MATCH, 0.90
        if any(k in query_lower for k in ("variance", "investigate", "vil", "difference")):
            return ReconIntent.VIL_ANALYSIS, 0.88
        if any(k in query_lower for k in ("audit", "log", "trail", "history")):
            return ReconIntent.AUDIT_LOG_QUERY, 0.91
        return ReconIntent.UNKNOWN, 0.40

    def get_model_for_query(self, query: str, account_id: str) -> str:
        """Check budget, classify intent, return the appropriate model ID."""
        self._check_budget(account_id)
        intent, confidence = self.classify_intent(query)

        if confidence < CONFIDENCE_THRESHOLD:
            # Fall back to primary capable model when classification is uncertain
            model = self._config.model_id
        else:
            model = INTENT_MODEL_MAP[intent]

        log.info(
            "router.model_selected",
            account_id=account_id,
            intent=intent,
            confidence=confidence,
            model=model,
        )
        return model

    def record_cost(self, account_id: str, cost_usd: Decimal) -> None:
        current = self._account_costs.get(account_id, Decimal("0"))
        self._account_costs[account_id] = current + cost_usd
        log.info(
            "router.cost_recorded",
            account_id=account_id,
            total=str(self._account_costs[account_id]),
        )

    def _check_budget(self, account_id: str) -> None:
        total = self._account_costs.get(account_id, Decimal("0"))
        if total >= BUDGET_PER_ACCOUNT_USD:
            log.warning("router.budget_exceeded", account_id=account_id, total=str(total))
            raise BudgetExceededException(
                f"Account {account_id} has exceeded the ${BUDGET_PER_ACCOUNT_USD} budget cap"
            )
