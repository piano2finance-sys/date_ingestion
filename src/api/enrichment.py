import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel
from typing import Dict, Any, Optional
from datetime import datetime
import json

from src.core.db import Database

app = FastAPI(title="Sovereign Financial Intelligence - Enrichment API")
db = Database()

class EnrichmentRequest(BaseModel):
    post_id: str
    asof_time: str
    pit_mode: str  # 'PUBLIC_PIT' or 'SYSTEM_PIT'

@app.get("/enrich", tags=["Enrichment"])
def enrich_post(
    post_id: str = Query(...),
    pit_mode: str = Query("PUBLIC_PIT"),
    asof_time: Optional[str] = Query(None, description="ISO8601 timestamp for backtesting. Defaults to post time.")
):
    """
    Enrichment API Contract (Spec §8):
    Input: post_id, asof_time, pit_mode
    Output: Resolved identifiers, fundamentals, crowd sentiment, and price context with full provenance.
    """
    if pit_mode not in ["PUBLIC_PIT", "SYSTEM_PIT"]:
        raise HTTPException(status_code=400, detail="pit_mode must be PUBLIC_PIT or SYSTEM_PIT")

    # 1. Fetch the post and its mentions
    post = db.fetch_one("SELECT * FROM raw_posts WHERE id = %s", (post_id,))
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
        
    mentions = db.fetch_all("SELECT mention_symbol FROM post_mentions WHERE post_id = %s", (post_id,))
    symbols = [m["mention_symbol"].replace("$", "") for m in mentions]
    
    # Determine the as-of time: user-provided, or derived from the post itself
    time_col = "first_seen_utc" if pit_mode == "SYSTEM_PIT" else "source_time_utc"
    if asof_time:
        effective_time = datetime.fromisoformat(asof_time)
    else:
        effective_time = post[time_col]
    
    enrichment_data: Dict[str, Any] = {
        "post_id": post["id"],
        "author": post["author"],
        "content": post["content"],
        "pit_mode": pit_mode,
        "asof_time": effective_time.isoformat(),
        "mentions": {}
    }
    
    # 2. For each mention, resolve down the chain
    for symbol in symbols:
        # Resolve Ticker → FIGI
        hist = db.fetch_one("""
            SELECT figi FROM listing_symbol_history 
            WHERE ticker = %s AND effective_date <= %s
            ORDER BY effective_date DESC LIMIT 1
        """, (symbol, effective_time))
        
        if not hist:
            enrichment_data["mentions"][symbol] = {"status": "unresolved"}
            continue
            
        figi = hist["figi"]
        
        # Get Listing and Issuer CIK
        listing = db.fetch_one("SELECT cik, exchange FROM listings WHERE figi = %s", (figi,))
        if not listing:
            enrichment_data["mentions"][symbol] = {"status": "unresolved_listing", "figi": figi}
            continue
            
        cik = listing["cik"]
        issuer = db.fetch_one("SELECT name FROM issuers WHERE cik = %s", (cik,))
        
        # Get Latest Fundamentals (PIT-safe)
        facts = db.fetch_all("""
            SELECT metric_name, ttm_value 
            FROM fundamentals_asof 
            WHERE cik = %s AND asof_date <= %s
            ORDER BY asof_date DESC
        """, (cik, effective_time.date()))
        
        # Deduplicate to latest per metric
        seen_metrics: dict = {}
        for f in facts:
            if f["metric_name"] not in seen_metrics:
                seen_metrics[f["metric_name"]] = float(f["ttm_value"]) if f["ttm_value"] else None

        # Get price context around the post time
        price_context = db.fetch_one("""
            SELECT date, open, close, high, low, volume
            FROM daily_prices
            WHERE figi = %s AND date <= %s
            ORDER BY date DESC LIMIT 1
        """, (figi, effective_time.date()))
        
        # Get Institutional Holdings (CUSIP→FIGI resolution via 13f_holdings.figi)
        holdings = db.fetch_one("""
            SELECT f.period_of_report, 
                   COUNT(DISTINCT h.accession_number) as num_holders,
                   SUM(h.value) as total_value, 
                   SUM(h.ssh_prnamt) as total_shares
            FROM sec_13f_holdings h
            JOIN sec_13f_filings f ON f.accession_number = h.accession_number
            WHERE h.figi = %s AND f.filing_date <= %s
            GROUP BY f.period_of_report
            ORDER BY f.period_of_report DESC LIMIT 1
        """, (figi, effective_time.date()))
        
        # Get daily features if available
        features = db.fetch_one("""
            SELECT momentum_1m, volatility_20d, volume_surge
            FROM features_daily
            WHERE figi = %s AND date <= %s
            ORDER BY date DESC LIMIT 1
        """, (figi, effective_time.date()))
        
        mention_data: Dict[str, Any] = {
            "status": "resolved",
            "identifiers": {
                "figi": figi,
                "cik": cik,
                "name": issuer["name"] if issuer else "Unknown"
            },
            "fundamentals": seen_metrics,
            "price_context": {
                "date": str(price_context["date"]),
                "close": float(price_context["close"]),
                "volume": int(price_context["volume"])
            } if price_context else None,
            "features": {
                "momentum_1m": float(features["momentum_1m"]) if features and features["momentum_1m"] else None,
                "volatility_20d": float(features["volatility_20d"]) if features and features["volatility_20d"] else None,
                "volume_surge": float(features["volume_surge"]) if features and features["volume_surge"] else None,
            } if features else None,
            "institutional_holdings": {
                "period": str(holdings["period_of_report"]),
                "num_holders": holdings["num_holders"],
                "total_value": int(holdings["total_value"]) if holdings["total_value"] else 0,
                "total_shares": int(holdings["total_shares"]) if holdings["total_shares"] else 0,
            } if holdings else None,
        }

        # Macro events affecting this ticker
        ticker_macro = db.fetch_all("""
            SELECT title, macro_category, impact_direction, 
                   affected_sectors, summary, published_at
            FROM macro_events
            WHERE (affected_tickers::jsonb @> %s::jsonb OR affected_tickers::jsonb @> '"*"'::jsonb)
              AND published_at <= %s
            ORDER BY published_at DESC
            LIMIT 5
        """, (json.dumps([symbol]), effective_time))

        mention_data["macro_context"] = [
            {
                "title": e["title"],
                "category": e["macro_category"],
                "impact": e["impact_direction"],
                "summary": e["summary"],
                "published": e["published_at"].isoformat() if e["published_at"] else None,
            } for e in ticker_macro
        ] if ticker_macro else []

        enrichment_data["mentions"][symbol] = mention_data

    # Global macro environment: recent events across all categories
    recent_macro = db.fetch_all("""
        SELECT macro_category, impact_direction, count(*) as event_count
        FROM macro_events
        WHERE published_at >= %s - interval '7 days'
        GROUP BY macro_category, impact_direction
        ORDER BY event_count DESC
    """, (effective_time,))

    enrichment_data["macro_environment"] = {
        "period": "7d",
        "signals": [
            {"category": m["macro_category"], "direction": m["impact_direction"], "count": m["event_count"]}
            for m in recent_macro
        ]
    } if recent_macro else None

    return enrichment_data

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)

