import sys
import os
import pandas as pd
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from src.core.db import db
from src.core.backtester import BacktestEngine
from src.strategies.social_momentum import SocialMomentumStrategy

# Load signals manually
query = """
    SELECT 
        DATE(p.source_time_utc) as date,
        s.post_id, 
        REPLACE(s.mention_symbol, '$', '') as symbol, 
        s.sentiment,
        p.author
    FROM post_signals s
    JOIN raw_posts p ON p.id = s.post_id
    WHERE p.source_time_utc >= '2026-01-01' AND p.source_time_utc <= '2026-03-01'
        AND s.sentiment IS NOT NULL
"""
data = db.fetch_all(query)
signals_df = pd.DataFrame(data)

print(signals_df.head(10))

strategy = SocialMomentumStrategy(target_weight_per_signal=0.10, hold_days=30)
signals = signals_df.to_dict('records')
print(f"\nEvaluating a day with a signal: {signals[0]['date']}")

target_weights = strategy.generate_target_weights(
    current_date=signals[0]['date'],
    current_holdings={},
    recent_signals=signals,
    price_context={signals[0]['symbol']: {'close': 100.0}}
)

print(f"Target Weights: {target_weights}")
print(f"Active positions: {strategy.active_positions}")
