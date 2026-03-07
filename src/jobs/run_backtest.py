import argparse
from datetime import datetime
import sys
import os

from src.core.db import db
from src.core.backtester import BacktestEngine

def main():
    parser = argparse.ArgumentParser(description="Run the end-to-end backtesting pipeline.")
    parser.add_argument("--since", required=True, help="Start date (YYYY-MM-DD)")
    parser.add_argument("--until", required=True, help="End date (YYYY-MM-DD)")
    parser.add_argument("--capital", type=float, default=100000.0, help="Initial capital")
    parser.add_argument("--weight", type=float, default=0.10, help="Target weight per signal (0.0 to 1.0)")
    parser.add_argument("--hold_days", type=int, default=30, help="Number of days to hold position")
    
    args = parser.parse_args()
    
    print("="*60)
    print("Sovereign Financial Intelligence - Backtest Orchestrator")
    print("="*60)
    
    # 1. Verify we have Data
    print("\n[1/3] Verifying Data...")
    signals_count = db.fetch_one("""
        SELECT count(*) as count
        FROM post_signals s
        JOIN raw_posts p ON p.id = s.post_id
        WHERE p.source_time_utc >= %s AND p.source_time_utc <= %s
    """, (args.since, args.until))
    
    prices_count = db.fetch_one("""
        SELECT count(*) as count
        FROM daily_prices
        WHERE date >= %s AND date <= %s
    """, (args.since, args.until))
    
    print(f"-> Found {signals_count['count']} signals in window.")
    print(f"-> Found {prices_count['count']} daily price records in window.")
    
    if signals_count['count'] == 0 or prices_count['count'] == 0:
        print("ERROR: Insufficient data to run backtest. Did you run the backfill and price sync?")
        sys.exit(1)
        
    # 2. Configure Strategy
    print(f"\n[2/3] Configuring Engine: vectorbt(weight={args.weight}, hold={args.hold_days}d)")
    engine = BacktestEngine(initial_capital=args.capital, target_weight=args.weight, hold_days=args.hold_days)
    
    # 3. Run Backtest
    print("\n[3/3] Executing Simulation...")
    try:
        engine.run(args.since, args.until)
        print("\nSUCCESS: Backtest completed. Check Obsidian Vault for Tearsheet.")
    except Exception as e:
        print(f"\nERROR running backtest: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    main()
