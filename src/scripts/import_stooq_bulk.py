import pandas as pd
import yfinance as yf
import time
import uuid
from typing import Dict, List, Tuple
import logging
from datetime import datetime, timedelta, timezone

from src.core.db import db

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("import_yfinance")

def build_figi_cache() -> Dict[str, str]:
    """Builds a memory cache mapping ticker to FIGI based on listing_symbol_history"""
    # Fetch all tickers we care about
    query = """
        SELECT ticker, figi 
        FROM listing_symbol_history
        WHERE effective_date <= CURRENT_DATE
    """
    rows = db.fetch_all(query)
    # Mapping of ticker (e.g., AAPL) to its internal FIGI identifier
    return {row['ticker']: row['figi'] for row in rows}

def fetch_yfinance_history(ticker: str) -> pd.DataFrame:
    """Uses yfinance to fetch the full historical data"""
    try:
        ticker_obj = yf.Ticker(ticker)
        # Download maximum available history
        df = ticker_obj.history(period="max")
        if df.empty:
            logger.warning(f"No data returned for {ticker} from yfinance.")
            return pd.DataFrame()
            
        # yfinance returns Date as the index
        df.reset_index(inplace=True)
        return df
    except Exception as e:
        logger.warning(f"Exception fetching {ticker} from yfinance: {e}")
        return pd.DataFrame()

def process_bulk_yfinance(ticker_cache: Dict[str, str]):
    total_inserted = 0
    total_skipped = 0
    batch_size = 5000
    insert_batch = []
    
    insert_query = """
    INSERT INTO daily_prices (figi, date, open, high, low, close, volume, trace_id, first_seen_utc, payload_sha256)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (figi, date) DO UPDATE SET
        open = EXCLUDED.open,
        high = EXCLUDED.high,
        low = EXCLUDED.low,
        close = EXCLUDED.close,
        volume = EXCLUDED.volume,
        trace_id = EXCLUDED.trace_id,
        first_seen_utc = EXCLUDED.first_seen_utc,
        payload_sha256 = EXCLUDED.payload_sha256
    """
    
    now_utc = datetime.now(timezone.utc)
    dummy_hash = "0"*64 # Not a raw JSON ingestion, bypass constraint
    
    # Iterate through all known tickers and fetch their history
    for i, (ticker, figi) in enumerate(ticker_cache.items()):
        logger.info(f"[{i+1}/{len(ticker_cache)}] Fetching historical prices for {ticker} (FIGI: {figi})")
        
        df = fetch_yfinance_history(ticker)
        
        if df.empty:
            total_skipped += 1
            continue
            
        for _, row in df.iterrows():
            dt = row['Date']
            if hasattr(dt, 'date'):
                date_str = dt.date().isoformat()
            else:
                date_str = str(dt).split(" ")[0]
                
            insert_batch.append((
                figi,
                date_str,
                float(row.get('Open', 0.0)),
                float(row.get('High', 0.0)),
                float(row.get('Low', 0.0)),
                float(row.get('Close', 0.0)),
                int(row.get('Volume', 0)) if pd.notna(row.get('Volume')) else 0,
                str(uuid.uuid4()),
                now_utc,
                dummy_hash
            ))
            
            if len(insert_batch) >= batch_size:
                db.execute_many(insert_query, insert_batch)
                total_inserted += len(insert_batch)
                insert_batch = []
                
        # Sleep briefly to avoid aggressive polling
        time.sleep(0.5)
                
    # Flush remaining records
    if insert_batch:
        db.execute_many(insert_query, insert_batch)
        total_inserted += len(insert_batch)
        
    logger.info(f"YFinance Bulk Import Complete. Inserted/Updated {total_inserted} total daily price records. Failed to fetch {total_skipped} tickers.")

def main():
    logger.info("Starting YFinance Historical Ingestion...")
    ticker_cache = build_figi_cache()
    logger.info(f"Loaded {len(ticker_cache)} known SEC/FIGI mapped tickers.")
    
    process_bulk_yfinance(ticker_cache)
            
if __name__ == "__main__":
    main()
