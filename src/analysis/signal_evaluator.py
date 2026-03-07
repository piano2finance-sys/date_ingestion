import sys
import os
import argparse
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta

from src.core.db import db
from src.core.obsidian import ObsidianVault

class SignalEvaluator:
    def __init__(self):
        self.vault = ObsidianVault()

    def evaluate_signals(self, since: str, until: str) -> None:
        """
        Evaluate all post_signals between `since` and `until` leveraging
        PUBLIC_PIT (source_time_utc) semantics to join against daily_prices.
        """
        print(f"Evaluating signals from {since} to {until}...")
        
        # 1. Fetch Signals joined with Post data and Listing/CIK data
        query = """
            SELECT 
                s.post_id, 
                s.mention_symbol as symbol, 
                s.sentiment,
                p.source_time_utc,
                p.author,
                lsh.figi
            FROM post_signals s
            JOIN raw_posts p ON p.id = s.post_id
            -- Try to resolve symbol to FIGI based on point-in-time
            LEFT JOIN listing_symbol_history lsh 
                   ON lsh.ticker = REPLACE(s.mention_symbol, '$', '')
                  AND lsh.effective_date <= p.source_time_utc
            WHERE p.source_time_utc >= %s AND p.source_time_utc <= %s
              AND s.sentiment IS NOT NULL
        """
        
        # In a real system, the LSH join needs more care to get the *latest* effective date
        # For simplicity in this evaluation query, we'll refine the fetch
        raw_signals = db.fetch_all(query, (since, until))
        
        results = []
        for row in raw_signals:
            if not row['figi']:
                continue
                
            signal_date = row['source_time_utc'].date()
            
            # Fetch T+0 (Day of or closest prior day)
            price_t0 = self._get_price(row['figi'], signal_date)
            if not price_t0:
                continue
                
            # Fetch T+1, T+7, T+30
            price_t1 = self._get_price(row['figi'], signal_date + timedelta(days=1))
            price_t7 = self._get_price(row['figi'], signal_date + timedelta(days=7))
            price_t30 = self._get_price(row['figi'], signal_date + timedelta(days=30))
            
            results.append({
                "post_id": row['post_id'],
                "author": row['author'],
                "symbol": row['symbol'],
                "sentiment": float(row['sentiment']),
                "date": signal_date.isoformat(),
                "fwd_1d": (price_t1['close'] / price_t0['close']) - 1.0 if price_t1 else None,
                "fwd_7d": (price_t7['close'] / price_t0['close']) - 1.0 if price_t7 else None,
                "fwd_30d": (price_t30['close'] / price_t0['close']) - 1.0 if price_t30 else None,
            })
            
        self._render_report(results, since, until)
        
    def _get_price(self, figi: str, target_date) -> Optional[Dict[str, Any]]:
        """Get the closest closing price on or just before the target date."""
        return db.fetch_one("""
            SELECT close 
            FROM daily_prices 
            WHERE figi = %s AND date <= %s 
            ORDER BY date DESC LIMIT 1
        """, (figi, target_date))

    def _render_report(self, results: List[Dict[str, Any]], since: str, until: str) -> None:
        if not results:
            print("No signals found to evaluate.")
            return
            
        # Group by author and categorize by Strong Bull, Neutral, Strong Bear
        summary_stats = {
            "total_signals": len(results),
            "strong_bull": [r for r in results if r['sentiment'] > 0.5],
            "strong_bear": [r for r in results if r['sentiment'] < -0.5],
        }
        
        def calc_avg(req_list, field):
            vals = [r[field] for r in req_list if r[field] is not None]
            return sum(vals) / len(vals) if vals else 0.0
            
        def calc_win_rate(req_list, field, is_bullish):
            vals = [r[field] for r in req_list if r[field] is not None]
            if not vals:
                return 0.0
            wins = sum(1 for v in vals if (v > 0 if is_bullish else v < 0))
            return wins / len(vals)
            
        content = f"## Evaluation Window: {since} to {until}\n\n"
        content += f"Total Evaluated Signals: **{summary_stats['total_signals']}**\n\n"
        
        content += "### Strong Bullish Signals (> 0.5 Sentiment)\n"
        content += f"- **Count:** {len(summary_stats['strong_bull'])}\n"
        content += f"- **Avg 1d Return:** {calc_avg(summary_stats['strong_bull'], 'fwd_1d'):.2%}\n"
        content += f"- **Avg 7d Return:** {calc_avg(summary_stats['strong_bull'], 'fwd_7d'):.2%}\n"
        content += f"- **Avg 30d Return:** {calc_avg(summary_stats['strong_bull'], 'fwd_30d'):.2%}\n"
        content += f"- **30d Win Rate:** {calc_win_rate(summary_stats['strong_bull'], 'fwd_30d', True):.2%}\n\n"

        content += "### Strong Bearish Signals (< -0.5 Sentiment)\n"
        content += f"- **Count:** {len(summary_stats['strong_bear'])}\n"
        content += f"- **Avg 1d Return:** {calc_avg(summary_stats['strong_bear'], 'fwd_1d'):.2%}\n"
        content += f"- **Avg 7d Return:** {calc_avg(summary_stats['strong_bear'], 'fwd_7d'):.2%}\n"
        content += f"- **Avg 30d Return:** {calc_avg(summary_stats['strong_bear'], 'fwd_30d'):.2%}\n"
        content += f"- **30d Win Rate:** {calc_win_rate(summary_stats['strong_bear'], 'fwd_30d', False):.2%}\n\n"
        
        # Detailed table (Top 10 max)
        content += "### Sample Signals (Up to 10)\n"
        content += "| Date | Author | Symbol | Sentiment | 30d Return |\n"
        content += "|---|---|---|---|---|\n"
        for r in results[:10]:
            ret_str = f"{r['fwd_30d']:.2%}" if r['fwd_30d'] is not None else "N/A"
            content += f"| {r['date']} | {r['author']} | {r['symbol']} | {r['sentiment']:.2f} | {ret_str} |\n"

        frontmatter = {
            "type": "signal_evaluation",
            "eval_period": f"{since}_to_{until}"
        }
        
        filename = f"signal_evaluation_summary_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        self.vault.write_evidence(filename, frontmatter, content)
        print(f"Rendered evaluation report to {filename}")

def main():
    parser = argparse.ArgumentParser(description="Evaluate historical tweet signals against future prices.")
    parser.add_argument("--since", required=True, help="Start date (YYYY-MM-DD)")
    parser.add_argument("--until", required=True, help="End date (YYYY-MM-DD)")
    
    args = parser.parse_args()
    
    evaluator = SignalEvaluator()
    evaluator.evaluate_signals(args.since, args.until)

if __name__ == "__main__":
    main()
