"""fin_recon_harness — main entrypoint. Boots all modules and starts the API server."""
from __future__ import annotations

import asyncio
import logging

import structlog
import uvicorn

from harness.config.schema import HarnessConfig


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
    log = structlog.get_logger(__name__)

    config = HarnessConfig()  # fail-fast: raises ValidationError if any required env var missing
    log.info("fin_recon_harness.booting", model=config.model_id)

    # Import here to avoid circular imports at module level
    from harness.api.server import app

    log.info(
        "fin_recon_harness.ready",
        host="0.0.0.0",
        port=8000,
        docs="/docs",
    )

    # Start the FastAPI server
    config_uvicorn = uvicorn.Config(
        app,
        host="0.0.0.0",
        port=8000,
        log_level="info",
    )
    server = uvicorn.Server(config_uvicorn)
    await server.serve()


if __name__ == "__main__":
    asyncio.run(main())
