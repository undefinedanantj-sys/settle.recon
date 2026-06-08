# fin_recon_harness

SOX/Big-4-compliant AI-powered Month-End Cash Reconciliation agent.

## What it does

Fires on the 2nd working day after month-end:
1. Scans O365 mailbox for bank statement attachments
2. Extracts GL closing balances from ERP
3. Computes GL vs. bank variance per account
4. Auto-certifies zero-variance accounts; creates Variance Investigation Logs (VILs) for mismatches
5. Uploads results + supporting documents to BlackLine
6. Enforces 10 named SOX controls; any variance > $5,000 requires human approval

## Stack

Python 3.12 · FastAPI · LangGraph · Temporal · Pydantic v2 · Anthropic Claude · BlackLine API

## Quick start

### Prerequisites

- Docker Desktop
- Python 3.12+ (via `uv` recommended)

### Setup

```bash
# 1. Copy and configure environment
cp .env.example .env
# Edit .env with your actual credentials

# 2. Start infrastructure
docker-compose up -d

# 3. Install dependencies
uv sync

# 4. Run the harness
python -m harness.main
```

### First demo

```bash
curl -X POST http://localhost:8000/reconcile \
  -H "Content-Type: application/json" \
  -d '{"account_id": "ACC-1001", "gl_period": "2024-01"}'
```

Expected response:
```json
{
  "run_id": "recon-2024-01-20240103T...",
  "account_id": "ACC-1001",
  "status": "in_progress",
  "variance": "0.00",
  "requires_hitl": true,
  "vil_id": null,
  "certified": false,
  "audit_hash": "..."
}
```

## Run tests

```bash
uv run pytest tests/ -v
```

## Architecture

```
bootstrap → prompt → memory → messaging → security → tools
                                                        ↓
                           coordination ← execution ← routing
                                ↓
                         observability → evaluation
```

## Key rules

- **No auto-certification of non-zero variances** — always HITL
- **Decimal for all monetary values** — never float
- **Tamper-evident audit chain** — SHA-256 hash-chain on every decision
- **WORM storage** for 7-year SOX retention
- **Fail-fast config** — missing env vars abort at boot

## Environment variables

See `.env.example` for the full list of required variables.

## Module overview

| Module | File | Purpose |
|---|---|---|
| bootstrap | `harness/context/snapshot.py` | Cold-start health probes, domain profile |
| prompt | `harness/prompt/assembler.py` | ATLAS-RECON agent, cache-aware context |
| memory | `harness/core/state.py` | ReconState TypedDict, claim graph |
| messaging | `harness/workflows/recon.py` | Temporal durable pipeline |
| security | `harness/guardrails/input_output.py` | HITL gate, SSRF guard, PII scrub |
| tools | `harness/tools/erp_connector.py` | MCP tool wrappers |
| execution | `harness/agents/orchestrator.py` | 8-phase remediation pipeline |
| routing | `harness/agents/router.py` | Intent classifier, budget enforcement |
| observability | `harness/observability/ledger.py` | SHA-256 hash-chain ledger |
| evaluation | `harness/eval/suite.py` | 10 golden test cases |
| coordination | `harness/api/server.py` | FastAPI + parallel reconciliation |

## License

MIT
