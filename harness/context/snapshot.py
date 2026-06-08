"""Bootstrap module — cold-start environment capture before first LLM turn."""
from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any

import httpx
import structlog
import yaml
from msal import ConfidentialClientApplication
from pydantic import BaseModel
from tenacity import retry, stop_after_attempt, wait_exponential
from workalendar.europe import UnitedKingdom

from harness.config.schema import HarnessConfig

log = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Domain types
# ---------------------------------------------------------------------------


class AuthorityTier(str, Enum):
    TIER_1 = "tier_1"
    TIER_2 = "tier_2"
    TIER_3 = "tier_3"  # Never auto-certify


class HITLTrigger(BaseModel):
    action: str
    reason: str


class DomainProfile(BaseModel):
    name: str
    version: str
    profile_hash: str = ""
    authority_tiers: dict[str, AuthorityTier]
    recency_half_life_days: int = 90
    abstention_confidence_threshold: float = 0.85
    materiality_threshold_usd: Decimal = Decimal("5000.00")
    named_controls: list[str]
    hitl_triggers: list[HITLTrigger]
    entity_country: str = "UK"
    per_item_budget_ceiling_usd: Decimal = Decimal("800.00")
    min_tier_for_certification: AuthorityTier = AuthorityTier.TIER_1

    @classmethod
    def load(cls, path: Path) -> DomainProfile:
        raw = path.read_text(encoding="utf-8")
        data = yaml.safe_load(raw)
        data["profile_hash"] = hashlib.sha256(raw.encode()).hexdigest()[:16]
        return cls(**data)

    def is_hitl_required(self, action: str) -> bool:
        return any(t.action == action for t in self.hitl_triggers)

    def is_certifiable_tier(self, tier: AuthorityTier) -> bool:
        return tier == AuthorityTier.TIER_1


@dataclass
class StatementFile:
    message_id: str
    filename: str
    received: datetime
    size_bytes: int


@dataclass
class ProviderStatus:
    name: str
    online: bool
    latency_ms: float
    degraded: bool = False
    error: str | None = None


@dataclass
class ContextSnapshot:
    run_id: str
    gl_period: str
    captured_at: datetime
    sources_available: dict[str, bool]
    granted_permissions: list[str]
    candidate_statements: list[StatementFile]
    tools_online: list[str]
    provider_statuses: list[ProviderStatus] = field(default_factory=list)
    degraded: bool = False


# ---------------------------------------------------------------------------
# Business-day guard
# ---------------------------------------------------------------------------

COUNTRY_CALENDAR_MAP: dict[str, Any] = {
    "UK": UnitedKingdom,
}


def second_working_day_after_month_end(
    today: date, country: str
) -> tuple[bool, str]:
    """Return (is_today_the_2nd_working_day, gl_period_YYYY-MM)."""
    cal_cls = COUNTRY_CALENDAR_MAP.get(country, UnitedKingdom)
    cal = cal_cls()
    first_of_month = today.replace(day=1)
    prev_ordinal = first_of_month.toordinal() - 1
    gl_period = date.fromordinal(prev_ordinal).strftime("%Y-%m")

    wd = 0
    cursor = first_of_month
    while wd < 2:
        if cal.is_working_day(cursor):
            wd += 1
        if wd < 2:
            cursor = date.fromordinal(cursor.toordinal() + 1)
    return today == cursor, gl_period


# ---------------------------------------------------------------------------
# Health probes (concurrent, tenacity-retried)
# ---------------------------------------------------------------------------


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=10))
async def probe_mailbox(
    cfg: HarnessConfig,
) -> tuple[bool, list[StatementFile], list[str]]:
    """Scan O365 mailbox for bank statement attachments."""
    try:
        msal_app = ConfidentialClientApplication(
            cfg.graph_client_id,
            authority=f"https://login.microsoftonline.com/{cfg.graph_tenant_id}",
            client_credential=cfg.graph_client_secret,
        )
        token = msal_app.acquire_token_for_client(
            scopes=["https://graph.microsoft.com/.default"]
        )
        if "access_token" not in token:
            log.warning("probe_mailbox.token_failed", msal_error=token.get("error"))  # short code only — never log full token dict
            return False, [], []

        headers = {"Authorization": f"Bearer {token['access_token']}"}
        url = (
            "https://graph.microsoft.com/v1.0/me/messages"
            "?$filter=hasAttachments eq true&$top=50"
            "&$orderby=receivedDateTime desc"
        )
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(url, headers=headers)

        if resp.status_code != 200:
            return False, [], []

        files: list[StatementFile] = []
        for msg in resp.json().get("value", []):
            files.append(
                StatementFile(
                    message_id=msg["id"],
                    filename=msg.get("subject", "unknown"),
                    received=datetime.fromisoformat(
                        msg["receivedDateTime"].replace("Z", "+00:00")
                    ),
                    size_bytes=0,
                )
            )
        return True, files, ["Mail.Read"]
    except Exception as exc:  # noqa: BLE001
        log.warning("probe_mailbox.error", exc=str(exc))
        return False, [], []


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=10))
async def probe_erp_gl(cfg: HarnessConfig, period: str) -> bool:
    """Ping ERP GL extract endpoint for prior-period availability."""
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(
                f"{cfg.erp_gl_base_url}/trial-balance",
                params={"period": period},
                headers={"x-api-key": cfg.erp_api_key},
            )
        return resp.status_code == 200 and bool(resp.json().get("accounts"))
    except Exception as exc:  # noqa: BLE001
        log.warning("probe_erp_gl.error", exc_type=type(exc).__name__, exc_msg=str(exc)[:120])
        return False


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=10))
async def probe_blackline(cfg: HarnessConfig, period: str) -> bool:
    """Verify BlackLine period is OPEN for the GL period."""
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(
                "https://api.blackline.net/api/v1/periods",
                headers={"Authorization": f"Bearer {cfg.blackline_api_key}"},
            )
        if resp.status_code != 200:
            return False
        return any(
            p.get("name") == period and p.get("status") == "OPEN"
            for p in resp.json().get("periods", [])
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("probe_blackline.error", exc_type=type(exc).__name__, exc_msg=str(exc)[:120])
        return False


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=10))
async def probe_folder(period: str) -> bool:
    """Verify NAS/local folder is writable for this period's statements."""
    target = Path("data") / "statements" / period / "raw"
    try:
        target.mkdir(parents=True, exist_ok=True)
        test_file = target / ".write_test"
        test_file.touch()
        test_file.unlink()
        return True
    except OSError as exc:
        log.warning("probe_folder.error", exc=str(exc))
        return False


# ---------------------------------------------------------------------------
# Bootstrap entrypoint
# ---------------------------------------------------------------------------


async def bootstrap(
    cfg: HarnessConfig,
    profile_path: Path = Path("profiles/financial_recon.yaml"),
    today: date | None = None,
) -> tuple[ContextSnapshot, DomainProfile]:
    """
    Cold-start bootstrap:
    1. Load + hash domain profile
    2. Verify this is the correct business day (idempotency guard)
    3. Run 4 concurrent health probes
    4. Hard-fail on Tier-1 source (ERP GL or BlackLine) being unavailable
    5. Return ContextSnapshot + DomainProfile for the first LLM turn
    """
    profile = DomainProfile.load(profile_path)
    log.info(
        "bootstrap.profile_loaded",
        name=profile.name,
        version=profile.version,
        hash=profile.profile_hash,
    )

    run_date = today or date.today()
    on_day, gl_period = second_working_day_after_month_end(
        run_date, profile.entity_country
    )
    if not on_day:
        raise SystemExit(
            f"Not the 2nd working day after month-end for {profile.entity_country} "
            f"(today={run_date}). Aborting — idempotency guard."
        )

    run_id = f"recon-{gl_period}-{datetime.now(tz=timezone.utc):%Y%m%dT%H%M%S}"
    log.info("bootstrap.run_started", run_id=run_id, gl_period=gl_period)

    (mail_ok, files, mail_perms), erp_ok, bl_ok, folder_ok = await asyncio.gather(
        probe_mailbox(cfg),
        probe_erp_gl(cfg, gl_period),
        probe_blackline(cfg, gl_period),
        probe_folder(gl_period),
    )

    # Tier-1 hard-fail: never reconcile against degraded GL or closed BlackLine
    if not erp_ok:
        raise SystemExit(
            "ERP GL (Tier-1 source-of-record) unreachable — aborting before LLM turn."
        )
    if not bl_ok:
        raise SystemExit(
            f"BlackLine period {gl_period} not OPEN — cannot certify. Aborting."
        )

    snapshot = ContextSnapshot(
        run_id=run_id,
        gl_period=gl_period,
        captured_at=datetime.now(tz=timezone.utc),
        sources_available={
            "mailbox": mail_ok,
            "erp_gl": erp_ok,
            "blackline": bl_ok,
            "folder": folder_ok,
        },
        granted_permissions=mail_perms + ["erp:gl:read", "blackline:recon:write"],
        candidate_statements=files,
        tools_online=[
            k
            for k, v in {
                "download_statement": mail_ok,
                "extract_gl": erp_ok,
                "upload_blackline": bl_ok,
            }.items()
            if v
        ],
        degraded=not (mail_ok and folder_ok),
    )

    log.info(
        "bootstrap.snapshot_captured",
        run_id=run_id,
        tools_online=snapshot.tools_online,
        degraded=snapshot.degraded,
        statements_found=len(files),
    )
    return snapshot, profile
