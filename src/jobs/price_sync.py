import time
from datetime import datetime, timezone
from src.core.job_base import JobBase
from src.core.db import Database
import yfinance as yf

class PriceSyncJob(JobBase):
    def __init__(self, db_instance: Database):
        super().__init__("Market Pricing Sync", db_instance)
        self.plan_data = {}

    def plan(self, custom_period=None) -> None:
        print("Planning daily market pricing sync...")
        # Get all unique active tickers from the database
        active_listings = self.db.fetch_all("""
            SELECT lsh.ticker, lsh.figi, i.cik
            FROM listing_symbol_history lsh
            JOIN listings l ON l.figi = lsh.figi
            JOIN issuers i ON i.cik = l.cik
            WHERE lsh.end_date IS NULL
        """)
        self.plan_data = {
            "tickers": active_listings,
            "period": custom_period if custom_period else "3mo" # pull last 3 months by default
        }

    def pull_raw(self) -> list[dict]:
        print(f"Pulling OHLCV pricing data via yfinance for period {self.plan_data['period']}...")
        tickers = self.plan_data["tickers"]
        period = self.plan_data["period"]
        raw_prices = []
        
        for record in tickers:
            ticker = record["ticker"]
            try:
                # yfinance returns a pandas DataFrame
                ticker_obj = yf.Ticker(ticker)
                hist = ticker_obj.history(period=period)
                
                for date, row in hist.iterrows():
                    raw_prices.append({
                        "figi": record["figi"],
                        "ticker": ticker,
                        "date": date.strftime("%Y-%m-%d"),
                        "open": float(row["Open"]),
                        "high": float(row["High"]),
                        "low": float(row["Low"]),
                        "close": float(row["Close"]),
                        "volume": int(row["Volume"])
                    })
            except Exception as e:
                print(f"WARNING: Failed to fetch pricing for {ticker}: {e}")
                
            # sleep briefly to avoid hitting rate limits
            time.sleep(0.5)
            
        return raw_prices

    def normalize(self, raw_data: list[dict]) -> list[dict]:
        # yfinance data is already relatively clean, pass right through
        return raw_data

    def load(self, normalized_data: list[dict]):
        print(f"[{self.job_name}] Loading {len(normalized_data)} price records into database...")
        now = datetime.now(timezone.utc)
        
        for data in normalized_data:
            payload_hash = self.generate_hash(data)
            
            # Upsert pricing data
            self.db.execute("""
                INSERT INTO daily_prices (figi, date, open, high, low, close, volume, trace_id, first_seen_utc, payload_sha256)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (figi, date) DO UPDATE SET
                    open = EXCLUDED.open,
                    high = EXCLUDED.high,
                    low = EXCLUDED.low,
                    close = EXCLUDED.close,
                    volume = EXCLUDED.volume,
                    payload_sha256 = CASE 
                        WHEN daily_prices.close != EXCLUDED.close THEN EXCLUDED.payload_sha256 
                        ELSE daily_prices.payload_sha256 
                    END
            """, (data["figi"], data["date"], data["open"], data["high"], data["low"], data["close"], data["volume"], self.trace_id, now, payload_hash))
            
            self.records_processed += 1

    def render_evidence(self) -> None:
        pass

    def execute(self, custom_period=None) -> None:
        """Run the full deterministic job lifecycle."""
        try:
            self.start_run()
            
            self.plan(custom_period=custom_period)
            
            raw_data = self.pull_raw()
            if not raw_data:
                print(f"[{self.job_name}] No new data to process.")
                self.complete_run()
                return

            normalized_data = self.normalize(raw_data)
            self.load(normalized_data)
            self.render_evidence()
            self.emit()
            
            self.complete_run()
        except Exception as e:
            print(f"[{self.job_name}] Error executing job: {e}")
            self.complete_run(error=e)
            raise

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Sync external market pricing data to daily_prices.")
    parser.add_argument("--period", help="yfinance period to pull (e.g. '1d', '3mo', '1y', 'max'). Default is '3mo'.")
    args = parser.parse_args()

    db = Database()
    job = PriceSyncJob(db)
    job.execute(custom_period=args.period)
