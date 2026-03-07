# Decision Diary

Engineering decisions and tradeoffs, in reverse chronological order.

---

## 2026-03-01 — Centralized LLM Connector + Batch API

### Context
Model names (`gpt-4o-mini`, `text-embedding-3-small`) were hardcoded in individual jobs (`x_collect.py`, `news_collect.py`). Swapping models required editing multiple files. Sequential LLM calls hit rate limits on 40+ articles.

### Decisions Made

#### 1. `src/core/llm.py` Singleton Connector
**Decision:** Created `LLMConnector` class with singleton `llm` instance (same pattern as `db.py`/`graph.py`).  
**Why:** Model names configured once at module top (`CHAT_MODEL`, `EMBEDDING_MODEL`). All jobs import `from src.core.llm import llm`. Swap model → one line change.  
**Methods:** `llm.extract()` (sync Pydantic), `llm.embed()`/`llm.embed_json()`, `llm.batch_extract()` (Batch API).

#### 2. Batch API for Bulk Extraction
**Decision:** `news_collect` uses `llm.batch_extract()` — uploads JSONL, polls, parses.  
**Why:** 50% cheaper, no rate limits, processes all 40 articles in one batch instead of 40 sequential calls. `x_collect` stays sync since it processes ~5-10 posts at a time.  
**Tradeoff:** Batch takes ~5-7 min to complete vs ~2 min for sync. Acceptable for a daily pipeline.

#### 3. Structured Output via `response_format` (not Instructor)
**Decision:** Batch API uses OpenAI's native `response_format: json_schema` instead of Instructor.  
**Why:** Instructor requires sync client. Batch API needs raw JSON schema. Both enforce the same structure — just different enforcement points.

---

## 2026-03-01 — Repo Audit: Macro Events + LLM Enrichment Gaps Fixed

### Context
After centralizing LLM into `src/core/llm.py`, audited all 7 jobs, enrichment API, and feature builder. Found 3 gaps: (1) macro events never synced to Neo4j, (2) SEC/13F normalize() were stubs, (3) enrichment API had no macro context.

### Decisions Made

#### 1. MacroEvent Nodes in Neo4j (`graph_sync.py`)
**Decision:** Added `_sync_macro_events()` that creates `MacroEvent` nodes with `IMPACTS_SECTOR`, `IMPACTS_COMPANY`, `INVOLVES_PERSON`, and `OCCURRED_ON` relationships.  
**Why:** Agents querying Neo4j couldn't see macro drivers (tariffs, Fed, geopolitical). Now they can traverse `MacroEvent→Sector→Company` to understand why a stock moved.

#### 2. LLM Filing Summaries (`sec_sync.py`, `sync_13f.py`)
**Decision:** `normalize()` now generates one-sentence summaries via `llm.extract()` using Pydantic models. Falls back to formatted strings if LLM unavailable.  
**Why:** Raw facts (Revenues: $394B) lack context. LLM adds interpretation ("Apple reported $394B revenue, up 8% YoY, signaling iPhone cycle strength").

#### 3. Macro Context in Enrichment API (`enrichment.py`)  
**Decision:** Added per-ticker `macro_context` (top 5 macro events matching the ticker via JSONB `@>` operator) and global `macro_environment` (7-day summary by category/direction).  
**Why:** An agent enriching "$AAPL" now sees micro signals (sentiment, catalyst) AND macro context (tariff impact, Fed direction) in a single API call.

---

## 2026-03-01 — Macro News Event Ingestion

### Context
The pipeline lacked macro-level signals (Fed decisions, CPI, tariffs, geopolitical). Social posts capture micro-signals from individual traders but miss the macro context that moves entire sectors.

### Decisions Made

#### 1. Brave News API over RSS/Scraping
**Decision:** Used Brave News Search API (`api.search.brave.com/res/v1/news/search`).  
**Why:** Returns structured JSON with `page_age` (precise publish timestamp), source metadata, and text snippets. No scraping/parsing needed. Rate limits are generous. API key already available.  
**Tradeoff:** Limited to what Brave indexes. For deeper coverage, could add RSS feeds from specific sources later.

#### 2. Eight Macro Query Themes
**Decision:** Search across: Fed, CPI, GDP, tariffs, geopolitical, jobs, treasury yields, earnings.  
**Why:** These cover the major macro drivers that move markets. Each query returns ~5 articles from the past week, giving ~40 unique events per run.  
**Tradeoff:** Some cross-category overlap (e.g., "Fed rate cut" appears in both monetary policy and inflation queries). URL-based dedup handles this.

#### 3. Dual Extraction: LLM + Keyword Fallback
**Decision:** Uses GPT-4o-mini via Instructor/Pydantic when OPENAI_API_KEY is available; falls back to keyword matching otherwise.  
**Why:** LLM extraction gives precise `affected_tickers`, `affected_sectors`, and `key_figures`. Keyword fallback ensures the job never fails even without API access.

#### 4. URL-Hash as Dedup Key
**Decision:** `id = SHA256(url)[:16]` as the primary key.  
**Why:** Same article won't be re-inserted on subsequent runs. Upsert updates analysis fields but preserves the original `trace_id` (first inserter owns provenance).

### Results
- 40 macro events ingested in first live run
- Categories: MONETARY_POLICY (16), INFLATION (10), TRADE (5), FISCAL (4), LABOR (3), OTHER (2)
- 40 Obsidian evidence cards rendered
- Schema: `macro_events` table in `init.sql`

---

## 2026-03-01 — Full Codebase Audit Against Engineering Spec

### Context
Audited all 13 source files + SQL schema against `engineering_spec.md`. Found 20 bugs across 3 severity levels.

### Decisions Made

#### 1. FIGI Placeholder Strategy
**Decision:** Changed from `BBG{cik[:8]}` to `FIGI_{TICKER}`.  
**Why:** The fake BBG prefix collided with real Bloomberg FIGIs and was untraceable. Ticker-based placeholders let downstream jobs (price_sync, enrichment) resolve the `Ticker→FIGI→CIK` chain. When a real FIGI resolver (e.g., OpenFIGI API) is added later, these get replaced.  
**Tradeoff:** Old BBG rows from previous runs remain in the DB. A future migration should clean those.

#### 2. Idempotency via Unique Constraints (not application-level checks)
**Decision:** Added `UNIQUE(post_id, mention_symbol)` to `post_mentions` and `post_signals`, using `ON CONFLICT` in SQL.  
**Why:** The spec (§9) requires idempotency. Application-level "check then insert" is race-prone. DB constraints are authoritative.  
**Tradeoff:** Required cleaning 166 duplicate rows from each table. Worth it — guarantees correctness.

#### 3. Feature Builder: Real Computation over Mock Values
**Decision:** Replaced hardcoded `(0.05, 0.12, 1.5)` with actual rolling momentum, volatility (std dev of daily returns), and volume surge (ratio to 20-day average).  
**Why:** Agents downstream need real signals to build portfolios. Mock data would produce meaningless trading decisions.  
**Tradeoff:** Computation requires ≥2 price data points per FIGI. Tickers with insufficient history are skipped.

#### 4. Graph Sync: Standard JobBase Lifecycle
**Decision:** Removed custom `execute()` override from `GraphSyncJob`. Now uses `pull_raw→normalize→load` through `JobBase.execute()`.  
**Why:** The override bypassed `job_runs` tracking entirely — `records_processed` was always 0, violating spec §11 observability.  
**Tradeoff:** `pull_raw()` returns a synthetic marker `[{"source": "postgres"}]` since graph sync pulls from Postgres, not external APIs. Slightly inelegant but keeps the lifecycle consistent.

#### 5. Enrichment API: FIGI-based Holdings Join
**Decision:** Replaced `JOIN issuers i ON i.name = h.name_of_issuer` with `WHERE h.figi = %s`.  
**Why:** Name matching is brittle (SEC uses "APPLE INC", 13F uses "Apple Inc."). FIGI resolution is the canonical path per spec §4.  
**Tradeoff:** Requires `sec_13f_holdings.figi` to be populated (currently nullable). Holdings without FIGI→CIK resolution will return `null`.

#### 6. Accession Number Format: Keep Dashes
**Decision:** Removed `.replace("-", "")` from `sec_sync.py`.  
**Why:** `sync_13f.py` keeps dashes. Using different formats made cross-reference via `sec_filings_index.accession_number` impossible.  
**Impact:** Both jobs now produce `0001234567-24-012345` format consistently.

#### 7. Removed Ad-Hoc Files from Root
**Decision:** Deleted `test_graph.py`, `query.py`, `update_schema.py`, `update_schema_v2.py`, `update_schema_v3.py`, `requirements.txt`.  
**Why:** These were one-off development artifacts. Schema changes are now in `init.sql` (for fresh DBs) and `schemas/migrate_001_*.sql` (for existing DBs). Tests live in `tests/`. Dependencies are in `pyproject.toml`.

### Schema Changes
- Added constraints: `uq_company_fact`, `uq_13f_holding`, `uq_post_mention`, `uq_post_signal`
- Added 6 indexes for PIT-query performance
- Migration: `schemas/migrate_001_add_constraints.sql`

### Test Results
20/20 integration tests pass against live Postgres (0.30s). See `tests/test_audit_fixes.py`.

---

## Open Items

- [ ] Replace `FIGI_{TICKER}` placeholders with real FIGIs from OpenFIGI API
- [ ] Clean old `BBG*` rows from `listings` table
- [ ] Populate `sec_13f_holdings.figi` via CUSIP→FIGI resolution
- [ ] Add `fundamentals_asof` population to nightly pipeline run
- [ ] Add tests that use fixtures instead of hitting live APIs
- [ ] Add rate limiting / retry logic to SEC API calls
