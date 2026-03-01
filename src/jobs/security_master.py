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
        """Mock external pull of canonical mappings."""
        print(f"[{self.job_name}] Pulling latest ticker/CIK/FIGI mappings...")
        # In a real impl, this would query EDGAR or an API like OpenFIGI.
        self.raw_cache = [
            {"ticker": "AAPL", "cik": "0000320193", "figi": "BBG000B9XRY4", "name": "Apple Inc.", "exchange": "NASDAQ"},
            {"ticker": "MSFT", "cik": "0000789019", "figi": "BBG000BPH459", "name": "Microsoft Corporation", "exchange": "NASDAQ"},
            {"ticker": "TSLA", "cik": "0001318605", "figi": "BBG000N9MNX3", "name": "Tesla, Inc.", "exchange": "NASDAQ"},
        ]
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
