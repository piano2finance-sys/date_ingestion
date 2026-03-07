# Sovereign Financial Intelligence — Layer 1

**Postgres + Obsidian Vault | US Equities | Days–Weeks Horizon | Backtesting-First | Deterministic**

---

## 0. System Overview
**Objective:** Build a deterministic ingestion and evidence layer that pulls social posts, SEC filings, 13F, and prices; normalizes them to canonical identifiers (CIK + FIGI); stores them in Postgres; and renders structured Evidence Cards into an Obsidian Vault. It supports PUBLIC_PIT and SYSTEM_PIT backtesting modes and is fully replayable and idempotent.

## 1. High-Level Architecture
- **External APIs** → Collectors (raw pull)
- **Workspace Raw Archive + Postgres Raw Tables**
- **Deterministic Normalizers** → Postgres Normalized Tables (Authoritative)
- **Feature Builder (Nightly)** → Evidence Renderer → **Obsidian Vault (.md files)**
- **Authoritative Truth:** Postgres
- **Human + Agent Interface:** Obsidian Vault

## 2. Time Semantics (Critical)
Every record supports:
- **A. Public Time (PUBLIC_PIT):** `source_time_utc` (Social), `filed_date` (SEC), `filing_date` (13F), `release_date_utc` (Macro).
- **B. System Time (SYSTEM_PIT):** `first_seen_utc`.
- Backtesters must explicitly select one mode; they should never be mixed implicitly.

## 3. Workspace Specification (Obsidian Vault)
Storage structure includes:
- `raw/`: Immutable archives (JSONL/XML).
- `evidence/`: Deterministically rendered Evidence Cards with YAML frontmatter.
- `companies/`: Per-ticker summaries rendered nightly.
- `master/`, `features/`, `system/`.

## 4. Postgres Schema
Table families:
- **Job + Lineage:** `job_runs`, `dead_letters`.
- **Social:** `raw_posts`, `post_candidates`, `post_mentions`, `post_signals`.
- **Security Master:** `issuers`, `listings`, `listing_symbol_history`.
- **Market:** `daily_prices`.
- **SEC/13F:** `sec_filings_index`, `sec_company_facts`, `sec_13f_filings`, `sec_13f_holdings`.
- **Feature Store:** `features_daily`, `fundamentals_asof`, `holdings_crowd_asof`.

## 5. Required Columns
All tables include: `trace_id`, `first_seen_utc`, `ingested_at_utc`, `payload_sha256`, and the relevant public time field.

## 6. Ingestion Job Specifications
Jobs follow a standard lifecycle: `plan()`, `pull_raw()`, `normalize()`, `load()`, `render_evidence()`, `emit()`.
- **Security Master:** Daily refresh of Ticker→CIK→FIGI mappings.
- **X Collect:** 5-minute heartbeats for social posts.
- **SEC Sync:** Daily discovery of submissions and company facts.
- **13F Sync:** Weekly/Quarterly parsing of holdings (CUSIP → FIGI).

## 7. Feature Store
- **features_daily:** Nightly build of momentum, volatility, and volume features.
- **fundamentals_asof:** TTM financial metrics.
- **holdings_crowd_asof:** Aggregate 13F metadata.

## 8. Enrichment API Contract
- **Input:** `post_id`, `asof_time`, `pit_mode`.
- **Output:** Resolved identifiers, price context, fundamentals, and crowd sentiment with full provenance.

## 9. Determinism + Replay Guarantees
The system must pass replay tests (identical state after dropping derived tables), idempotency tests (no change on second run), and revision tests (logging vendor corrections).

## 10. Testing Pipeline
- **Unit:** Parsing and normalization logic.
- **Integration:** Postgres constraints and PIT anti-leak tests.
- **Golden Path:** End-to-end pipeline run against static fixtures.
- **Replay:** Verification of state consistency.

## 11. Observability
Each job emits `job_runs` metadata, structured counts, and JSON logs. Dead letters store the original payload with a reason and `trace_id` for retries.

## 12. Operational Constraints
- All raw data is archived.
- LLM parsing is permitted ONLY for structurizing chaotic text (e.g., social media mentions, sentiment) via strict schemas (e.g., Pydantic + OpenAI/Instructor). It must be deterministic (temperature=0).
- SQL is the authoritative source for trading decisions.

## 13. Definition of Production-Ready
Complete when both PIT modes work, replay determinism is verified, revision handling is stable, and paper trading matches backtest replays.
