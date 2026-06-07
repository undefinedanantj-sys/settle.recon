"""Cache-aware context assembler for ATLAS-RECON."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import structlog
from anthropic import Anthropic
from pydantic import BaseModel

from harness.config.schema import HarnessConfig
from harness.context.snapshot import ContextSnapshot, DomainProfile
from harness.prompt.templates import ATLAS_RECON_SYSTEM_PROMPT

log = structlog.get_logger(__name__)

MAX_CONTEXT_TOKENS: int = 180_000  # Leave 20k headroom from 200k window

# Evidence TTLs in seconds
TTL_GL_BALANCE: int = 600        # 10 minutes
TTL_BANK_STATEMENT: int = 3_600  # 1 hour
TTL_POI: int = 86_400            # 24 hours — kept for symmetry
TTL_VISA_RULE: int = 43_200      # 12 hours


class Evidence(BaseModel):
    source_id: str
    source_type: str   # "gl_balance" | "bank_statement" | "vil_entry" | "policy"
    retrieved_at: datetime
    ttl_seconds: int
    payload: dict[str, Any]

    def is_stale(self) -> bool:
        age = (datetime.now(tz=timezone.utc) - self.retrieved_at).total_seconds()
        return age > self.ttl_seconds

    def max_confidence(self) -> str:
        """Stale evidence can never yield high confidence."""
        return "medium" if self.is_stale() else "high"


@dataclass
class PromptContext:
    """Cross-module interface: prompt → execution."""
    system_prompt: str
    live_data: dict[str, Any]
    token_budget: int
    evidence_cache: dict[str, Evidence] = field(default_factory=dict)
    conversation_summary: str = ""


class OutputValidator:
    """Validates that every LLM response contains required audit tags."""

    REQUIRED_TAGS: tuple[str, ...] = ("[BECAUSE:", "[EVIDENCE:", "[CONFIDENCE:")

    def validate(self, response_text: str) -> tuple[bool, list[str]]:
        missing = [t for t in self.REQUIRED_TAGS if t not in response_text]
        return len(missing) == 0, missing

    def build_retry_prompt(self, missing_tags: list[str]) -> str:
        tags_str = ", ".join(missing_tags)
        return (
            f"Your response is missing required audit tags: {tags_str}. "
            "Every recommendation MUST include [BECAUSE: ...], [EVIDENCE: ...], "
            "and [CONFIDENCE: high|medium|low]. "
            "Restate your answer with all three tags included."
        )


class ContextAssembler:
    """
    Assembles token-budgeted, cache-aware context for each LLM turn.

    Context order (STABLE above cache breakpoint → VOLATILE below):
    1. System prompt + tool schemas + domain profile  ← cache_control ephemeral
    2. Conversation summary
    3. Live GL/bank evidence (most volatile — never above cache breakpoint)
    4. Current user message
    """

    MAX_RETRIES: int = 3

    def __init__(self, config: HarnessConfig) -> None:
        self._config = config
        self._client = Anthropic(api_key=config.anthropic_api_key)
        self._validator = OutputValidator()

    def build_messages(
        self,
        user_message: str,
        evidence: dict[str, Evidence],
        conversation_summary: str = "",
    ) -> list[dict[str, Any]]:
        """
        Build the messages list with correct cache breakpoint placement.
        Stable content (system prompt) is handled via the `system` parameter
        in the API call, not in messages.
        """
        messages: list[dict[str, Any]] = []

        # Conversation summary (stable-ish — add before live evidence)
        if conversation_summary:
            messages.append({
                "role": "user",
                "content": f"[CONTEXT SUMMARY]\n{conversation_summary}",
            })
            messages.append({
                "role": "assistant",
                "content": "Understood. Proceeding with the current reconciliation context.",
            })

        # Live evidence block (volatile — always last before user message)
        if evidence:
            live_block = self._format_evidence(evidence)
            messages.append({
                "role": "user",
                "content": f"[LIVE DATA]\n{live_block}",
            })
            messages.append({
                "role": "assistant",
                "content": "Evidence received. Ready to proceed.",
            })

        # Current user message
        messages.append({"role": "user", "content": user_message})
        return messages

    def _format_evidence(self, evidence: dict[str, Evidence]) -> str:
        lines: list[str] = []
        for src_id, ev in evidence.items():
            stale_flag = " [STALE — max confidence: medium]" if ev.is_stale() else ""
            lines.append(
                f"source_id={src_id} type={ev.source_type}"
                f" retrieved={ev.retrieved_at.isoformat()}{stale_flag}\n"
                f"{json.dumps(ev.payload, default=str)}"
            )
        return "\n\n".join(lines)

    def call_with_validation(
        self,
        prompt_context: PromptContext,
        user_message: str,
    ) -> str:
        """
        Make a validated LLM call. Re-prompts if required audit tags are missing.
        Max retries enforced — no infinite loops.
        """
        messages = self.build_messages(
            user_message,
            prompt_context.evidence_cache,
            prompt_context.conversation_summary,
        )

        for attempt in range(1, self.MAX_RETRIES + 1):
            response = self._client.messages.create(
                model=self._config.model_id,
                max_tokens=4096,
                system=[
                    {
                        "type": "text",
                        "text": ATLAS_RECON_SYSTEM_PROMPT,
                        "cache_control": {"type": "ephemeral"},  # stable — cache this
                    }
                ],
                messages=messages,
            )

            text = response.content[0].text
            valid, missing_tags = self._validator.validate(text)

            if valid:
                log.info(
                    "prompt.call_validated",
                    attempt=attempt,
                    model=self._config.model_id,
                    input_tokens=response.usage.input_tokens,
                    output_tokens=response.usage.output_tokens,
                    cache_read_tokens=getattr(response.usage, "cache_read_input_tokens", 0),
                )
                return text

            log.warning(
                "prompt.validation_failed",
                attempt=attempt,
                missing_tags=missing_tags,
            )

            if attempt < self.MAX_RETRIES:
                messages = messages + [
                    {"role": "assistant", "content": text},
                    {"role": "user", "content": self._validator.build_retry_prompt(missing_tags)},
                ]

        raise ValueError(
            f"LLM failed to produce compliant output after {self.MAX_RETRIES} attempts. "
            f"Missing tags: {missing_tags}"
        )

    def build_prompt_context(
        self,
        snapshot: ContextSnapshot,
        profile: DomainProfile,
        evidence: dict[str, Evidence] | None = None,
        conversation_summary: str = "",
    ) -> PromptContext:
        """Assemble a PromptContext for the current reconciliation turn."""
        return PromptContext(
            system_prompt=ATLAS_RECON_SYSTEM_PROMPT,
            live_data={
                "run_id": snapshot.run_id,
                "gl_period": snapshot.gl_period,
                "tools_online": snapshot.tools_online,
                "profile_hash": profile.profile_hash,
                "materiality_threshold": profile.materiality_threshold_usd,
                "hitl_triggers": [t.action for t in profile.hitl_triggers],
            },
            token_budget=MAX_CONTEXT_TOKENS,
            evidence_cache=evidence or {},
            conversation_summary=conversation_summary,
        )
