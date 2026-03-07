import pandas as pd
import vectorbt as vbt
from typing import List, Dict, Any
from datetime import datetime, timedelta

from src.core.db import db
from src.core.obsidian import ObsidianVault

class BacktestEngine:
    def __init__(self, initial_capital: float = 100000.0, target_weight: float = 0.10, hold_days: int = 30):
        self.initial_capital = initial_capital
        self.target_weight = target_weight
        self.hold_days = hold_days
        self.vault = ObsidianVault()

    def run(self, start_date: str, end_date: str) -> None:
        print(f"Running vectorbt backtest from {start_date} to {end_date}...")
        
        # Load raw data
        signals_df = self._load_signals(start_date, end_date)
        prices_df = self._load_prices(start_date, end_date)
        
        if prices_df.empty:
            print("No prices found for backtesting period.")
            return
            
        # Ensure date is datetime type
        prices_df['date'] = pd.to_datetime(prices_df['date'])
        prices_df['close'] = prices_df['close'].astype(float)
        prices_df = prices_df.drop_duplicates(subset=['date', 'symbol'])
        
        # Pivot prices: index=date, columns=symbol
        prices_pivoted = prices_df.pivot(index='date', columns='symbol', values='close')
        # Forward-fill any missing daily prices (vectorbt requirement)
        prices_pivoted = prices_pivoted.ffill()
        
        # Build entries boolean matrix (same shape as prices)
        entries_mask = pd.DataFrame(False, index=prices_pivoted.index, columns=prices_pivoted.columns)
        
        if not signals_df.empty:
            signals_df['date'] = pd.to_datetime(signals_df['date'])
            # Filter to positive sentiment
            bull_signals = signals_df[signals_df['sentiment'] > 0.5]
            
            # Map entries
            for _, row in bull_signals.iterrows():
                dt = row['date']
                sym = row['symbol']
                if sym in entries_mask.columns:
                    # If signal is on a non-trading day, snap to next trading day
                    if dt in entries_mask.index:
                        entries_mask.at[dt, sym] = True
                    else:
                        next_dates = entries_mask.index[entries_mask.index >= dt]
                        if len(next_dates) > 0:
                            entries_mask.at[next_dates[0], sym] = True

        # Create exits by shifting the entries mask by hold_days
        exits_mask = entries_mask.shift(self.hold_days).fillna(False)
        
        # Explicitly cast to prevent vectorbt numba typing errors (pyobject arrays)
        prices_pivoted = prices_pivoted.astype(float)
        entries_mask = entries_mask.astype(bool)
        exits_mask = exits_mask.astype(bool)
        
        # Create vectorbt portfolio
        pf = vbt.Portfolio.from_signals(
            close=prices_pivoted,
            entries=entries_mask,
            exits=exits_mask,
            init_cash=self.initial_capital,
            size=self.target_weight,
            size_type='percent',
            fees=0.001,  # Adding 10bps fee to be slightly realistic
            freq='D',
            cash_sharing=True,
            group_by=True
        )
        
        # Generate Tearsheet Content using vbt properties
        self._render_tearsheet(pf, signals_df, start_date, end_date)

    def _load_signals(self, start_date: str, end_date: str) -> pd.DataFrame:
        query = """
            SELECT 
                DATE(p.source_time_utc) as date,
                s.post_id, 
                REPLACE(s.mention_symbol, '$', '') as symbol, 
                s.sentiment,
                p.author
            FROM post_signals s
            JOIN raw_posts p ON p.id = s.post_id
            WHERE p.source_time_utc >= %s AND p.source_time_utc <= %s
              AND s.sentiment IS NOT NULL
        """
        data = db.fetch_all(query, (start_date, end_date))
        return pd.DataFrame(data)

    def _load_prices(self, start_date: str, end_date: str) -> pd.DataFrame:
        query = """
            SELECT 
                p.date,
                lsh.ticker as symbol,
                p.close
            FROM daily_prices p
            JOIN listing_symbol_history lsh ON lsh.figi = p.figi
            WHERE p.date >= %s AND p.date <= %s
        """
        data = db.fetch_all(query, (start_date, end_date))
        return pd.DataFrame(data)
        
    def _render_tearsheet(self, pf, signals_df: pd.DataFrame, start: str, end: str) -> None:
        total_return = pf.total_return()
        max_drawdown = pf.max_drawdown()
        final_nav = pf.value().iloc[-1]
        
        num_trades = pf.trades.count()
        win_rate = pf.trades.win_rate() if num_trades > 0 else 0.0
        overall_stats = pf.stats()

        content = f"## vectorbt Backtest Configuration\n"
        content += f"- **Strategy:** Social Momentum Wrapper\n"
        content += f"- **Period:** {start} to {end}\n"
        content += f"- **Initial Capital:** ${self.initial_capital:,.2f}\n"
        content += f"- **Target Weight per Signal:** {self.target_weight:.0%}\n"
        content += f"- **Holding Period:** {self.hold_days} days\n\n"
        
        content += "## Performance Summary\n"
        content += f"- **Final NAV:** ${final_nav:,.2f}\n"
        content += f"- **Total Return:** {total_return:.2%}\n"
        content += f"- **Max Drawdown:** {max_drawdown:.2%}\n"
        content += f"- **Win Rate:** {win_rate:.2%}\n"
        content += f"- **Total Trades Executed:** {num_trades}\n"
        content += f"- **Total Signals Processed:** {len(signals_df)}\n\n"
        
        content += "### Detailed VectorBT Stats\n```\n"
        content += str(overall_stats)
        content += "\n```\n"

        frontmatter = {
            "type": "backtest_tearsheet",
            "strategy": "vectorbt_momentum",
            "total_return": float(total_return),
        }
        
        filename = f"backtest_VectorBT_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        self.vault.write_evidence(filename, frontmatter, content)
        print(f"Rendered Tearsheet to {filename}")

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", required=True)
    parser.add_argument("--until", required=True)
    args = parser.parse_args()
    engine = BacktestEngine()
    engine.run(args.since, args.until)
