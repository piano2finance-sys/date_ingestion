from typing import Dict, Any, List
from datetime import datetime, timezone

from src.core.job_base import JobBase
from src.core.obsidian import ObsidianVault

class SecSyncJob(JobBase):
    def __init__(self, db_instance):
        super().__init__("SEC Filings Sync", db_instance)
        self.vault = ObsidianVault()
        self._evidence_cache: List[Dict[str, Any]] = []

    def plan(self) -> None:
        print(f"[{self.job_name}] Planning SEC sync for recent 10-K, 10-Q, and company facts...")

    def pull_raw(self) -> List[Dict[str, Any]]:
        import requests
        print(f"[{self.job_name}] Pulling SEC sync for recent 10-K, 10-Q, and company facts...")
        
        headers = {
            "User-Agent": "SovereignFinancialIntelligence/1.0 (contact@example.com)"
        }
        
        # Test targets
        target_ciks = ["0000320193", "0001318605"]
        raw_data = []
        
        for cik in target_ciks:
            try:
                # 1. Fetch submissions to get latest forms
                sub_url = f"https://data.sec.gov/submissions/CIK{cik}.json"
                sub_resp = requests.get(sub_url, headers=headers)
                sub_resp.raise_for_status()
                
                filings = sub_resp.json().get("filings", {}).get("recent", {})
                
                # Find the most recent 10-K or 10-Q
                accession_number = None
                form_type = None
                filed_date = None
                
                if "form" in filings:
                    for i, form in enumerate(filings["form"]):
                        if form in ["10-K", "10-Q"]:
                            accession_number = filings["accessionNumber"][i]  # Keep dashes to match 13F format
                            form_type = form
                            filed_date = filings["filingDate"][i]
                            break
                            
                if not accession_number:
                    continue
                    
                # 2. Fetch Facts
                facts_url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
                facts_resp = requests.get(facts_url, headers=headers)
                facts_resp.raise_for_status()
                facts_data = facts_resp.json()
                
                us_gaap = facts_data.get("facts", {}).get("us-gaap", {})
                
                extracted_facts = []
                # Simple extraction of a few key metrics if they exist
                for metric in ["Revenues", "NetIncomeLoss", "Assets"]:
                    if metric in us_gaap:
                        # Get the most recent annual fact (often CYxxxx for frame)
                        units = us_gaap[metric].get("units", {})
                        if "USD" in units:
                            facts = units["USD"]
                            # Filter for 10-K (annual) or frame containing "CY"
                            annual_facts = [f for f in facts if f.get("form") in ["10-K", "10-K/A"] or "CY" in str(f.get("frame", ""))]
                            if annual_facts:
                                latest_fact = sorted(annual_facts, key=lambda x: x.get("end", ""))[-1]
                            elif facts:
                                latest_fact = sorted(facts, key=lambda x: x.get("end", ""))[-1]
                            else:
                                continue
                                
                            extracted_facts.append({
                                "name": metric,
                                "value": latest_fact.get("val")
                            })
                            
                raw_data.append({
                    "cik": cik,
                    "accession_number": accession_number,
                    "form_type": form_type,
                    "filed_date": filed_date,
                    "facts": extracted_facts
                })
                
            except Exception as e:
                print(f"[{self.job_name}] Error fetching CIK {cik}: {e}")
                
        return raw_data

    def normalize(self, raw_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        from src.core.llm import llm

        for filing in raw_data:
            facts_text = ", ".join(
                f"{f['name']}: ${f['value']:,.0f}" for f in filing.get("facts", []) if f.get("value")
            )
            if not facts_text:
                filing["summary"] = f"{filing['form_type']} filed {filing['filed_date']}"
                continue

            if llm.available:
                try:
                    from pydantic import BaseModel, Field

                    class FilingSummary(BaseModel):
                        summary: str = Field(description="One-sentence summary of the filing's key financial metrics and their market implications.")

                    result = llm.extract(
                        response_model=FilingSummary,
                        text=f"CIK: {filing['cik']}, Form Type: {filing['form_type']}, Filed: {filing['filed_date']}\nKey facts: {facts_text}",
                        system_prompt="You are a financial analyst. Summarize this SEC filing's key metrics in one sentence for a portfolio manager.",
                    )
                    filing["summary"] = result.summary
                except Exception as e:
                    print(f"[{self.job_name}] LLM summary failed: {e}")
                    filing["summary"] = f"{filing['form_type']} ({filing['filed_date']}): {facts_text}"
            else:
                filing["summary"] = f"{filing['form_type']} ({filing['filed_date']}): {facts_text}"

        return raw_data

    def load(self, normalized_data: List[Dict[str, Any]]) -> None:
        self._evidence_cache = normalized_data  # Cache for render_evidence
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
        print(f"[{self.job_name}] Rendering SEC filing evidence to Obsidian...")
        for filing in self._evidence_cache:
            acc = filing["accession_number"].replace("-", "_")
            filename = f"sec_{filing['form_type'].lower()}_{acc}.md"
            frontmatter = {
                "type": "sec_filing",
                "form_type": filing["form_type"],
                "cik": filing["cik"],
                "filed_date": filing["filed_date"],
                "accession_number": filing["accession_number"],
                "trace_id": self.trace_id,
            }

            content = f"# {filing['form_type']} Filing — CIK {filing['cik']}\n\n"
            content += f"**Filed:** {filing['filed_date']}\n\n"

            if filing.get("summary"):
                content += f"**AI Summary:** {filing['summary']}\n\n"

            facts = filing.get("facts", [])
            if facts:
                content += "## Key Metrics\n\n"
                for fact in facts:
                    val = fact.get('value')
                    if val:
                        content += f"- **{fact['name']}:** ${val:,.0f}\n"

            self.vault.write_evidence(filename, frontmatter, content)
        
