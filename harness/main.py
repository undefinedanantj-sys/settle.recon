"""fin_recon_harness entrypoint — wired fully in Phase 13."""
import asyncio

from harness.config.schema import HarnessConfig


async def main() -> None:
    config = HarnessConfig()  # fail-fast: raises if any required env var missing
    print(f"fin_recon_harness booting with model={config.model_id}")


if __name__ == "__main__":
    asyncio.run(main())
