import numpy as np
import pandas as pd
import talib

def _pair_cfg(pair: str, config) -> dict:
    try:
        return getattr(config, 'PAIR_CONFIGS', {}).get(pair, {})
    except Exception:
        return {}


def calculate_indicators(data: pd.DataFrame, pair: str, config) -> dict:
    sma_short_period = 20
    sma_long_period = 50

    sma_short = talib.SMA(data['close'].values, timeperiod=sma_short_period)
    sma_long = talib.SMA(data['close'].values, timeperiod=sma_long_period)

    rsi = talib.RSI(data['close'].values, timeperiod=14)
    macd, signal_line, histogram = talib.MACD(
        data['close'].values, fastperiod=12, slowperiod=26, signalperiod=9
    )
    previous_close = data['close'].iloc[-2] if len(data) > 1 else None

    adx_length = 14
    adx = talib.ADX(
        data['high'].values, data['low'].values, data['close'].values, timeperiod=adx_length
    )

    volume_ma = talib.SMA(data['volume'].values, timeperiod=20)

    bb_period = 20
    upper_band, middle_band, lower_band = talib.BBANDS(
        data['close'].values, timeperiod=bb_period
    )
    # Bollinger width and normalized width (as % of price)
    bb_width = upper_band - lower_band
    bb_width_pct = bb_width / np.maximum(1e-9, data['close'].values)
    sma200 = talib.SMA(data['close'].values, timeperiod=200)

    pair_conf = _pair_cfg(pair, config)
    donchian_period = int(pair_conf.get('DONCHIAN_PERIOD', 30))
    donchian_upper = pd.Series(data['high']).rolling(window=donchian_period).max().values
    donchian_lower = pd.Series(data['low']).rolling(window=donchian_period).min().values
    # Optional shorter Donchian for exits
    donchian_exit_period = int(pair_conf.get('DONCHIAN_EXIT_PERIOD', max(10, donchian_period // 2)))
    donchian_upper_exit = pd.Series(data['high']).rolling(window=donchian_exit_period).max().values
    donchian_lower_exit = pd.Series(data['low']).rolling(window=donchian_exit_period).min().values

    atr_period = int(pair_conf.get('ATR_PERIOD', 14))
    atr = talib.ATR(
        data['high'].values, data['low'].values, data['close'].values, timeperiod=atr_period
    )

    sma_short_previous = talib.SMA(data['close'].values[:-1], timeperiod=sma_short_period)
    sma_long_previous = talib.SMA(data['close'].values[:-1], timeperiod=sma_long_period)
    rsi_previous = talib.RSI(data['close'].values[:-1], timeperiod=14)
    macd_previous, signal_line_previous, histogram_previous = talib.MACD(
        data['close'].values[:-1], fastperiod=12, slowperiod=26, signalperiod=9
    )
    volume_ma_previous = talib.SMA(data['volume'].values[:-1], timeperiod=sma_short_period)
    sma200_previous_val = sma200[-2] if len(sma200) > 1 else np.nan
    hist_prev_val = histogram_previous[-1] if len(histogram_previous) > 0 else np.nan
    sma200_slope = (sma200[-1] - sma200_previous_val) / (sma200_previous_val if sma200_previous_val else 1.0)

    return {
        'pair': pair,
        'current': {
            'sma_short': sma_short[-1],
            'sma_long': sma_long[-1],
            'rsi': rsi[-1],
            'rsi_history': rsi[-6:],
            'macd': (macd[-1], signal_line[-1]),
            'macd_hist': histogram[-1],
            'adx': adx[-1],
            'previous_close': previous_close,
            'close': data['close'].iloc[-1],
            'histogram': histogram[-1],
            'volume': data['volume'].iloc[-1],
            'volume_ma': volume_ma[-1],
            'middle_band': middle_band[-1],
            'bb_width': bb_width[-1],
            'bb_width_pct': bb_width_pct[-1],
            'sma200': sma200[-1],
            'sma200_slope': sma200_slope,
            'donchian_upper': donchian_upper[-1],
            'donchian_lower': donchian_lower[-1],
            'donchian_upper_exit': donchian_upper_exit[-1],
            'donchian_lower_exit': donchian_lower_exit[-1],
            'donchian_width_pct': ((donchian_upper[-1] - donchian_lower[-1]) / max(1e-9, data['close'].iloc[-1])) if len(donchian_upper) > 0 else np.nan,
            'atr': atr[-1],
            'hist_rising': (histogram[-1] > hist_prev_val) if len(histogram) > 1 else True,
        },
        'previous': {
            'sma_short': sma_short_previous[-1],
            'sma_long': sma_long_previous[-1],
            'rsi': rsi_previous[-1],
            'rsi_history': rsi_previous[-6:],
            'macd': (macd_previous[-1], signal_line_previous[-1]),
            'macd_hist': hist_prev_val,
            'bb_width': bb_width[-2] if len(bb_width) > 1 else np.nan,
            'bb_width_pct': bb_width_pct[-2] if len(bb_width_pct) > 1 else np.nan,
            'close': data['close'].iloc[-2],
            'volume_ma': volume_ma_previous[-1],
            'donchian_upper': donchian_upper[-2] if len(donchian_upper) > 1 else np.nan,
            'donchian_lower': donchian_lower[-2] if len(donchian_lower) > 1 else np.nan,
            'donchian_upper_exit': donchian_upper_exit[-2] if len(donchian_upper_exit) > 1 else np.nan,
            'donchian_lower_exit': donchian_lower_exit[-2] if len(donchian_lower_exit) > 1 else np.nan,
            'atr': atr[-2] if len(atr) > 1 else np.nan,
            'sma200': sma200_previous_val,
            'histogram': hist_prev_val,
        },
    }


