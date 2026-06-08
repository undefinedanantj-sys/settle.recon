"""HarnessConfig — fail-fast settings loaded from environment / .env file."""

from decimal import Decimal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class HarnessConfig(BaseSettings):
    """Central configuration for fin_recon_harness.

    All fields without defaults are required; missing values raise ValidationError at
    instantiation time, preventing silent misconfiguration in production.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    # LLM model selection
    model_id: str = Field(default="claude-sonnet-4-6")
    routing_model_id: str = Field(default="claude-haiku-4-5")

    # Budget & financial thresholds (USD) — Decimal to avoid float imprecision
    cost_budget: Decimal = Field(default=Decimal("50.00"))
    hitl_threshold: Decimal = Field(default=Decimal("5000.00"))
    materiality_threshold: Decimal = Field(default=Decimal("5000.00"))

    # SOX audit controls
    enable_audit_lock: bool = Field(default=True)   # WORM storage enforcement
    retention_days: int = Field(default=2555)        # 7 years

    # Required secrets — no defaults; missing env vars raise ValidationError at boot
    anthropic_api_key: str = Field(alias="ANTHROPIC_API_KEY")
    blackline_api_key: str = Field(alias="BLACKLINE_API_KEY")
    temporal_address: str = Field(alias="TEMPORAL_ADDRESS")
    neo4j_uri: str = Field(alias="NEO4J_URI")
    neo4j_password: str = Field(alias="NEO4J_PASSWORD")
    graph_tenant_id: str = Field(alias="GRAPH_TENANT_ID")
    graph_client_id: str = Field(alias="GRAPH_CLIENT_ID")
    graph_client_secret: str = Field(alias="GRAPH_CLIENT_SECRET")
    erp_gl_base_url: str = Field(alias="ERP_GL_BASE_URL")
    erp_api_key: str = Field(alias="ERP_API_KEY")
    database_url: str = Field(alias="DATABASE_URL")
