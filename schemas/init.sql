-- Job + Lineage
CREATE TABLE job_runs (
    id SERIAL PRIMARY KEY,
    job_name VARCHAR(255) NOT NULL,
    status VARCHAR(50) NOT NULL,
    started_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP WITH TIME ZONE,
    records_processed INTEGER DEFAULT 0,
    error_message TEXT
);

CREATE TABLE dead_letters (
    id SERIAL PRIMARY KEY,
    trace_id VARCHAR(255) NOT NULL,
    payload JSONB NOT NULL,
    reason TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Common columns definition for data tables
-- trace_id VARCHAR(255) NOT NULL,
-- first_seen_utc TIMESTAMP WITH TIME ZONE NOT NULL,
-- ingested_at_utc TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
-- payload_sha256 VARCHAR(64) NOT NULL

-- Social
CREATE TABLE raw_posts (
    id VARCHAR(255) PRIMARY KEY,
    source_time_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    author VARCHAR(255) NOT NULL,
    content TEXT NOT NULL,
    trace_id VARCHAR(255) NOT NULL,
    first_seen_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    ingested_at_utc TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    payload_sha256 VARCHAR(64) NOT NULL
);

CREATE TABLE post_candidates (
    id VARCHAR(255) PRIMARY KEY REFERENCES raw_posts(id),
    is_finance_related BOOLEAN NOT NULL,
    trace_id VARCHAR(255) NOT NULL,
    first_seen_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    ingested_at_utc TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    payload_sha256 VARCHAR(64) NOT NULL
);

CREATE TABLE post_mentions (
    id SERIAL PRIMARY KEY,
    post_id VARCHAR(255) REFERENCES raw_posts(id),
    mention_symbol VARCHAR(50) NOT NULL,
    trace_id VARCHAR(255) NOT NULL,
    first_seen_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    ingested_at_utc TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    payload_sha256 VARCHAR(64) NOT NULL
);

CREATE TABLE post_signals (
    id SERIAL PRIMARY KEY,
    post_id VARCHAR(255) REFERENCES raw_posts(id),
    mention_symbol VARCHAR(50) NOT NULL,
    sentiment DECIMAL(5,2),
    trace_id VARCHAR(255) NOT NULL,
    first_seen_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    ingested_at_utc TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    payload_sha256 VARCHAR(64) NOT NULL
);

-- Security Master
CREATE TABLE issuers (
    cik VARCHAR(20) PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    trace_id VARCHAR(255) NOT NULL,
    first_seen_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    ingested_at_utc TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    payload_sha256 VARCHAR(64) NOT NULL
);

CREATE TABLE listings (
    figi VARCHAR(20) PRIMARY KEY,
    cik VARCHAR(20) REFERENCES issuers(cik),
    exchange VARCHAR(50) NOT NULL,
    trace_id VARCHAR(255) NOT NULL,
    first_seen_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    ingested_at_utc TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    payload_sha256 VARCHAR(64) NOT NULL
);

CREATE TABLE listing_symbol_history (
    id SERIAL PRIMARY KEY,
    figi VARCHAR(20) REFERENCES listings(figi),
    ticker VARCHAR(20) NOT NULL,
    effective_date DATE NOT NULL,
    end_date DATE,
    trace_id VARCHAR(255) NOT NULL,
    first_seen_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    ingested_at_utc TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    payload_sha256 VARCHAR(64) NOT NULL
);

-- Market
CREATE TABLE daily_prices (
    figi VARCHAR(20) REFERENCES listings(figi),
    date DATE NOT NULL,
    open DECIMAL(15,4),
    high DECIMAL(15,4),
    low DECIMAL(15,4),
    close DECIMAL(15,4),
    volume BIGINT,
    trace_id VARCHAR(255) NOT NULL,
    first_seen_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    ingested_at_utc TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    payload_sha256 VARCHAR(64) NOT NULL,
    PRIMARY KEY (figi, date)
);

-- SEC/13F
CREATE TABLE sec_filings_index (
    accession_number VARCHAR(50) PRIMARY KEY,
    cik VARCHAR(20) REFERENCES issuers(cik),
    form_type VARCHAR(20) NOT NULL,
    filed_date DATE NOT NULL,
    trace_id VARCHAR(255) NOT NULL,
    first_seen_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    ingested_at_utc TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    payload_sha256 VARCHAR(64) NOT NULL
);

CREATE TABLE sec_company_facts (
    id SERIAL PRIMARY KEY,
    cik VARCHAR(20) REFERENCES issuers(cik),
    fact_name VARCHAR(255) NOT NULL,
    fact_value DECIMAL(25, 4),
    filed_date DATE NOT NULL,
    trace_id VARCHAR(255) NOT NULL,
    first_seen_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    ingested_at_utc TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    payload_sha256 VARCHAR(64) NOT NULL
);

CREATE TABLE sec_13f_filings (
    accession_number VARCHAR(50) PRIMARY KEY REFERENCES sec_filings_index(accession_number),
    period_of_report DATE NOT NULL,
    filing_date DATE NOT NULL,
    trace_id VARCHAR(255) NOT NULL,
    first_seen_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    ingested_at_utc TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    payload_sha256 VARCHAR(64) NOT NULL
);

CREATE TABLE sec_13f_holdings (
    id SERIAL PRIMARY KEY,
    accession_number VARCHAR(50) REFERENCES sec_13f_filings(accession_number),
    cusip VARCHAR(9) NOT NULL,
    figi VARCHAR(20), -- Can be populated later by Security Master
    name_of_issuer VARCHAR(255) NOT NULL,
    title_of_class VARCHAR(255) NOT NULL,
    value BIGINT NOT NULL,
    ssh_prnamt BIGINT NOT NULL,
    ssh_prnamt_type VARCHAR(20) NOT NULL,
    trace_id VARCHAR(255) NOT NULL,
    first_seen_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    ingested_at_utc TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    payload_sha256 VARCHAR(64) NOT NULL
);

-- Feature Store
CREATE TABLE features_daily (
    figi VARCHAR(20) REFERENCES listings(figi),
    date DATE NOT NULL,
    momentum_1m DECIMAL(15,4),
    volatility_20d DECIMAL(15,4),
    volume_surge DECIMAL(15,4),
    trace_id VARCHAR(255) NOT NULL,
    first_seen_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    ingested_at_utc TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    payload_sha256 VARCHAR(64) NOT NULL,
    PRIMARY KEY (figi, date)
);

CREATE TABLE fundamentals_asof (
    cik VARCHAR(20) REFERENCES issuers(cik),
    asof_date DATE NOT NULL,
    metric_name VARCHAR(255) NOT NULL,
    ttm_value DECIMAL(25,4),
    trace_id VARCHAR(255) NOT NULL,
    first_seen_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    ingested_at_utc TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    payload_sha256 VARCHAR(64) NOT NULL,
    PRIMARY KEY (cik, asof_date, metric_name)
);

CREATE TABLE holdings_crowd_asof (
    figi VARCHAR(20) REFERENCES listings(figi),
    asof_date DATE NOT NULL,
    total_holders INTEGER NOT NULL,
    total_shares BIGINT NOT NULL,
    trace_id VARCHAR(255) NOT NULL,
    first_seen_utc TIMESTAMP WITH TIME ZONE NOT NULL,
    ingested_at_utc TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    payload_sha256 VARCHAR(64) NOT NULL,
    PRIMARY KEY (figi, asof_date)
);
