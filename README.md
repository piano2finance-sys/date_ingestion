# Sovereign Financial Intelligence — Layer 1

Deterministic data ingestion pipeline: social posts, SEC filings, 13F holdings, and market prices → Postgres → Obsidian Vault → Neo4j Knowledge Graph.

## Quick Start

```bash
# 1. Start Postgres (or use local brew install)
docker-compose up -d

# 2. Initialize schema
psql -U trade -d date_ingestion -f schemas/init.sql

# 3. Run the full pipeline
python main.py

# 4. Start enrichment API
python src/api/enrichment.py
# → http://localhost:8000/docs
```

## Project Structure

```
├── main.py                  # Pipeline orchestrator
├── engineering_spec.md      # Authoritative spec
├── schemas/
│   ├── init.sql             # Full DDL (tables, constraints, indexes)
│   └── migrate_001_*.sql    # Incremental migrations
├── src/
│   ├── core/
│   │   ├── db.py            # Postgres connection (singleton)
│   │   ├── job_base.py      # Abstract job lifecycle
│   │   ├── obsidian.py      # Obsidian vault renderer
│   │   └── graph.py         # Neo4j connection (singleton)
│   ├── jobs/
│   │   ├── security_master.py  # Ticker→CIK→FIGI mappings
│   │   ├── x_collect.py        # Twitter/X social posts + LLM extraction
│   │   ├── sec_sync.py         # SEC 10-K/10-Q filings + company facts
│   │   ├── sync_13f.py         # 13F institutional holdings
│   │   ├── price_sync.py       # OHLCV via yfinance
│   │   └── graph_sync.py       # Postgres → Neo4j ontology sync
│   ├── features/
│   │   └── builder.py          # Nightly feature computation
│   └── api/
│       └── enrichment.py       # FastAPI enrichment endpoint
├── tests/
│   ├── test_audit_fixes.py     # Integration tests (20 tests)
│   ├── test_pipeline.py        # Idempotency test
│   └── test_graph_ingestion.py # Graph sync test
└── docs/
    └── decisions.md            # Decision diary
```

## Testing

```bash
python -m pytest tests/ -v
```
