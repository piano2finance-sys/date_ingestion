from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import date
import sys
import os

from src.core.db import Database

app = FastAPI(title="Sovereign Financial Intelligence - Enrichment API")
db = Database()

class EnrichmentRequest(BaseModel):
    post_id: str
    asof_time: str
    pit_mode: str  # 'PUBLIC_PIT' or 'SYSTEM_PIT'

@app.get("/enrich", tags=["Enrichment"])
def enrich_post(post_id: str = Query(...), pit_mode: str = Query("PUBLIC_PIT")):
    """
    Enrichment API Contract:
    Input: post_id, pit_mode
    Output: Resolved identifiers, fundamentals, crowd sentiment, and price context
    """
    if pit_mode not in ["PUBLIC_PIT", "SYSTEM_PIT"]:
        raise HTTPException(status_code=400, detail="pit_mode must be PUBLIC_PIT or SYSTEM_PIT")

    # 1. Fetch the post and its mentions
    post = db.fetch_one("SELECT * FROM raw_posts WHERE id = %s", (post_id,))
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
        
    mentions = db.fetch_all("SELECT mention_symbol FROM post_mentions WHERE post_id = %s", (post_id,))
    symbols = [m["mention_symbol"].replace("$", "") for m in mentions]
    
    enrichment_data: Dict[str, Any] = {
        "post_id": post["id"],
        "author": post["author"],
        "content": post["content"],
        "mentions": {}
    }
    
    # 2. For each mention, resolve down the chain
    time_col = "first_seen_utc" if pit_mode == "SYSTEM_PIT" else "source_time_utc"
    
    for symbol in symbols:
        # Resolve Ticker -> FIGI
        hist = db.fetch_one("""
            SELECT figi FROM listing_symbol_history 
            WHERE ticker = %s AND effective_date <= %s
            ORDER BY effective_date DESC LIMIT 1
        """, (symbol, post[time_col]))
        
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
        
        # Get Latest Fundamentals (Simplified Mock for ASOF)
        facts = db.fetch_all("""
            SELECT fact_name, fact_value 
            FROM sec_company_facts 
            WHERE cik = %s AND filed_date <= %s
            # Mocking the handling of SYSTEM vs PUBLIC PIT on downstream tables
        """, (cik, post[time_col].date()))
        
        # Get Institutional Holders
        holdings = db.fetch_all("""
            SELECT f.period_of_report, SUM(h.value) as total_value, SUM(h.ssh_prnamt) as total_shares
            FROM sec_13f_holdings h
            JOIN sec_13f_filings f ON f.accession_number = h.accession_number
            JOIN issuers i ON i.name = h.name_of_issuer -- simplistic linkage
            WHERE i.cik = %s AND f.filing_date <= %s
            GROUP BY f.period_of_report
            ORDER BY f.period_of_report DESC LIMIT 1
        """, (cik, post[time_col].date()))
        
        enrichment_data["mentions"][symbol] = {
            "status": "resolved",
            "identifiers": {
                "figi": figi,
                "cik": cik,
                "name": issuer["name"] if issuer else "Unknown"
            },
            "fundamentals": {f["fact_name"]: float(f["fact_value"]) for f in facts},
            "institutional_holdings": holdings[0] if holdings else None
        }

    return enrichment_data

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
