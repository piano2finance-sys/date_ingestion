from typing import Dict, Any, List
from datetime import datetime, timezone

from src.core.job_base import JobBase
from src.core.obsidian import ObsidianVault

class Sync13FJob(JobBase):
    def __init__(self, db_instance):
        super().__init__("13F Sync", db_instance)
        self.vault = ObsidianVault()
        self._evidence_cache: List[Dict[str, Any]] = []

    def plan(self) -> None:
        print(f"[{self.job_name}] Planning 13F Institutional Holdings sync...")

    def pull_raw(self) -> List[Dict[str, Any]]:
        import requests
        import xml.etree.ElementTree as ET
        
        print(f"[{self.job_name}] Pulling 13F Institutional Holdings sync from SEC...")
        
        headers = {
            "User-Agent": "SovereignFinancialIntelligence/1.0 (contact@example.com)"
        }
        
        # BlackRock CIK for testing
        test_cik = "0001364742" 
        
        try:
            # 1. Get recent submissions to find the latest 13F-HR
            sub_url = f"https://data.sec.gov/submissions/CIK{test_cik}.json"
            sub_resp = requests.get(sub_url, headers=headers)
            sub_resp.raise_for_status()
            
            filings = sub_resp.json().get("filings", {}).get("recent", {})
            
            accession_number = None
            filing_date = None
            report_date = None
            
            if "form" in filings:
                for i, form in enumerate(filings["form"]):
                    if form == "13F-HR":
                        accession_number = filings["accessionNumber"][i]
                        filing_date = filings["filingDate"][i]
                        report_date = filings["reportDate"][i]
                        break
                        
            if not accession_number:
                return []
                
            # 2. Fetch the directory index.json to find the actual XML InfoTable name
            acc_no_dashes = accession_number.replace("-", "")
            index_url = f"https://www.sec.gov/Archives/edgar/data/{int(test_cik)}/{acc_no_dashes}/index.json"
            index_resp = requests.get(index_url, headers=headers)
            
            xml_filename = None
            if index_resp.status_code == 200:
                directory = index_resp.json().get("directory", {})
                for item in directory.get("item", []):
                    name = item.get("name", "").lower()
                    if name.endswith(".xml") and ("infotable" in name or "form13f" in name):
                        # Some heuristics: we want the XML that isn't the primary doc if possible, or matches "info"
                        # Often primary is primary_doc.xml and the table is form13fInfoTable.xml
                        if "primary" not in name:
                            xml_filename = item.get("name")
                            break
            
            if not xml_filename:
                # Fallback to a common name if index fails or is missing
                xml_filename = "form13fInfoTable.xml"
                
            xml_url = f"https://www.sec.gov/Archives/edgar/data/{int(test_cik)}/{acc_no_dashes}/{xml_filename}"
            xml_resp = requests.get(xml_url, headers=headers)
            xml_resp.raise_for_status()
            
            holdings: List[Dict[str, Any]] = []
            
            root = ET.fromstring(xml_resp.content)
            # The namespace is usually something like {http://www.sec.gov/edgar/document/thirteenf/informationtable}
            # We can strip namespaces for easier parsing
            for elem in root.iter():
                if '}' in elem.tag:
                    elem.tag = elem.tag.split('}', 1)[1]
                    
            for info in root.findall('.//infoTable'):
                issuer = info.find('nameOfIssuer')
                title = info.find('titleOfClass')
                cusip = info.find('cusip')
                value = info.find('value')
                shrs = info.find('.//sshPrnamt')
                shrs_type = info.find('.//sshPrnamtType')
                
                if issuer is not None and cusip is not None:
                    v_text = value.text if value is not None else "0"
                    s_text = shrs.text if shrs is not None else "0"
                    holdings.append({
                        "cusip": cusip.text,
                        "name_of_issuer": issuer.text,
                        "title_of_class": title.text if title is not None else "COM",
                        # SEC values are often in thousands. Keep as reported (int).
                        "value": int(float(v_text or 0)),
                        "ssh_prnamt": int(float(s_text or 0)),
                        "ssh_prnamt_type": shrs_type.text if shrs_type is not None else "SH"
                    })
                    
                    if len(holdings) >= 200: # Increase limit to a reasonable number
                        break
                        
            return [{
                "accession_number": accession_number,
                "period_of_report": report_date or "2024-03-31",
                "filing_date": filing_date,
                "holdings": holdings,
                "cik": test_cik
            }]
            
        except requests.exceptions.HTTPError as e:
            print(f"[{self.job_name}] HTTP error fetching 13F: {e}")
            return []
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"[{self.job_name}] Error fetching 13F: {e}")
            return []

    def normalize(self, raw_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        from src.core.llm import llm

        for filing in raw_data:
            holdings = filing.get("holdings", [])
            if not holdings:
                filing["summary"] = f"13F-HR filed, no holdings parsed"
                continue

            # Build a concise snapshot of top holdings for LLM
            sorted_h = sorted(holdings, key=lambda h: h.get("value", 0), reverse=True)
            top_10 = sorted_h[:10]
            total_value = sum(h.get("value", 0) for h in holdings)
            snapshot = ", ".join(f"{h['name_of_issuer']} (${h['value']:,}k)" for h in top_10)

            if llm.available:
                try:
                    from pydantic import BaseModel, Field

                    class HoldingsSummary(BaseModel):
                        summary: str = Field(description="One-sentence summary of the institutional portfolio's top positions and notable characteristics.")

                    result = llm.extract(
                        response_model=HoldingsSummary,
                        text=f"13F filing for CIK {filing['cik']}, period {filing.get('period_of_report','')}\n"
                             f"Total holdings: {len(holdings)}, total value: ${total_value:,}k\n"
                             f"Top 10: {snapshot}",
                        system_prompt="You are an institutional equity analyst. Summarize this 13F filing's portfolio in one sentence.",
                    )
                    filing["summary"] = result.summary
                except Exception as e:
                    print(f"[{self.job_name}] LLM summary failed: {e}")
                    filing["summary"] = f"13F: {len(holdings)} holdings, ${total_value:,}k total. Top: {snapshot}"
            else:
                filing["summary"] = f"13F: {len(holdings)} holdings, ${total_value:,}k total. Top: {snapshot}"

        return raw_data

    def load(self, normalized_data: List[Dict[str, Any]]) -> None:
        self._evidence_cache = normalized_data  # Cache for render_evidence
        now = datetime.now(timezone.utc)
        
        for data in normalized_data:
            payload_hash = self.generate_hash(data)
            
            # Make sure the issuer exists for FK constraints
            self.db.execute("""
                INSERT INTO issuers (cik, name, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (cik) DO NOTHING
            """, (data["cik"], "13F Issuer", self.trace_id, now, payload_hash))
            
            # Make sure we have a filing index record 
            self.db.execute("""
                INSERT INTO sec_filings_index (accession_number, cik, form_type, filed_date, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (accession_number) DO NOTHING
            """, (data["accession_number"], data["cik"], "13F-HR", data["filing_date"], self.trace_id, now, payload_hash))
            
            # Insert the 13F specific filing metadata
            self.db.execute("""
                INSERT INTO sec_13f_filings (accession_number, period_of_report, filing_date, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (accession_number) DO NOTHING
            """, (data["accession_number"], data["period_of_report"], data["filing_date"], self.trace_id, now, payload_hash))
            
            # Insert the holdings
            for holding in data.get("holdings", []):
                self.db.execute("""
                    INSERT INTO sec_13f_holdings (accession_number, cusip, name_of_issuer, title_of_class, value, ssh_prnamt, ssh_prnamt_type, trace_id, first_seen_utc, payload_sha256)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT ON CONSTRAINT uq_13f_holding DO NOTHING
                """, (data["accession_number"], holding["cusip"], holding["name_of_issuer"], holding["title_of_class"], holding["value"], holding["ssh_prnamt"], holding["ssh_prnamt_type"], self.trace_id, now, payload_hash))
            
            self.records_processed += 1

    def render_evidence(self) -> None:
        print(f"[{self.job_name}] Rendering 13F evidence to Obsidian...")
        for filing in self._evidence_cache:
            acc = filing["accession_number"].replace("-", "_")
            filename = f"13f_{acc}.md"
            holdings = filing.get("holdings", [])
            sorted_h = sorted(holdings, key=lambda h: h.get("value", 0), reverse=True)
            total_value = sum(h.get("value", 0) for h in holdings)

            frontmatter = {
                "type": "13f_filing",
                "cik": filing["cik"],
                "period": filing.get("period_of_report", ""),
                "filing_date": filing.get("filing_date", ""),
                "total_holdings": len(holdings),
                "total_value_k": total_value,
                "trace_id": self.trace_id,
            }

            content = f"# 13F-HR — CIK {filing['cik']}\n\n"
            content += f"**Period:** {filing.get('period_of_report', '')} | **Filed:** {filing.get('filing_date', '')}\n\n"

            if filing.get("summary"):
                content += f"**AI Summary:** {filing['summary']}\n\n"

            content += f"**Total:** {len(holdings)} holdings, ${total_value:,}k reported value\n\n"

            # Top 20 holdings table
            content += "## Top Holdings\n\n"
            content += "| Issuer | CUSIP | Value ($k) | Shares | Type |\n"
            content += "|--------|-------|-----------|--------|------|\n"
            for h in sorted_h[:20]:
                content += f"| {h['name_of_issuer']} | {h['cusip']} | {h['value']:,} | {h['ssh_prnamt']:,} | {h['ssh_prnamt_type']} |\n"

            self.vault.write_evidence(filename, frontmatter, content)
