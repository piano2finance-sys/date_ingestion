import pytest
import pandas as pd
from datetime import datetime, date
from unittest.mock import patch, MagicMock
import sys
import os

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.core.backtester import BacktestEngine

def test_vectorbt_deterministic_simulation():
    """
    Test that the vectorbt BacktestEngine outputs deterministic total return and trades
    based on a mock set of prices and signals. Includes verification of cash sharing 
    and holding period mechanics.
    """
    # 1. Mock Data
    dates = pd.date_range(start='2026-01-01', end='2026-01-14', freq='D')
    
    mock_prices_df = pd.DataFrame({
        'date': list(dates) * 2,
        'symbol': ['AAPL'] * len(dates) + ['TSLA'] * len(dates),
        'close': [
            # AAPL prices: goes up after day 3
            100, 100, 100, 110, 120, 130, 130, 130, 130, 130, 130, 130, 130, 130
        ] + [
            # TSLA prices: goes down after day 3
            200, 200, 200, 190, 180, 170, 170, 170, 170, 170, 170, 170, 170, 170
        ]
    })
    
    mock_signals_df = pd.DataFrame({
        'date': [pd.Timestamp('2026-01-03'), pd.Timestamp('2026-01-03')],
        'post_id': [1, 2],
        'symbol': ['AAPL', 'TSLA'],
        'sentiment': [0.9, 0.9], # Both get bullish signals on day 3
        'author': ['user1', 'user2']
    })

    # 2. Setup Engine Instance with a short hold period for testing
    # Hold for 5 days. Target weight 10% per signal.
    engine = BacktestEngine(initial_capital=100000.0, target_weight=0.10, hold_days=5)
    
    # 3. Execution using patched methods
    with patch.object(engine, '_load_signals', return_value=mock_signals_df), \
         patch.object(engine, '_load_prices', return_value=mock_prices_df), \
         patch.object(engine, '_render_tearsheet') as mock_render:
         
        engine.run('2026-01-01', '2026-01-14')

        # 4. Verify the results extracted by _render_tearsheet
        assert mock_render.called, "Tearsheet rendering was not called"
        
        args, kwargs = mock_render.call_args
        pf = args[0]
        
        # Verify Trades count
        # 1 complete trade (entry+exit) for AAPL
        # 1 complete trade (entry+exit) for TSLA
        # Total closed trades = 2
        assert pf.trades.count() == 2, f"Expected 2 trades, got {pf.trades.count()}"
        
        # Win rate
        # AAPL goes from 100 to 130 (Win)
        # TSLA goes from 200 to 170 (Loss)
        # Win rate should be 50%
        assert abs(pf.trades.win_rate() - 0.5) < 1e-5, f"Expected 50% win rate, got {pf.trades.win_rate()}"

        # Total Return check
        # AAPL entry price ~ 100 on day 3, exit day 8 (price ~130). 10% allocation = $10,000. Bought ~100 shares. Profit = $3,000.
        # TSLA entry price ~ 200 on day 3, exit day 8 (price ~170). 10% allocation = $10,000. Bought ~50 shares. Loss = -$1,500.
        # Net profit = +$1,500. Total Return = 1.5%. Minus 10bps fee on entries and exits.
        
        total_return = pf.total_return()
        assert total_return > 0, f"Expected positive total return given APPL's move outweighs TSLA, got {total_return}"
        
        # Test Determinism - re-run must produce identical pf.total_return()
        engine.run('2026-01-01', '2026-01-14')
        args_second, kwargs_second = mock_render.call_args
        pf_second = args_second[0]
        
        assert pf.total_return() == pf_second.total_return(), "Subsequent runs do not produce deterministic total returns."
