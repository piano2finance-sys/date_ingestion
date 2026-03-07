-- Migration: Add missing constraints and indexes
-- Safe to run on existing database (uses IF NOT EXISTS / catches conflicts)

-- 1. Unique constraint for sec_company_facts (referenced by sec_sync.py)
DO $$ BEGIN
    ALTER TABLE sec_company_facts
        ADD CONSTRAINT uq_company_fact UNIQUE (cik, fact_name, filed_date);
EXCEPTION WHEN duplicate_table THEN
    RAISE NOTICE 'uq_company_fact already exists';
END $$;

-- 2. Unique constraint for sec_13f_holdings (referenced by sync_13f.py)
DO $$ BEGIN
    ALTER TABLE sec_13f_holdings
        ADD CONSTRAINT uq_13f_holding UNIQUE (accession_number, cusip);
EXCEPTION WHEN duplicate_table THEN
    RAISE NOTICE 'uq_13f_holding already exists';
END $$;

-- 3. Unique constraint for post_mentions (idempotency)
DO $$ BEGIN
    ALTER TABLE post_mentions
        ADD CONSTRAINT uq_post_mention UNIQUE (post_id, mention_symbol);
EXCEPTION WHEN duplicate_table THEN
    RAISE NOTICE 'uq_post_mention already exists';
END $$;

-- 4. Unique constraint for post_signals (idempotency)
DO $$ BEGIN
    ALTER TABLE post_signals
        ADD CONSTRAINT uq_post_signal UNIQUE (post_id, mention_symbol);
EXCEPTION WHEN duplicate_table THEN
    RAISE NOTICE 'uq_post_signal already exists';
END $$;

-- 5. Performance indexes for PIT queries
CREATE INDEX IF NOT EXISTS idx_raw_posts_source_time ON raw_posts (source_time_utc);
CREATE INDEX IF NOT EXISTS idx_raw_posts_first_seen ON raw_posts (first_seen_utc);
CREATE INDEX IF NOT EXISTS idx_post_signals_symbol ON post_signals (mention_symbol);
CREATE INDEX IF NOT EXISTS idx_sec_facts_cik_date ON sec_company_facts (cik, filed_date);
CREATE INDEX IF NOT EXISTS idx_listing_history_ticker ON listing_symbol_history (ticker, effective_date);
CREATE INDEX IF NOT EXISTS idx_13f_holdings_cusip ON sec_13f_holdings (cusip);
