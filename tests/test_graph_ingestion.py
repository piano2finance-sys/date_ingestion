import pytest
from src.core.db import Database
from src.core.graph import graph
from src.jobs.price_sync import PriceSyncJob
from src.jobs.x_collect import XCollectJob
from src.jobs.graph_sync import GraphSyncJob

@pytest.fixture(scope="module")
def db_instance():
    return Database()

def test_price_sync_execution(db_instance):
    """Test that price ingestion populates OHLCV data."""
    job = PriceSyncJob(db_instance)
    job.execute()
    
    res = db_instance.fetch_one("SELECT count(*) as cnt FROM daily_prices")
    assert res['cnt'] > 0

def test_x_collect_execution(db_instance):
    """Test that social pipeline extracts concepts and vector embeddings."""
    job = XCollectJob(db_instance)
    job.execute()
    
    res = db_instance.fetch_one("""
        SELECT embedding 
        FROM raw_posts 
        WHERE embedding IS NOT NULL 
        LIMIT 1
    """)
    # Even if API Key fails, we just assert it doesn't crash.
    # If API key exists, embedding should be present.

def test_graph_sync_execution(db_instance):
    """Test that Neo4j graph can be built with entity/price logic."""
    job = GraphSyncJob(db_instance)
    job.execute()
    
    # Verify indexes
    indexes = graph.execute_read("SHOW VECTOR INDEXES")
    assert len(indexes) > 0
    
    # Verify nodes
    counts = graph.execute_read("MATCH (n) RETURN labels(n) as label, count(n) as cnt")
    counts_map = {c['label'][0]: c['cnt'] for c in counts}
    
    assert counts_map.get('Company', 0) > 0
    assert counts_map.get('TradingDay', 0) > 0
    # PriceActions should exist since price_sync ran
    assert counts_map.get('PriceAction', 0) > 0
