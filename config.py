BINANCE_API_KEY = ''
BINANCE_API_SECRET = ''

INITIAL_DEPOSIT_USDT = 10000
TIMEFRAME = '4h'
TRADING_PAIRS = ['ETH/USDT', 'BTC/USDT']
LOG_LEVEL = 'INFO'

BACKTEST_START = '2025-01-01 00:00:00'
BACKTEST_END = '2025-09-24 23:59:59'

# Visualization / IO
DATA_DIR = 'spot-trading/data'
OUT_BASE_DIR = 'spot-trading/out'

# Pair-specific full configs (strategy thresholds live here)
try:
    from .pair_configs import eth as eth_cfg
    from .pair_configs import btc as btc_cfg
    PAIR_CONFIGS = {
        getattr(eth_cfg, 'PAIR', 'ETH/USDT'): getattr(eth_cfg, 'CONFIG', {}),
        getattr(btc_cfg, 'PAIR', 'BTC/USDT'): getattr(btc_cfg, 'CONFIG', {}),
    }
except Exception:
    PAIR_CONFIGS = {}


