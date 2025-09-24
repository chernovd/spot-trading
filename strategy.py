import numpy as np


def indicators_ready(indicators: dict, previous_indicators: dict) -> bool:
    necessary = {'macd', 'rsi', 'sma_short', 'sma_long'}
    return necessary.issubset(indicators) and necessary.issubset(previous_indicators)


def _get_pair_cfg(ind_1m: dict, config):
    pair = ind_1m.get('pair') or ''
    all_cfg = getattr(config, 'PAIR_CONFIGS', {})
    return all_cfg.get(pair, {})


def buy_signal_diag(ind_1m: dict, ind_1h: dict, price: float, config):
    current = ind_1m['current']
    prev = ind_1m['previous']
    if not indicators_ready(current, prev):
        return False, {'ready': False}

    # Load per-pair config
    cfg = _get_pair_cfg(ind_1m, config)

    # Regime filter: prefer uptrend or strong momentum
    slope_min = float(cfg.get('SMA200_SLOPE_MIN', 0.0))
    sma200 = current.get('sma200')
    sma200_slope = current.get('sma200_slope', 0.0)
    require_above = bool(cfg.get('REQUIRE_ABOVE_SMA200', False))
    base_up = (sma200 is not None and not np.isnan(sma200) and price > sma200 and sma200_slope >= slope_min)
    momentum_up = (current['macd'][0] > current['macd'][1] and current['adx'] >= float(cfg.get('ADX_MIN', 20)))
    regime_up = (base_up or momentum_up) and (base_up if require_above else True)

    # Optional higher-timeframe (HTF) regime gating (e.g., 1D) — default True for BTC
    use_htf = bool(cfg.get('USE_HTF_REGIME', (ind_1m.get('pair') == 'BTC/USDT')))
    htf_regime_up = True
    if use_htf and isinstance(ind_1h, dict) and 'current' in ind_1h and 'previous' in ind_1h:
        htf_cur = ind_1h['current']
        htf_prev = ind_1h['previous']
        htf_sma200 = htf_cur.get('sma200')
        htf_slope = htf_cur.get('sma200_slope', 0.0)
        htf_base_up = (htf_sma200 is not None and not np.isnan(htf_sma200) and htf_cur.get('close', np.nan) > htf_sma200 and htf_slope >= slope_min)
        htf_mom_up = (htf_cur.get('macd', (0,0))[0] > htf_cur.get('macd', (0,0))[1] and htf_cur.get('adx', 0.0) >= float(cfg.get('ADX_MIN', 20)))
        htf_regime_up = (htf_base_up or htf_mom_up) and (htf_base_up if require_above else True)
        regime_up = regime_up and htf_regime_up

    # Optional daily golden-cross and RSI gating (uses HTF container "ind_1h" which is 1D here)
    use_daily_golden = bool(cfg.get('USE_DAILY_GOLDEN', (ind_1m.get('pair') == 'BTC/USDT')))
    if use_daily_golden and isinstance(ind_1h, dict) and 'current' in ind_1h and 'previous' in ind_1h:
        d_cur = ind_1h['current']
        sma50 = d_cur.get('sma_long')  # in our indicators, sma_long is 50
        sma200_d = d_cur.get('sma200')
        daily_rsi_min = float(cfg.get('DAILY_RSI_MIN', 55))
        daily_rsi_ok = (d_cur.get('rsi', 0.0) >= daily_rsi_min)
        golden_ok = (sma50 is not None and sma200_d is not None and not np.isnan(sma50) and not np.isnan(sma200_d) and sma50 > sma200_d)
        if not (golden_ok and daily_rsi_ok):
            return False, {
                'ready': True,
                'path': 'none',
                'daily_golden_ok': golden_ok,
                'daily_rsi_ok': daily_rsi_ok,
                'daily_rsi_min': daily_rsi_min,
            }

    breakout_ok = False
    atr_pct_ok = False
    rsi_up = False
    don_width_ok = False
    uptrend_ok = False
    atr_buf = 0.0
    if bool(cfg.get('USE_BREAKOUT_STRATEGY', False)):
        don_up_prev = ind_1m['previous'].get('donchian_upper', np.nan)
        don_up_now = current.get('donchian_upper', np.nan)
        atr_now = current.get('atr', np.nan)
        min_atr_pct = float(cfg.get('MIN_ATR_PCT', 0.0))
        atr_pct_ok = (not np.isnan(atr_now) and atr_now / max(1e-9, current['close']) >= min_atr_pct)
        rsi_up = current['rsi'] > ind_1m['previous']['rsi']
        min_width = float(cfg.get('DONCHIAN_WIDTH_MIN_PCT', 0.01))
        don_width_ok = (
            not np.isnan(don_up_now)
            and not np.isnan(current.get('donchian_lower', np.nan))
            and (don_up_now - current['donchian_lower']) / max(1e-9, current['close']) >= min_width
        )
        sma_trend = current.get('sma200')
        if sma_trend is None or np.isnan(sma_trend):
            sma_trend = current.get('sma_long')
        uptrend_ok = (not np.isnan(sma_trend) and current['close'] > sma_trend)
        atr_buf = 0.0 if atr_now is None or np.isnan(atr_now) else atr_now * float(cfg.get('BREAKOUT_ATR_BUFFER_MULT', 0.0))
        breakout_ok = (
            not np.isnan(don_up_prev)
            and not np.isnan(don_up_now)
            and atr_pct_ok
            and rsi_up
            and uptrend_ok
            and don_width_ok
            and current['close'] > don_up_prev + atr_buf
            and current['macd'][0] > current['macd'][1]
            and current['adx'] >= float(cfg.get('ADX_MIN', 20))
        )
        vol_ok = True
        try:
            vol_mult = float(cfg.get('VOL_MA_MULTIPLIER', 1.0))
            vol_ok = current['volume'] >= current['volume_ma'] * vol_mult
        except Exception:
            vol_ok = True
        if regime_up and breakout_ok and vol_ok:
            return True, {
                'ready': True,
                'path': 'breakout',
                'regime_up': regime_up,
                'require_above': require_above,
                'base_up': base_up,
                'momentum_up': momentum_up,
                'htf_regime_up': htf_regime_up,
                'atr_pct_ok': atr_pct_ok,
                'rsi_up': rsi_up,
                'don_width_ok': don_width_ok,
                'uptrend_ok': uptrend_ok,
                'atr_buf': atr_buf,
                'vol_ok': vol_ok,
            }

    # BTC Turtle path: use Donchian breakout without MACD/ADX, gated by HTF regime and width
    if ind_1m.get('pair') == 'BTC/USDT' and bool(cfg.get('USE_TURTLE_STRATEGY', True)):
        don_up_prev = ind_1m['previous'].get('donchian_upper', np.nan)
        don_low_prev = ind_1m['previous'].get('donchian_lower', np.nan)
        don_up_now = current.get('donchian_upper', np.nan)
        width_pct = current.get('donchian_width_pct', np.nan)
        min_width = float(cfg.get('DONCHIAN_WIDTH_MIN_PCT', 0.02))
        atr_now = current.get('atr', np.nan)
        atr_buf = 0.0 if np.isnan(atr_now) else atr_now * float(cfg.get('BREAKOUT_ATR_BUFFER_MULT', 0.1))
        # Entry when close breaks above previous upper with sufficient channel width and HTF regime up
        turtle_ok = (
            not np.isnan(don_up_prev)
            and not np.isnan(don_up_now)
            and not np.isnan(width_pct)
            and width_pct >= min_width
            and regime_up
            and price > don_up_prev + atr_buf
        )
        if turtle_ok:
            return True, {
                'ready': True,
                'path': 'btc_turtle',
                'htf_regime_up': htf_regime_up,
                'don_width_ok': width_pct >= min_width,
                'atr_buf': atr_buf,
            }

    vol_ok = True
    try:
        vol_ok = current['volume'] >= current['volume_ma'] * float(cfg.get('VOL_MA_MULTIPLIER', 1.0))
    except Exception:
        vol_ok = True

    # Momentum path with hysteresis (use RSI_ENTER)
    rsi_enter = float(cfg.get('RSI_ENTER', 55))
    # Accept both naming variants for config
    use_momentum = bool(cfg.get('USE_MOMENTUM_ENTRY', cfg.get('USE_MOMENTUM_STRATEGY', True)))
    momentum_ok = (
        use_momentum
        and regime_up
        and current.get('hist_rising', True)
        and current['macd'][0] > current['macd'][1]
        and price > current['middle_band']
        and current['rsi'] >= rsi_enter
        and current['adx'] >= float(cfg.get('ADX_MIN', 20))
        and vol_ok
    )
    if momentum_ok:
        return True, {
            'ready': True,
            'path': 'momentum',
            'regime_up': regime_up,
            'require_above': require_above,
            'base_up': base_up,
            'momentum_up': momentum_up,
            'vol_ok': vol_ok,
            'rsi_enter': rsi_enter,
        }

    # Squeeze-breakout path: BB width contraction then expansion with upper-band break
    use_squeeze = bool(cfg.get('USE_SQUEEZE_BREAKOUT', True))
    if use_squeeze:
        bbw_now = current.get('bb_width_pct', np.nan)
        bbw_prev = prev.get('bb_width_pct', np.nan)
        bbw_min = float(cfg.get('SQUEEZE_WIDTH_MIN', 0.01))
        bbw_max = float(cfg.get('SQUEEZE_WIDTH_MAX', 0.06))
        # contraction then expansion and price closing above middle band
        squeeze_ok = (
            not np.isnan(bbw_now) and not np.isnan(bbw_prev)
            and bbw_prev <= bbw_min and bbw_now >= min(bbw_max, bbw_prev * 1.5)
            and price > current.get('middle_band', np.nan)
        )
        # Break above previous upper or current upper (looser)
        don_up_prev = ind_1m['previous'].get('donchian_upper', np.nan)
        upper_band_break = (price > max(don_up_prev, current.get('donchian_upper', np.nan)))
        if regime_up and squeeze_ok and upper_band_break and vol_ok:
            return True, {
                'ready': True,
                'path': 'squeeze',
                'squeeze_ok': squeeze_ok,
                'bbw_now': bbw_now,
                'bbw_prev': bbw_prev,
                'upper_band_break': upper_band_break,
                'regime_up': regime_up,
            }

    # Bottom-reversal path: detect local bottom and quick reclaim to participate in early growth
    use_bottom = bool(cfg.get('USE_BOTTOM_REVERSAL', False))
    if use_bottom:
        bottom_rsi_max = float(cfg.get('BOTTOM_RSI_MAX', 35))
        bottom_rsi_reclaim = float(cfg.get('BOTTOM_RSI_RECLAIM', 48))
        use_middle_reclaim = bool(cfg.get('BOTTOM_USE_MIDDLE_RECLAIM', True))
        rsi_from_oversold = (prev.get('rsi', np.nan) <= bottom_rsi_max and current.get('rsi', 100.0) >= bottom_rsi_reclaim)
        hist_rising = bool(current.get('hist_rising', True))
        above_reclaim_line = True
        if use_middle_reclaim:
            mb = current.get('middle_band', np.nan)
            above_reclaim_line = (not np.isnan(mb) and price > mb)
        # Allow bottom path even if below SMA200 to avoid missing early trend, but require HTF regime ok if configured
        bottom_ok = rsi_from_oversold and hist_rising and above_reclaim_line and vol_ok
        if bottom_ok:
            return True, {
                'ready': True,
                'path': 'bottom',
                'rsi_from_oversold': rsi_from_oversold,
                'hist_rising': hist_rising,
                'above_middle': above_reclaim_line,
                'htf_regime_up': htf_regime_up,
            }

    # Pullback-resume: price above SMA200 and RSI crosses back over 50
    use_pullback = bool(cfg.get('USE_PULLBACK_RESUME', cfg.get('USE_PULLBACK_STRATEGY', True)))
    pullback_ok = (
        use_pullback
        and regime_up
        and not np.isnan(sma200)
        and price > sma200
        and current['rsi'] >= 50
        and prev['rsi'] < 50
    )
    return bool(pullback_ok), {
        'ready': True,
        'path': 'pullback',
        'regime_up': regime_up,
        'require_above': require_above,
        'base_up': base_up,
        'momentum_up': momentum_up,
        'htf_regime_up': htf_regime_up,
        'pullback_ok': pullback_ok,
        'sma200': float(sma200) if sma200 is not None and not np.isnan(sma200) else None,
    }


def buy_signal(ind_1m: dict, ind_1h: dict, price: float, config) -> bool:
    ok, _ = buy_signal_diag(ind_1m, ind_1h, price, config)
    return bool(ok)


def sell_signal_diag(ind_1m: dict, ind_1h: dict, price: float, position: dict, config):
    # For spot, we exit the token position when the opposite of buy or when stops hit.
    current = ind_1m['current']
    prev = ind_1m['previous']
    if not indicators_ready(current, prev):
        return False, {'ready': False}
    # Conservative: cross-under or RSI below exit threshold or price below middle band or MACD cross down
    cross_under = current['sma_short'] < current['sma_long'] and prev['sma_short'] >= prev['sma_long']
    macd_down = prev['macd'][0] > prev['macd'][1] and current['macd'][0] <= current['macd'][1]
    lose_trend = price < current['middle_band']
    cfg = _get_pair_cfg(ind_1m, config)
    rsi_exit = float(cfg.get('RSI_EXIT', 45))
    rsi_below = current['rsi'] < rsi_exit
    # Allow disabling middle-band-only exits (helps avoid noise exits for BTC)
    disable_mb_exit = bool(cfg.get('DISABLE_MIDDLE_BAND_EXIT', False))
    allow_mb_exit = (not disable_mb_exit) and lose_trend
    ok = bool(cross_under or macd_down or rsi_below or allow_mb_exit)
    # Fast re-entry support: if we just exited due to middle-band loss, allow quick re-entry on reclaim
    # This is handled on the buy path by bottom/pullback/momentum; here we only annotate
    # BTC Turtle exit: close on Donchian lower exit channel or ATR trailing handled by bot
    if ind_1m.get('pair') == 'BTC/USDT' and bool(_get_pair_cfg(ind_1m, config).get('USE_TURTLE_STRATEGY', True)):
        don_exit = current.get('donchian_lower_exit', np.nan)
        if not np.isnan(don_exit) and price < don_exit:
            ok = True
    return ok, {
        'ready': True,
        'cross_under': cross_under,
        'macd_down': macd_down,
        'lose_trend': lose_trend,
        'rsi_below': rsi_below,
        'rsi_exit': rsi_exit,
    }


def sell_signal(ind_1m: dict, ind_1h: dict, price: float, position: dict, config) -> bool:
    ok, _ = sell_signal_diag(ind_1m, ind_1h, price, position, config)
    return bool(ok)


