"""
Claim graph (Neo4j) and long-term memory stores.
Pre-certification gate: validates all claims before allowing sign-off.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone

import structlog
from neo4j import AsyncGraphDatabase, AsyncDriver

from harness.config.schema import HarnessConfig
from harness.core.state import Claim, ReconState

log = structlog.get_logger(__name__)


class ClaimGraph:
    """
    Neo4j-backed claim graph for financial facts.
    Each claim has a TTL; stale claims trigger revalidation before certification.
    """

    def __init__(self, driver: AsyncDriver) -> None:
        self._driver = driver

    async def upsert_claim(self, claim: Claim) -> None:
        async with self._driver.session() as session:
            await session.run(
                """
                MERGE (c:Claim {id: $id})
                SET c.subject = $subject,
                    c.predicate = $predicate,
                    c.value = $value,
                    c.source = $source,
                    c.observed_at = $observed_at,
                    c.ttl_seconds = $ttl_seconds,
                    c.confidence = $confidence,
                    c.content_hash = $content_hash
                """,
                **claim.model_dump(),
            )
            log.info("claim_graph.upsert", claim_id=claim.id, predicate=claim.predicate)

    async def get_claims_for_account(self, account_id: str) -> list[Claim]:
        async with self._driver.session() as session:
            result = await session.run(
                "MATCH (c:Claim) WHERE c.subject STARTS WITH $prefix RETURN c",
                prefix=f"account:{account_id}",
            )
            records = await result.data()
        return [Claim(**r["c"]) for r in records]

    async def stale_claims(self, claim_refs: list[str], now_iso: str) -> list[Claim]:
        """Return all claims that have exceeded their TTL."""
        stale: list[Claim] = []
        async with self._driver.session() as session:
            result = await session.run(
                "MATCH (c:Claim) WHERE c.id IN $ids RETURN c",
                ids=claim_refs,
            )
            records = await result.data()
        for r in records:
            claim = Claim(**r["c"])
            if claim.is_stale(now_iso):
                stale.append(claim)
                log.warning(
                    "claim_graph.stale_claim",
                    claim_id=claim.id,
                    predicate=claim.predicate,
                    # Log only ID/predicate — never balance values in prod
                    ttl_seconds=claim.ttl_seconds,
                )
        return stale


def make_claim(
    subject: str,
    predicate: str,
    value: str,
    source: str,
    ttl_seconds: int,
    confidence: float,
) -> Claim:
    """Factory: build a Claim with auto-computed content_hash."""
    observed_at = datetime.now(tz=timezone.utc).isoformat()
    content = f"{value}|{source}|{observed_at}"
    content_hash = hashlib.sha256(content.encode()).hexdigest()
    return Claim(
        subject=subject,
        predicate=predicate,
        value=value,
        source=source,
        observed_at=observed_at,
        ttl_seconds=ttl_seconds,
        confidence=confidence,
        content_hash=content_hash,
    )


class PreCertificationGate:
    """
    Validates all claim_refs in ReconState before allowing certification.
    If any claim is stale, emits replan_signal=True and blocks sign-off.
    """

    def __init__(self, claim_graph: ClaimGraph) -> None:
        self._graph = claim_graph

    async def validate(self, state: ReconState) -> dict[str, bool]:
        """
        Returns {'can_certify': bool, 'replan_signal': bool}.
        Blocks certification if any referenced claim has expired or VILs remain open.
        """
        now_iso = datetime.now(tz=timezone.utc).isoformat()
        stale = await self._graph.stale_claims(state["claim_refs"], now_iso)

        if stale:
            log.warning(
                "pre_certification_gate.stale_claims_found",
                count=len(stale),
                claim_ids=[c.id for c in stale],
            )
            return {"can_certify": False, "replan_signal": True}

        unresolved_vils = [
            v for v in state["vil_entries"].values() if not v.is_resolved
        ]
        if unresolved_vils:
            log.warning(
                "pre_certification_gate.unresolved_vils",
                count=len(unresolved_vils),
                vil_ids=[v.id for v in unresolved_vils],
            )
            return {"can_certify": False, "replan_signal": False}

        log.info("pre_certification_gate.passed", account_id=state["account_id"])
        return {"can_certify": True, "replan_signal": False}


async def create_neo4j_driver(config: HarnessConfig) -> AsyncDriver:
    """Create an authenticated Neo4j async driver from config."""
    # TODO: migrate hardcoded dev credentials to Key Vault before production
    return AsyncGraphDatabase.driver(
        config.neo4j_uri,
        auth=("neo4j", "finrecon_dev"),
    )
