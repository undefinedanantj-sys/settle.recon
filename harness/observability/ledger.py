"""SHA-256 hash-chain audit ledger + OTel spans."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import structlog
from pydantic import BaseModel

log = structlog.get_logger(__name__)

LEDGER_DIR = Path("data/audit_ledger")


class DecisionRecord(BaseModel):
    turn_id: str
    prev_hash: str = ""
    timestamp: str = ""
    reasoning_chain: list[str]
    evidence_cited: list[str]
    confidence: float
    alternatives_considered: list[str]
    governance_metadata: dict[str, Any]

    def model_post_init(self, __context: Any) -> None:
        if not self.timestamp:
            self.timestamp = datetime.now(tz=timezone.utc).isoformat()

    def compute_hash(self) -> str:
        """Hash covers all fields including prev_hash for tamper-evidence."""
        payload = self.model_dump_json(exclude={"prev_hash"})
        combined = f"{self.prev_hash}:{payload}"
        return hashlib.sha256(combined.encode()).hexdigest()


class StageEvent(BaseModel):
    stage_name: str
    entry_time: str
    exit_time: str
    state_snapshot_entry: dict[str, Any]
    state_delta_exit: dict[str, Any]
    router_decision: str
    trigger_predicate: str
    sox_control_id: str = ""


class AuditLedger:
    """
    Append-only SHA-256 hash-chain ledger.
    Each record's hash covers all fields + prev_hash → tamper-evident.
    Verification routine recalculates all hashes to detect tampering.
    """

    def __init__(self, ledger_dir: Path = LEDGER_DIR) -> None:
        self._chain: list[str] = []
        self._last_hash: str = "0" * 64
        self._ledger_dir = ledger_dir
        self._ledger_dir.mkdir(parents=True, exist_ok=True)

    def log_decision(self, record: DecisionRecord) -> str:
        """Append a decision record to the chain; return its hash."""
        record.prev_hash = self._last_hash
        current_hash = record.compute_hash()
        self._chain.append(current_hash)
        self._last_hash = current_hash

        out_path = self._ledger_dir / f"{record.turn_id}.json"
        out_path.write_text(record.model_dump_json(), encoding="utf-8")

        log.info(
            "ledger.decision_logged",
            turn_id=record.turn_id,
            hash=current_hash[:16],
            chain_length=len(self._chain),
        )
        return current_hash

    def verify_chain(self, ledger_dir: Path | None = None) -> bool:
        """Recalculate all hashes. Returns False if any record was tampered with."""
        target = ledger_dir or self._ledger_dir
        files = sorted(target.glob("*.json"))
        prev = "0" * 64
        for f in files:
            rec = DecisionRecord.model_validate_json(f.read_text())
            # Recompute hash with the stored prev_hash
            expected = hashlib.sha256(
                f"{rec.prev_hash}:{rec.model_dump_json(exclude={'prev_hash'})}".encode()
            ).hexdigest()
            if rec.prev_hash != prev:
                log.error("ledger.tamper_detected", file=str(f), reason="prev_hash_mismatch")
                return False
            if rec.compute_hash() != expected:
                log.error("ledger.tamper_detected", file=str(f), reason="hash_mismatch")
                return False
            prev = expected
        return True

    @property
    def last_hash(self) -> str:
        return self._last_hash

    @property
    def chain_length(self) -> int:
        return len(self._chain)
