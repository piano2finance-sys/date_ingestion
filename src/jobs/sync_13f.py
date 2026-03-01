from typing import Dict, Any, List
from datetime import datetime, timezone
import uuid
import random

from src.core.job_base import JobBase
from src.core.obsidian import ObsidianVault

class Sync13FJob(JobBase):
    def __init__(self, db_instance):
        super().__init__("13F Sync", db_instance)
        self.vault = ObsidianVault()

    def plan(self) -> None:
        print(f"[{self.job_name}] Planning 13F Institutional Holdings sync...")

    def pull_raw(self) -> List[Dict[str, Any]]:
        # Mock pulling 13F XML filings from EDGAR
        return [
            {
                "accession_number": f"0001086364-24-001002",
                "period_of_report": "2024-03-31",
                "filing_date": datetime.now().strftime("%Y-%m-%d"),
                "holdings": [
                    {
                        "cusip": "037833100", # AAPL
                        "name_of_issuer": "APPLE INC",
                        "title_of_class": "COM",
                        "value": 1500000000,
                        "ssh_prnamt": 8500000,
                        "ssh_prnamt_type": "SH"
                    },
                    {
                        "cusip": "594918104", # MSFT
                        "name_of_issuer": "MICROSOFT CORP",
                        "title_of_class": "COM",
                        "value": 2100000000,
                        "ssh_prnamt": 5000000,
                        "ssh_prnamt_type": "SH"
                    }
                ]
            }
        ]

    def normalize(self, raw_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        return raw_data  # Mock is already clean enough for load

    def load(self, normalized_data: List[Dict[str, Any]]) -> None:
        now = datetime.now(timezone.utc)
        
        for data in normalized_data:
            payload_hash = self.generate_hash(data)
            
            # Make sure the issuer exists for FK constraints
            self.db.execute("""
                INSERT INTO issuers (cik, name, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (cik) DO NOTHING
            """, ("0001086364", "Mock 13F Filer", self.trace_id, now, payload_hash))
            
            # Make sure we have a filing index record 
            self.db.execute("""
                INSERT INTO sec_filings_index (accession_number, cik, form_type, filed_date, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (accession_number) DO NOTHING
            """, (data["accession_number"], "0001086364", "13F-HR", data["filing_date"], self.trace_id, now, payload_hash))
            
            # Insert the 13F specific filing metadata
            self.db.execute("""
                INSERT INTO sec_13f_filings (accession_number, period_of_report, filing_date, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (accession_number) DO NOTHING
            """, (data["accession_number"], data["period_of_report"], data["filing_date"], self.trace_id, now, payload_hash))
            
            # Insert the holdings
            for holding in data.get("holdings", []):
                # We do not have FIGI yet in 13F raw, usually needs resolution via Security Master CUSIP mapping.
                self.db.execute("""
                    INSERT INTO sec_13f_holdings (accession_number, cusip, name_of_issuer, title_of_class, value, ssh_prnamt, ssh_prnamt_type, trace_id, first_seen_utc, payload_sha256)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT ON CONSTRAINT uq_13f_holding DO NOTHING
                """, (data["accession_number"], holding["cusip"], holding["name_of_issuer"], holding["title_of_class"], holding["value"], holding["ssh_prnamt"], holding["ssh_prnamt_type"], self.trace_id, now, payload_hash))
            
            self.records_processed += 1

    def render_evidence(self) -> None:
        pass
