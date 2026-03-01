import pytest
from src.core.db import Database
from main import main as run_pipeline

def test_pipeline_is_idempotent():
    """
    Test that running the entire pipeline twice results in the exact
    same number of records in the database, proving it is idempotent.
    """
    db = Database()
    
    # We assume the database has already been initialized and it may have data
    # from our manual run. Let's capture the baseline counts.
    def get_counts():
        tables = ["issuers", "listings", "raw_posts", "sec_filings_index", "sec_company_facts", "sec_13f_holdings", "features_daily"]
        counts = {}
        for t in tables:
            res = db.fetch_one(f"SELECT count(*) as c FROM {t}")
            counts[t] = res["c"]
        return counts
        
    # Capture state BEFORE run 1
    counts_before = get_counts()
    
    # Execute Pipeline
    run_pipeline()
    
    # Capture state AFTER run 1
    counts_after_run1 = get_counts()
    
    # Execute Pipeline AGAIN
    run_pipeline()
    
    # Capture state AFTER run 2
    counts_after_run2 = get_counts()
    
    # The counts after run 1 should exactly match counts after run 2
    # Because pulling the exact same mock data twice shouldn't insert new rows.
    for table, count in counts_after_run1.items():
        assert count == counts_after_run2[table], f"Table {table} changed size from {count} to {counts_after_run2[table]} between identical runs!"
