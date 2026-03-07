from datetime import datetime, timezone
import hashlib
import json
import uuid

from src.core.db import Database
from src.core.obsidian import ObsidianVault

class FeatureBuilder:
    def __init__(self, db_instance: Database):
        self.db = db_instance
        self.vault = ObsidianVault()
        self.trace_id = str(uuid.uuid4())

    def _hash(self, payload: dict) -> str:
        return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()

    def build_daily_features(self):
        """Compute momentum, volatility, and volume features from daily_prices."""
        print("[FeatureBuilder] Building daily features from price history...")
        now = datetime.now(timezone.utc)

        listings = self.db.fetch_all("SELECT DISTINCT figi FROM daily_prices")
        for lst in listings:
            figi = lst["figi"]

            # Pull last 30 trading days of prices for this FIGI
            prices = self.db.fetch_all("""
                SELECT date, close, volume FROM daily_prices
                WHERE figi = %s
                ORDER BY date DESC
                LIMIT 30
            """, (figi,))

            if len(prices) < 2:
                continue

            closes = [float(p["close"]) for p in prices]
            volumes = [int(p["volume"]) for p in prices]
            latest_date = prices[0]["date"]

            # Momentum: (latest_close / close_20d_ago - 1)
            # Use min(len, 20) to handle fewer than 20 days
            lookback = min(len(closes) - 1, 20)
            momentum_1m = (closes[0] / closes[lookback] - 1) if closes[lookback] > 0 else 0.0

            # Volatility: std dev of daily returns over last 20 days
            returns = []
            for i in range(min(len(closes) - 1, 20)):
                if closes[i + 1] > 0:
                    returns.append(closes[i] / closes[i + 1] - 1)
            if returns:
                mean_ret = sum(returns) / len(returns)
                volatility_20d = (sum((r - mean_ret) ** 2 for r in returns) / len(returns)) ** 0.5
            else:
                volatility_20d = 0.0

            # Volume Surge: today's volume / average volume over last 20 days
            vol_window = volumes[1:21] if len(volumes) > 1 else [1]
            avg_vol = sum(vol_window) / len(vol_window) if vol_window else 1
            volume_surge = volumes[0] / avg_vol if avg_vol > 0 else 1.0

            payload = {"figi": figi, "date": str(latest_date), "m": momentum_1m, "v": volatility_20d, "vs": volume_surge}
            payload_hash = self._hash(payload)

            self.db.execute("""
                INSERT INTO features_daily (figi, date, momentum_1m, volatility_20d, volume_surge, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (figi, date) DO UPDATE SET
                    momentum_1m = EXCLUDED.momentum_1m,
                    volatility_20d = EXCLUDED.volatility_20d,
                    volume_surge = EXCLUDED.volume_surge,
                    trace_id = EXCLUDED.trace_id,
                    payload_sha256 = EXCLUDED.payload_sha256
            """, (figi, latest_date, round(momentum_1m, 4), round(volatility_20d, 4), round(volume_surge, 4), self.trace_id, now, payload_hash))

    def build_fundamentals_asof(self):
        """Populate fundamentals_asof from sec_company_facts (TTM snapshots)."""
        print("[FeatureBuilder] Building fundamentals_asof from SEC facts...")
        now = datetime.now(timezone.utc)

        # Get latest fact per CIK+metric
        facts = self.db.fetch_all("""
            SELECT DISTINCT ON (cik, fact_name)
                cik, fact_name, fact_value, filed_date
            FROM sec_company_facts
            ORDER BY cik, fact_name, filed_date DESC
        """)

        for f in facts:
            payload = {"cik": f["cik"], "metric": f["fact_name"], "date": str(f["filed_date"])}
            payload_hash = self._hash(payload)

            self.db.execute("""
                INSERT INTO fundamentals_asof (cik, asof_date, metric_name, ttm_value, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (cik, asof_date, metric_name) DO UPDATE SET
                    ttm_value = EXCLUDED.ttm_value,
                    trace_id = EXCLUDED.trace_id,
                    payload_sha256 = EXCLUDED.payload_sha256
            """, (f["cik"], f["filed_date"], f["fact_name"], f["fact_value"], self.trace_id, now, payload_hash))

    def build_holdings_crowd(self):
        """Populate holdings_crowd_asof from 13F holdings aggregation."""
        print("[FeatureBuilder] Building holdings_crowd_asof from 13F data...")
        now = datetime.now(timezone.utc)

        crowd = self.db.fetch_all("""
            SELECT h.figi, f.period_of_report as asof_date,
                   COUNT(DISTINCT h.accession_number) as total_holders,
                   SUM(h.ssh_prnamt) as total_shares
            FROM sec_13f_holdings h
            JOIN sec_13f_filings f ON f.accession_number = h.accession_number
            WHERE h.figi IS NOT NULL
            GROUP BY h.figi, f.period_of_report
        """)

        for c in crowd:
            payload = {"figi": c["figi"], "date": str(c["asof_date"])}
            payload_hash = self._hash(payload)

            self.db.execute("""
                INSERT INTO holdings_crowd_asof (figi, asof_date, total_holders, total_shares, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (figi, asof_date) DO UPDATE SET
                    total_holders = EXCLUDED.total_holders,
                    total_shares = EXCLUDED.total_shares,
                    trace_id = EXCLUDED.trace_id,
                    payload_sha256 = EXCLUDED.payload_sha256
            """, (c["figi"], c["asof_date"], c["total_holders"], c["total_shares"], self.trace_id, now, payload_hash))

    def build_company_summaries(self):
        print("[FeatureBuilder] Rendering company summaries to Obsidian...")
        
        companies = self.db.fetch_all("""
            SELECT i.cik, i.name, l.figi, h.ticker
            FROM issuers i
            JOIN listings l ON l.cik = i.cik
            JOIN listing_symbol_history h ON h.figi = l.figi
            WHERE h.end_date IS NULL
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
            
            signals = self.db.fetch_all("""
                SELECT sentiment, count(*) as cnt
                FROM post_signals 
                WHERE mention_symbol = %s
                GROUP BY sentiment
            """, (f"${c['ticker']}",))
            
            content = f"# {c['name']} ({c['ticker']})\n\n"
            content += "## Recent Social Sentiment\n"
            if signals:
                for s in signals:
                    content += f"- Sentiment {s['sentiment']}: {s['cnt']} posts\n"
            else:
                content += "No recent signals.\n"
                
            self.vault.write_company_summary(c["ticker"], frontmatter, content)

    def execute(self):
        self.build_daily_features()
        self.build_fundamentals_asof()
        self.build_holdings_crowd()
        self.build_company_summaries()

if __name__ == "__main__":
    builder = FeatureBuilder(Database())
    builder.execute()
