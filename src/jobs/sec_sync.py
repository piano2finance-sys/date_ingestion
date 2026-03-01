from typing import Dict, Any, List
from datetime import datetime, timezone
import uuid

from src.core.job_base import JobBase
from src.core.obsidian import ObsidianVault

class SecSyncJob(JobBase):
    def __init__(self, db_instance):
        super().__init__("SEC Filings Sync", db_instance)
        self.vault = ObsidianVault()

    def plan(self) -> None:
        print(f"[{self.job_name}] Planning SEC sync for recent 10-K, 10-Q, and company facts...")

    def pull_raw(self) -> List[Dict[str, Any]]:
        # Mock pulling SEC RSS or Company Facts API
        return [
            {
                "cik": "0000320193", # AAPL
                "accession_number": f"0000320193-24-001002",
                "form_type": "10-K",
                "filed_date": datetime.now().strftime("%Y-%m-%d"),
                "facts": [
                    {"name": "Revenues", "value": 383285000000},
                    {"name": "NetIncomeLoss", "value": 96995000000}
                ]
            },
            {
                "cik": "0001318605", # TSLA
                "accession_number": f"0001318605-24-001003",
                "form_type": "10-Q",
                "filed_date": datetime.now().strftime("%Y-%m-%d"),
                "facts": [
                    {"name": "Revenues", "value": 25182000000},
                ]
            }
        ]

    def normalize(self, raw_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return raw_data  # Mock is already clean enough for load

    def load(self, normalized_data: List[Dict[str, Any]]) -> None:
        now = datetime.now(timezone.utc)
        
        for data in normalized_data:
            payload_hash = self.generate_hash(data)
            
            # Insert Filing Index
            self.db.execute("""
                INSERT INTO sec_filings_index (accession_number, cik, form_type, filed_date, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (accession_number) DO NOTHING
            """, (data["accession_number"], data["cik"], data["form_type"], data["filed_date"], self.trace_id, now, payload_hash))
            
            # Clean and Insert Facts for that day
            for fact in data.get("facts", []):
                self.db.execute("""
                    INSERT INTO sec_company_facts (cik, fact_name, fact_value, filed_date, trace_id, first_seen_utc, payload_sha256)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT ON CONSTRAINT uq_company_fact DO NOTHING
                """, (data["cik"], fact["name"], fact["value"], data["filed_date"], self.trace_id, now, payload_hash))
            
            self.records_processed += 1

    def render_evidence(self) -> None:
        pass
        
import random
