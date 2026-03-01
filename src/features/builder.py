import pandas as pd
from datetime import datetime, timezone
import uuid

from src.core.db import Database
from src.core.obsidian import ObsidianVault

class FeatureBuilder:
    def __init__(self, db_instance: Database):
        self.db = db_instance
        self.vault = ObsidianVault()
        self.trace_id = str(uuid.uuid4())

    def build_daily_features(self):
        print("[FeatureBuilder] Building daily features...")
        # In a real system, we'd pull price history and calculate rolling metrics.
        # For this spec, we just execute a simple mock insertion.
        now = datetime.now(timezone.utc)
        
        # We find all known FIGIs and mock some momentum data
        listings = self.db.fetch_all("SELECT figi FROM listings")
        for lst in listings:
            self.db.execute("""
                INSERT INTO features_daily (figi, date, momentum_1m, volatility_20d, volume_surge, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, CURRENT_DATE, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (figi, date) DO UPDATE SET
                    momentum_1m = EXCLUDED.momentum_1m,
                    volatility_20d = EXCLUDED.volatility_20d,
                    trace_id = EXCLUDED.trace_id
            """, (lst["figi"], 0.05, 0.12, 1.5, self.trace_id, now, "mockhash"))

    def build_company_summaries(self):
        print("[FeatureBuilder] Rendering company summaries to Obsidian...")
        
        # Get all issuers with their ticker
        companies = self.db.fetch_all("""
            SELECT i.cik, i.name, l.figi, h.ticker
            FROM issuers i
            JOIN listings l ON l.cik = i.cik
            JOIN listing_symbol_history h ON h.figi = l.figi
        """)
        
        for c in companies:
            frontmatter = {
                "type": "company_profile",
                "ticker": c["ticker"],
                "cik": c["cik"],
                "figi": c["figi"],
                "name": c["name"],
                "last_updated": datetime.now(timezone.utc).isoformat()
            }
            
            # Fetch recent social signals
            signals = self.db.fetch_all("""
                SELECT sentiment, count(*) 
                FROM post_signals 
                WHERE mention_symbol = %s
                GROUP BY sentiment
            """, (f"${c['ticker']}",))
            
            content = f"# {c['name']} ({c['ticker']})\n\n"
            content += "## Recent Social Sentiment\n"
            if signals:
                for s in signals:
                    content += f"- Sentiment {s['sentiment']}: {s['count']} posts\n"
            else:
                content += "No recent signals.\n"
                
            self.vault.write_company_summary(c["ticker"], frontmatter, content)

    def execute(self):
        self.build_daily_features()
        self.build_company_summaries()

if __name__ == "__main__":
    builder = FeatureBuilder(Database())
    builder.execute()
