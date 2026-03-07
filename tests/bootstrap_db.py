import sys
import os
from datetime import datetime
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from src.core.db import db
now = datetime.now()
db.execute("INSERT INTO issuers (cik, name, first_seen_utc, payload_sha256) VALUES ('0000320193', 'Apple Inc', %s, 'hashapple') ON CONFLICT DO NOTHING", (now,))
db.execute("INSERT INTO listings (figi, cik, exchange, first_seen_utc, payload_sha256) VALUES ('BBG000B9XRY4', '0000320193', 'NASDAQ', %s, 'hashfigiapple') ON CONFLICT DO NOTHING", (now,))
db.execute("INSERT INTO listing_symbol_history (figi, ticker, effective_date, first_seen_utc, payload_sha256) VALUES ('BBG000B9XRY4', 'AAPL', '1980-12-12', %s, 'hashsymabl') ON CONFLICT DO NOTHING", (now,))

db.execute("INSERT INTO issuers (cik, name, first_seen_utc, payload_sha256) VALUES ('0000789019', 'Microsoft Corp', %s, 'hashmsft') ON CONFLICT DO NOTHING", (now,))
db.execute("INSERT INTO listings (figi, cik, exchange, first_seen_utc, payload_sha256) VALUES ('BBG000BPH459', '0000789019', 'NASDAQ', %s, 'hashfigimsft') ON CONFLICT DO NOTHING", (now,))
db.execute("INSERT INTO listing_symbol_history (figi, ticker, effective_date, first_seen_utc, payload_sha256) VALUES ('BBG000BPH459', 'MSFT', '1986-03-13', %s, 'hashsymmsft') ON CONFLICT DO NOTHING", (now,))

db.execute("INSERT INTO issuers (cik, name, first_seen_utc, payload_sha256) VALUES ('0001318605', 'Tesla Inc', %s, 'hashtsla') ON CONFLICT DO NOTHING", (now,))
db.execute("INSERT INTO listings (figi, cik, exchange, first_seen_utc, payload_sha256) VALUES ('BBG000N9MNX3', '0001318605', 'NASDAQ', %s, 'hashfigitsla') ON CONFLICT DO NOTHING", (now,))
db.execute("INSERT INTO listing_symbol_history (figi, ticker, effective_date, first_seen_utc, payload_sha256) VALUES ('BBG000N9MNX3', 'TSLA', '2010-06-29', %s, 'hashsymtsla') ON CONFLICT DO NOTHING", (now,))
print("Bootstrap complete.")
