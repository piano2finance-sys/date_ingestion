from typing import Dict, Any, List
from datetime import datetime, timezone
import random

from src.core.job_base import JobBase
from src.core.obsidian import ObsidianVault

class SecurityMasterJob(JobBase):
    def __init__(self, db_instance):
        super().__init__("Security Master Sync", db_instance)
        self.vault = ObsidianVault()
        self.raw_cache: List[Dict[str, Any]] = []

    def plan(self) -> None:
        """Determines logic for what symbols to update."""
        print(f"[{self.job_name}] Planning daily security master run...")

    def pull_raw(self) -> List[Dict[str, Any]]:
        """Pull canonical mappings from SEC Company Tickers."""
        print(f"[{self.job_name}] Pulling latest ticker/CIK mappings from SEC...")
        import requests
        
        url = "https://www.sec.gov/files/company_tickers.json"
        headers = {
            "User-Agent": "SovereignFinancialIntelligence/1.0 (contact@example.com)"
        }
        
        response = requests.get(url, headers=headers)
        response.raise_for_status()
        
        data = response.json()
        
        raw_data = []
        # Return only a few top ones right now for speed/testing if needed, or all of them.
        # We'll just ingest all of them. The format is {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}, ...}
        for key, val in data.items():
            cik_str = str(val["cik_str"]).zfill(10) # Pad to 10 digits
            ticker = val["ticker"]
            name = val["title"]
            
            # Since we don't have FIGI natively from SEC, we'll generate a placeholder
            # or rely on AlphaVantage later. For now, generate a deterministic fake FIGI
            # so the DB constraint holds.
            fake_figi = f"BBG{cik_str[:8]}"
            
            raw_data.append({
                "ticker": ticker,
                "cik": cik_str,
                "figi": fake_figi,
                "name": name,
                "exchange": "UNKNOWN" # SEC doesn't specify exchange here
            })
            
            # For this pipeline test we will only process a subset so we don't blow up the DB
            # but ideally it would do all 10,000+
            if len(raw_data) >= 10:
                break
                
        self.raw_cache = raw_data
        return self.raw_cache

    def normalize(self, raw_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return raw_data  # Mock is already clean

    def load(self, normalized_data: List[Dict[str, Any]]) -> None:
        print(f"[{self.job_name}] Loading canonical identifiers into database...")
        now = datetime.now(timezone.utc)
        for data in normalized_data:
            payload_hash = self.generate_hash(data)
            
            # Idempotent Upsert Issuer
            self.db.execute("""
                INSERT INTO issuers (cik, name, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (cik) DO NOTHING
            """, (data["cik"], data["name"], self.trace_id, now, payload_hash))

            # Idempotent Upsert Listing
            self.db.execute("""
                INSERT INTO listings (figi, cik, exchange, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (figi) DO NOTHING
            """, (data["figi"], data["cik"], data["exchange"], self.trace_id, now, payload_hash))

            # Simplistic historical tracking mapping
            self.db.execute("""
                INSERT INTO listing_symbol_history (figi, ticker, effective_date, trace_id, first_seen_utc, payload_sha256)
                SELECT %s, %s, CURRENT_DATE, %s, %s, %s
                WHERE NOT EXISTS (
                    SELECT 1 FROM listing_symbol_history WHERE figi = %s AND ticker = %s AND end_date IS NULL
                )
            """, (data["figi"], data["ticker"], self.trace_id, now, payload_hash, data["figi"], data["ticker"]))
            self.records_processed += 1

    def render_evidence(self) -> None:
        pass # The master list itself doesn't need to generate a new evidence card every day
