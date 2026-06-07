"""fin_recon_harness — main entrypoint."""
from __future__ import annotations

import asyncio
import logging

import structlog

from harness.config.schema import HarnessConfig
from harness.context.snapshot import bootstrap

log = structlog.get_logger(__name__)


def configure_logging() -> None:
    structlog.configure(
        processors=[
            structlog.stdlib.add_log_level,
            structlog.stdlib.add_logger_name,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
        logger_factory=structlog.PrintLoggerFactory(),
    )


async def main() -> None:
    configure_logging()
    config = HarnessConfig()
    log.info("fin_recon_harness.starting", model=config.model_id)
    snapshot, profile = await bootstrap(config)
    log.info(
        "fin_recon_harness.bootstrap_complete",
        run_id=snapshot.run_id,
        gl_period=snapshot.gl_period,
        degraded=snapshot.degraded,
        profile_hash=profile.profile_hash,
        candidate_statements=len(snapshot.candidate_statements),
    )


if __name__ == "__main__":
    asyncio.run(main())
