# CLAUDE.md — fin_recon_harness

> AI-assisted Month-End Cash Reconciliation agent. Read this fully before writing any code.
> Full spec: `HARNESS-SPEC-5--Month-End-Cash-Reconciliati.md` (2500 lines — the ground truth).

---

## 1. What This Project Is

**Application**: `fin_recon_harness` — a SOX/Big-4-compliant, durable, multi-agent AI system that fires on the second working day after month-end, extracts GL balances from an ERP, downloads bank statements from an O365 mailbox, computes variances, auto-certifies matched accounts, creates Variance Investigation Logs (VILs) for mismatches, and uploads all results to BlackLine.

**Deliverable**: The user's financial reconciliation application. NOT a generic harness library.

**Primary stack**: Python · FastAPI · LangGraph · Temporal · Pydantic · Anthropic Claude · BlackLine API

**First demo**: POST `/reconcile` with an `account_id` → system extracts data, computes variance, generates an audit record in the console.

---

## 2. Agent Operating Contract (Non-Negotiable)

### 2.1 Ask Before You Build

Confirm these before any code (propose defaults in `[brackets]`, user accepts with "all good"):

1. **Runtime target** — local Docker Compose (Temporal + Postgres + Redis + MinIO) or cloud?
2. **ERP system** — SAP / Oracle / NetSuite / other?
3. **Compliance** — SOX baseline assumed; add GDPR/local data law?
4. **Secrets delivery** — `.env` locally → Azure Key Vault for production (spec mandates Key Vault in prod)?
5. **Observability sink** — Honeycomb / Datadog / self-hosted OTel?
6. **Primary model** — `claude-sonnet-4-6`; fallback policy?
7. **HITL escalation path** — Slack channel / email alias for high-variance approvals?

### 2.2 Preflight Checklist (All Green Before Coding)

- [ ] Runtime target confirmed
- [ ] ERP endpoint and auth mode confirmed
- [ ] Compliance jurisdiction confirmed
- [ ] Secrets delivery chosen
- [ ] Observability sink chosen
- [ ] Model and fallback confirmed
- [ ] HITL escalation path confirmed
- [ ] Scope restated and acknowledged by user

### 2.3 Pushback Protocol

```
> This will cause [specific problem] because [concrete reason].
> I'd recommend [alternative] instead.
> Want me to proceed with the alternative, or do you have context I'm missing?
```

One paragraph. No lecture. If user provides valid context, proceed and document the trade-off in a comment.

---

## 3. Secrets — Absolute Rules

**NEVER** hardcode any API key, token, password, or connection string anywhere — not in source, tests, comments, or examples.

**NEVER** accept a secret pasted into chat. Remind user to revoke it immediately.

**Preferred delivery order** (stop at first accepted):
1. **Azure Key Vault** — mandatory for production (spec mandate).
2. **Vault-backed `.env`** — `.env` in `.gitignore`, committed `.env.example` with placeholder values.
3. **Encrypted local store** — dev only. Mark: `# TODO: migrate to Key Vault before production`.

**Required environment variables** (fail fast at boot if any missing):

| Variable | Purpose |
|---|---|
| `BLACKLINE_API_KEY` | BlackLine reconciliation platform |
| `TEMPORAL_ADDRESS` | Temporal workflow orchestration |
| `NEO4J_URI` | Knowledge graph for audit/claim data |
| `GRAPH_TENANT_ID` | Azure AD tenant for O365 mailbox access |
| `GRAPH_CLIENT_ID` | Microsoft Graph app registration |
| `GRAPH_CLIENT_SECRET` | Microsoft Graph credential |
| `ERP_GL_BASE_URL` | ERP GL extract endpoint |
| `ERP_API_KEY` | ERP authentication |
| `ANTHROPIC_API_KEY` | Primary LLM engine |

**Config schema** (`pydantic-settings`, fail-fast):
```python
class HarnessConfig(BaseSettings):
    model_id: str
    cost_budget: float
    hitl_threshold: float          # USD — triggers human approval
    enable_audit_lock: bool        # WORM storage enforcement
    retention_days: int
```

---

## 4. Build Order

Work **strictly in this order**. All acceptance tests must pass before moving to the next module.

1. Confirm Part 0 preflight with user
2. Scaffold repo tree (skeleton only)
3. Wire `shared_config` (env validation, fail-fast boot)
4. **`bootstrap`** — business-day guard, O365 mailbox scan, ERP/BlackLine health probes, ContextSnapshot
5. **`prompt`** — BECAUSE/EVIDENCE/CONFIDENCE protocol, multi-route retriever, cache-aware assembly
6. **`memory`** — `ReconState` TypedDict, claim graph (Neo4j), long-term stores, pre-booking gate
7. **`messaging`** — Temporal durable pipeline, idempotency keys, large-result S3 offloading
8. **`security`** — NeMo Guardrails, Pydantic validation, HITL gate, PII scrubbing (Presidio)
9. **`tools`** — LangGraph StateGraph, MCP-compliant ERP/BlackLine connectors, tool allowlists per stage
10. **`execution`** — 8-phase remediation pipeline, structured output enforcement, DecisionRecord emission
11. **`routing`** — LiteLLM gateway, FastText intent classifier, token budget enforcement, $50/account cap
12. **`observability`** — SHA-256 hash-chain ledger, OTel spans, WORM S3 archive
13. **`evaluation`** — 10 golden test cases, DeepEval/Promptfoo suite, meta-harness proposer loop
14. **`coordination`** — LangGraph `Send` fan-out, 50+ parallel account reconcilers, control gate aggregation
15. Run Global Coherence Review (spec Part 5)
16. Ship runbook; verify end-to-end demo

---

## 5. Repository Structure

```
harness/
├── main.py                        # module:bootstrap — entrypoint
├── config/
│   └── schema.py                  # module:bootstrap — HarnessConfig, fail-fast boot
├── core/
│   ├── state.py                   # module:memory — ReconState TypedDict + reducers
│   └── memory.py                  # module:memory — Neo4j/Redis knowledge graph
├── workflows/
│   └── recon.py                   # module:messaging — Temporal durable pipeline
├── guardrails/
│   └── input_output.py            # module:security — NeMo guardrails + Pydantic validation
├── tools/
│   └── erp_connector.py           # module:tools — MCP-compliant ERP/BlackLine tools
├── agents/
│   ├── orchestrator.py            # module:execution — agentic reconciliation controller
│   └── router.py                  # module:routing — LiteLLM cost-optimized routing
├── observability/
│   └── ledger.py                  # module:observability — immutable SHA-256 decision ledger
├── eval/
│   └── suite.py                   # module:evaluation — golden test suite
└── api/
    └── server.py                  # module:coordination — FastAPI endpoints
profiles/
└── financial_recon.yaml           # DomainProfile (authority tiers, controls, HITL triggers)
harness.yaml                       # top-level declarative config
.env.example                       # committed; all required vars with placeholder values
.gitignore                         # must include .env
docker-compose.yml                 # Temporal, Postgres, Redis, MinIO, Neo4j
pyproject.toml
```

---

## 6. Cross-Module Interfaces (Only These Cross Boundaries)

Do not invent new inter-module types without asking the user.

| From → To | Type | Shape |
|---|---|---|
| `messaging` → `execution` | `ReconState` | `{'account_id': str, 'gl_balance': float, 'bank_balance': float, 'status': str}` |
| `execution` → `observability` | `DecisionRecord` | `{'turn_id': str, 'prev_hash': str, 'reason': str, 'evidence': dict}` |

---

## 7. Module Quick-Reference

### `bootstrap`
- Fire only on **second working day after month-end** (`workalendar` per entity country). Any other day → `SystemExit` (idempotency guard).
- Run four probes **concurrently** via `asyncio.gather`: O365 mailbox scan, ERP GL ping, BlackLine period check, NAS folder write test.
- **Tier-1 hard fail**: ERP GL unreachable or BlackLine period CLOSED → abort before any LLM turn. Never reconcile against a degraded GL.
- Hash the `DomainProfile` YAML and persist `profile_hash` with every VIL and certification record.
- Authority tiers: Tier 1 = bank statements + ERP GL (bookable/certifiable); Tier 2 = workpapers; Tier 3 = OCR'd scans (never auto-certify).
- **HITL triggers** (always block, never auto-execute): `flight_create_order` analogue = `certification_confirm`, any FX rate override, any JE above materiality threshold ($5,000), any equity/restricted GL access, any non-zero variance auto-certification.

### `prompt`
- Context order (STABLE → cache breakpoint → VOLATILE): system prompt + tool schemas + user profile → conversation summary → live GL/bank evidence → current request.
- **Never** inject live data above the cache breakpoint.
- All outputs **must** carry `[BECAUSE: ...]`, `[EVIDENCE: source_id(s)]`, `[CONFIDENCE: high|medium|low]`. Reject and re-prompt on violation (max retries enforced).
- Visa/policy analogue = **visa queries**: deterministic structured table only. For reconciliation: ERP GL = deterministic lookup, never vector search for financial balances.
- Stale evidence → max `CONFIDENCE: medium`. Never `high` on stale data.
- Agent name: `ATLAS-RECON`. Tools: `extract_gl_balance`, `download_bank_statement`, `search_pol_vis`, `recall_memory`, `create_vil`.

### `memory`
- `ReconState` as LangGraph `TypedDict` with `Annotated[..., reducer]`:
  - `status` — overwrite
  - `variance_investigation_logs` — `merge_by_id` on VIL ID (no duplicates)
  - `audit_trail` — append
  - `claim_refs` — append
- Checkpointer: `PostgresSaver` keyed by `reconciliation_run_id` for crash-resume.
- **Claim graph** (`Claim`): `subject`, `predicate`, `value`, `source`, `observed_at`, `ttl_seconds`, `confidence`, `content_hash`. Back with Neo4j or Postgres.
- **Pre-certification gate**: walk `claim_refs` → call `stale_claims()` → force revalidation via ERP GL re-ping → block sign-off if any balance claim failed.
- Use `Decimal` for **all monetary values**. Never `float` for financial data.
- PII in stores: namespace by `entity_id`, encrypt at rest, honor data-erasure requests.

### `messaging`
- Temporal `@workflow.defn` stages: `extract_constraints → download_statements → extract_gl → compute_variance → investigate → certify`.
- Checkpoint written **after** every stage's side-effect commits (not before).
- **Idempotency keys**: SHA-256 of `(run_id, stage, tool_name, canonical-json-args)`. Store in `idempotency_keys` table. Also pass as `Idempotency-Key` header to BlackLine/ERP APIs.
- Large results (600+ GL entries): offload to S3/MinIO as `ref://bucket/key#sha256`. Only the pointer in checkpoint state.
- Fare freshness analogue: gate `certify` stage on ERP GL re-validation; stale balance → force re-run of variance calculation, not hard failure.

### `security`
- NeMo Guardrails for input/output scanning (prompt injection, PII, sycophancy detection).
- HITL triggers (from `DomainProfile`) are enforced here — **cannot be bypassed**:
  - Any non-zero variance auto-certification
  - Any single-item variance > $5,000 (materiality threshold)
  - Any FX rate override
  - Any equity/restricted GL account access
- `can_certify: false` on `ReconcilerContext` → block all write tool calls regardless of LLM output.
- Presidio for PII scrubbing before any data enters the LLM or audit log.
- Never log `Authorization` headers, bank account numbers, or full GL transaction payloads.

### `tools`
- Tools available to ATLAS-RECON: `extract_gl_balance`, `download_bank_statement`, `create_vil`, `upload_blackline`, `recall_memory`.
- Each tool validates arguments before execution (model may hallucinate parameter values).
- Tools return structured `Evidence` objects; never free text.
- Stage-level tool allowlist: READ stages cannot call `upload_blackline` or `create_vil`.
- Rate-limit headroom from bootstrap `X-RateLimit-Remaining` gates parallel account fan-out.

### `execution`
- Force structured output (`VILRecord`, `ReconciliationResult`) on every LLM call that feeds downstream code.
- 8-phase remediation: Generate → Extract → Classify (F1–F6) → Score → Detect → Remediate (CITE < HEDGE < REMOVE < REGENERATE) → Reassemble → Verify.
- Validate every `[EVIDENCE]` source_id resolves to an actual `Evidence` object. Hallucinated IDs → reject and re-prompt (capped retries).
- Every execution emits a `DecisionRecord` to `observability`.
- Max iteration limits and token budget caps on agentic loops.

### `routing`
- FastText intent classifier for `GL_MATCH` / `VIL_ANALYSIS` / `AUDIT_LOG_QUERY` (< 10ms).
- Route by cost tier: cheap models for classification, expensive models (`claude-sonnet-4-6`) for complex VIL reasoning.
- Hard budget ceiling: **$50 USD per account reconciliation**. Exceeded → escalate to human queue.
- 429 responses → extract `retry-after`, exponential backoff (1s start, 60s cap, 5 retries).
- Log token usage per request: input tokens, output tokens, estimated cost.

### `observability`
- Every LLM planning decision → `DecisionRecord` with `reasoning_chain`, `evidence_cited`, `confidence`, `governance_metadata` (SOX control ID), `previous_hash`, `record_hash` (SHA-256).
- Each record's hash covers all fields including `previous_hash` → tamper-evident chain. Breaking chain = tampering.
- `StageEvent` for every reconciliation stage transition: state snapshot at entry, delta at exit, routing decision.
- OTel spans wrap every phase; inject `record_hash` and `sox_control_id` as span attributes.
- Persist raw traces to WORM S3 (AWS Object Lock) for 7-year retention.
- Never log `Authorization` headers, bank account numbers, card data.
- Verification routine: recalculate all hashes before final certification.

### `evaluation`
- 10 golden test cases: timing differences, duplicate postings, FX discrepancies, missing memos, auto-certify matches, etc.
- DeepEval + Promptfoo for regression suite. Require > 99% pass rate before any deploy.
- Judge model: `claude-sonnet-4-6` with SOX compliance rubric (BECAUSE/EVIDENCE/CONFIDENCE present, source_id resolves, confidence calibrated).
- Track cache hit rate per turn (must be > 0 after first turn in a session).
- Meta-harness proposer: reads execution traces, diagnoses failures, proposes prompt/code fixes.

### `coordination`
- Sub-agents are stateless; all state lives in `ReconState` via the checkpointer.
- Fan-out 50+ parallel `AccountReconciler` agents via LangGraph `Send`. No state bleeding between accounts.
- `VIL-Analyzer` agent triggers only on non-zero variance.
- `CertificationManager` aggregates results; pushes to BlackLine **only after all 10 control gates pass**.
- Sub-agent results merge back via `merge_by_id` reducer — no duplicate VIL entries.
- Coordinator timeout: abort any sub-agent exceeding SLA; log to VIL without stalling the batch.

---

## 8. The Ten Named SOX Controls

All must pass before `CertificationManager` can sign off. Implement as **structured objects**, not flat strings: each has `control_id`, `owner`, `evidence_requirement`, and `SLA`. Implement as explicit gate functions:

| # | Control ID | Control | Evidence Required | SLA |
|---|---|---|---|---|
| 1 | CTRL-01 | Feed Completeness | All expected bank statement files received and parsed | Before LLM turn 1 |
| 2 | CTRL-02 | FX Accuracy | Month-end spot rate from CurrencyLayer only; no LLM memory | At variance calculation |
| 3 | CTRL-03 | AR Matching Threshold | AR variance within configured tolerance | Before auto-certify |
| 4 | CTRL-04 | Tax Review Gate | Country-specific tax refund keywords checked; flag set | Before certification |
| 5 | CTRL-05 | Equity Data Access Logging | Every restricted-account read in immutable audit log | Real-time |
| 6 | CTRL-06 | Unmatched-Item SLA | All unmatched items resolved or escalated | Within defined SLA window |
| 7 | CTRL-07 | Structured Memo Standard | Every JE has memo > 20 chars with specific GL error citation | At JE creation |
| 8 | CTRL-08 | Duplicate Posting Check | No duplicate transaction IDs in reconciliation window | Before VIL creation |
| 9 | CTRL-09 | Variance Materiality Gate | All items > $5,000 reviewed by Senior Accountant | Before certify |
| 10 | CTRL-10 | Reconciliation Platform Upload | BlackLine receives full supporting document package | End of run |

Every `DecisionRecord` and VIL must carry the relevant `sox_control_id` from this table.

---

## 9. HITL Rules

These actions **always** require explicit human approval and can **never** be auto-executed:

| Action | Reason |
|---|---|
| `certification_confirm` | Financial close — irreversible |
| `journal_entry_post` | ERP write — financial commitment |
| `fx_rate_override` | Audit control — must be justified |
| `equity_account_access` | Restricted data — access logging required |
| `variance_above_materiality` | Any single variance > $5,000 USD |

---

## 10. Data Authority & Grounding Rules

| Tier | Sources | Certifiable? |
|---|---|---|
| 1 (highest) | ERP GL system-of-record, bank direct statements | YES |
| 2 | Treasury workpapers, prior reconciliations | NO |
| 3 | OCR'd scanned PDFs, manual email attachments | NO — never auto-certify |

- Only certify from **Tier 1** priced inventory.
- When tiers conflict, **Tier 1 wins**.
- FX rates: deterministic API lookup only (CurrencyLayer). **Never** use LLM memory for rates.

---

## 11. Code Quality Standards

- **Python with type hints everywhere.** Pydantic for all data structures crossing boundaries. `TypedDict` for LangGraph state.
- **`Decimal` for all monetary values.** Never `float` for financial data.
- **`snake_case`** for functions/variables, **`PascalCase`** for classes, **`UPPER_SNAKE_CASE`** for constants.
- **No `any` types.** Use `Unknown` / narrow at boundaries.
- **Functions ≤ 40 lines.** Max nesting depth: 3.
- **Formatter**: `ruff`. Run before every commit.
- **Prompts**: stored as named constants or YAML config, never inline string concatenation. Version prompts.
- **Comments**: WHY not WHAT. No commented-out code.

---

## 12. Error Handling & Resilience

- **Retry policy** (transient — 429, 503, timeouts): exponential backoff with jitter, start 1s, cap 60s, max 5 retries. Use `tenacity`.
- **Circuit breaker**: after N consecutive failures, stop calling downstream for cooling period.
- **Graceful degradation**: non-critical outage → mark DEGRADED, continue. ERP GL DOWN → refuse to certify, abort.
- **All retries must be idempotent.** Verify state before retrying any side-effecting call.
- **Transactions**: use sagas with compensating transactions. Never distributed locks.
- **Error responses**: HTTP status, machine-readable code, human-readable message, request ID. Never expose stack traces or DB schema.

---

## 13. Approved Third-Party Tools

| Module | Approved Tools |
|---|---|
| bootstrap | pydantic-settings, msal, workalendar, httpx, tenacity, structlog, Azure Key Vault |
| prompt | Anthropic Python SDK (prompt caching), tiktoken, LlamaIndex, Pydantic, Qdrant |
| memory | LangGraph, Neo4j Python Driver, Qdrant, pgvector, Amadeus Flight Offers Price (→ ERP analogue) |
| messaging | Temporal Python SDK, langgraph-checkpoint-postgres, psycopg3, MinIO, tiktoken, Redis |
| security | NeMo Guardrails, Pydantic, LangKit, Presidio, DeepEval, AWS Secrets Manager |
| tools | LangGraph, MCP, Pydantic, BlackLine API, SAP BTP SDK |
| execution | pydantic-ai, LangGraph, instructor, Temporal, Great Expectations |
| routing | LiteLLM, FastText, Redis, Pydantic, Presidio, Portkey |
| observability | opentelemetry-python, Pydantic, Honeycomb or Datadog, AWS S3 Object Lock |
| evaluation | Promptfoo, DeepEval, LangSmith, Ragas, Pydantic |
| coordination | LangGraph, Temporal, LangGraph Checkpointer, BlackLine API, MCP |

Use only tools from this list per module unless the user explicitly approves otherwise.

---

## 14. Model IDs

Use only real, current model identifiers. Never guess or use deprecated strings.

- **Primary**: `claude-sonnet-4-6` (Anthropic)
- **Routing fallback**: `claude-haiku-4-5-20251001` for classification tasks
- Confirm with user before hard-coding any model ID.

---

## 15. Open Items (Must Resolve Before Go-Live)

These are unresolved business decisions from the spec. The `DomainProfile.load()` **must fail-fast at boot** if any of these required config keys are absent — never silently proceed with missing compliance config:

| Open Item | Blocking Module | Resolution Needed |
|---|---|---|
| MDF reimbursement identification logic | `tools` | Define keyword rules or GL account range |
| Employee reimbursement tracker location | `tools` | Confirm file path or API endpoint |
| Country-specific tax refund keywords | `security` + CTRL-04 | Provide keyword list per jurisdiction |
| Chart of accounts for credit-card reclassification | `tools` + `memory` | Update COA mapping file |
| Data retention policy for agent activity logs | `observability` | Define per-country retention (days); SOX mandates 7 years |

Until resolved, implement placeholder config keys that raise `ValueError("Open item not configured: {key}")` at boot.

---

## 16. Runbook (Zero to First Request)

```bash
cp .env.example .env          # configure credentials
docker-compose up -d           # spin up Temporal, Postgres, Redis, MinIO, Neo4j
pip install -e ".[dev]"        # install dependencies
python -m harness.main         # boot the reconciliation agent
# POST /reconcile {"account_id": "ACC-1001"} to trigger first run
```

---

## 17. Key Risks to Avoid

| Risk | Mitigation |
|---|---|
| LLM auto-certifies a non-zero variance | HITL gate in `security` module, enforced from bootstrap domain profile |
| Stale GL balance certified | Claim graph TTL + pre-certification gate + ERP GL re-ping |
| Double-posting on crash | Idempotency keys (SHA-256) + provider-native `Idempotency-Key` headers |
| Hallucinated FX rate | FX route → CurrencyLayer API only, never LLM memory |
| OCR'd statement auto-certified | Tier 3 source flag blocks auto-certify path |
| Test-env run confirmed as real close | `environment` flag in domain profile; HITL blocks test-env confirmations |
| Hash-chain tampered retroactively | Verify chain before every certification run |
| PII leak in audit logs | Presidio scrubbing before any LLM turn or log write |
| Duplicate VIL on retry | SHA-256 idempotency key on `(run_id, account_id, stage)` |

---

## 18. Financial Data Rules (Non-Negotiable)

- **All monetary values as `decimal.Decimal`** — never `float`. Floating-point rounding = SOX finding.
- **FX rates**: only from CurrencyLayer month-end spot rate API. Never LLM memory or interpolation.
- **Variance arithmetic**: `variance = gl_balance - bank_balance` always. Pydantic v2 `model_validator` asserts this identity on every `ReconciliationResult`.
- **Tier 3 data** (OCR'd PDFs, manual emails) → never triggers auto-certification. Always HITL.
- **Stale GL data**: cash half-life ~90 days. Any balance >1 quarter old → force re-fetch or HITL.
- **JE memo**: every journal entry must have memo >20 chars citing specific GL error. Missing → reject at schema level before any state mutation.
- **Duplicate detection**: dedup by transaction ID within reconciliation window before any VIL creation.
- **`Decimal` precision**: use `decimal.getcontext().prec = 28` for financial calculations.
- **Zero-variance certification**: `variance == Decimal('0')` only (exact); never `abs(variance) < epsilon`.

---

## 19. Definition of Done (Quick Checklist)

Before marking any module complete:

- [ ] Input validation on all external boundaries
- [ ] No hardcoded secrets
- [ ] Error handling with meaningful messages (no stack traces to users)
- [ ] Structured logging in place (no sensitive data)
- [ ] Tests: happy path + primary failure modes
- [ ] DB queries parameterised
- [ ] Timeouts on all external calls
- [ ] Config via environment variables
- [ ] `Decimal` used for all monetary values
- [ ] Audit trail in place for every financial operation
- [ ] Idempotency key on every side-effecting external call
- [ ] Acceptance tests from spec Part 3 all passing
- [ ] For LLM features: token limits checked, structured output validated, costs logged
- [ ] For certifications: HITL gate verified non-bypassable
