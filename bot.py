import asyncio
import datetime
import json
import os
import logging
from typing import Dict, Any, List

import math
import pandas as pd

from . import config
from .exchange_client import ExchangeClient
from .indicators import calculate_indicators
from .pair_portfolio import PerPairPortfolio
from .strategy import buy_signal, sell_signal, buy_signal_diag, sell_signal_diag


class SpotTradingBot:
    def __init__(self, client: ExchangeClient, trading_pairs: List[str]):
        self.client = client
        self.trading_pairs = trading_pairs

        self.lock = asyncio.Lock()

        fee = 0.001
        initial = float(getattr(config, 'INITIAL_DEPOSIT_USDT', 10000))
        per_pair = initial / max(1, len(trading_pairs))
        self.portfolio = PerPairPortfolio(initial_usdt_per_pair=per_pair, fee_rate=fee)

        self.visualization_data_1m = {pair: {'candlestickSeries': [], 'tradeMarkers': [], 'switches': []} for pair in trading_pairs}
        self.equity_history: Dict[str, List[Dict[str, Any]]] = {pair: [] for pair in trading_pairs}
        self.last_switch_equity: Dict[str, float] = {pair: per_pair for pair in trading_pairs}
        self.last_entry_index: Dict[str, int] = {pair: -10**9 for pair in trading_pairs}
        self.last_exit_index: Dict[str, int] = {pair: -10**9 for pair in trading_pairs}
        self.trailing_peak_price: Dict[str, float] = {pair: 0.0 for pair in trading_pairs}

        ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        self.run_id = f"spot_{ts}"

    async def fetch_historical_data(self, start_date, end_date, timeframe=config.TIMEFRAME):
        tasks = []
        for pair in self.trading_pairs:
            tf_pair = getattr(config, 'PAIR_CONFIGS', {}).get(pair, {}).get('TIMEFRAME', timeframe)
            tasks.append(self.client.fetch_historical_data_chunked(pair, start_date, end_date, tf_pair))
        results = await asyncio.gather(*tasks)
        return {pair: pd.DataFrame(data) for pair, data in zip(self.trading_pairs, results)}

    def generate_date_range(self, start_date, end_date):
        current_date = start_date
        while current_date < end_date:
            yield current_date
            current_date += datetime.timedelta(days=1)

    async def run_backtest(self, analysis_start_date, end_date):
        pd.set_option('display.max_rows', None)
        tf = getattr(config, 'TIMEFRAME')
        logging.info(f"Starting spot backtest with timeframe: {tf}")

        def timeframe_to_minutes(tf_str: str) -> int:
            try:
                if tf_str.endswith('m'):
                    return int(tf_str[:-1])
                if tf_str.endswith('h'):
                    return int(tf_str[:-1]) * 60
                if tf_str.endswith('d'):
                    return int(tf_str[:-1]) * 24 * 60
            except Exception:
                pass
            return 60

        tf_minutes = timeframe_to_minutes(tf)
        bars_per_day = max(1, int((24 * 60) / tf_minutes))
        # Derive lookback from pair configs
        try:
            pcs = getattr(config, 'PAIR_CONFIGS', {})
            don_list = [int(pcs.get(p, {}).get('DONCHIAN_PERIOD', 30)) for p in self.trading_pairs]
            atr_list = [int(pcs.get(p, {}).get('ATR_PERIOD', 14)) for p in self.trading_pairs]
            max_indicator_bars = max(200, max(don_list + [30]), max(atr_list + [14]), 50)
        except Exception:
            max_indicator_bars = 200
        window_days = max(3, math.ceil((max_indicator_bars + 20) / bars_per_day))

        primary_data = await self.fetch_historical_data(analysis_start_date - datetime.timedelta(days=window_days), end_date, timeframe=tf)

        for current_date in self.generate_date_range(analysis_start_date, end_date):
            daily_data_1m = {
                pair: data[(data['date'] >= current_date - datetime.timedelta(days=window_days)) & (data['date'].dt.date <= current_date.date())]
                for pair, data in primary_data.items()
            }
            if daily_data_1m:
                await self.simulate_day_trading(daily_data_1m, current_date)

        await self.save_visualization_data()
        self.display_results()
        self.save_run_outputs()

    async def simulate_day_trading(self, daily_data_1m: Dict[str, pd.DataFrame], current_date):
        all_timestamps = sorted(set(
            ts for df in daily_data_1m.values() for ts in df[df['date'].dt.date >= current_date.date()]['date']
        ))
        for timestamp in all_timestamps:
            tasks = []
            for pair, data_1m in daily_data_1m.items():
                filtered = data_1m[data_1m['date'] == timestamp]
                if not filtered.empty:
                    current_slice = data_1m[data_1m['date'] < timestamp]
                    task = asyncio.create_task(self.analyze_and_trade(pair, current_slice))
                    tasks.append(task)
            await asyncio.gather(*tasks)

    async def analyze_and_trade(self, pair: str, current_data_1m: pd.DataFrame):
        if current_data_1m.empty:
            return

        current_price = float(current_data_1m['close'].iloc[-1])
        current_date = current_data_1m['date'].iloc[-1].strftime('%Y-%m-%d %H:%M:%S')

        # Compute LTF indicators (execution timeframe)
        ind_1m = calculate_indicators(current_data_1m, pair, config)

        # Optional HTF regime indicators (e.g., 1d) for BTC gating
        pair_cfg = getattr(config, 'PAIR_CONFIGS', {}).get(pair, {})
        use_htf = bool(pair_cfg.get('USE_HTF_REGIME', pair == 'BTC/USDT'))
        ind_htf = {}
        if use_htf:
            try:
                # Resample by day from the current rolling window for regime check
                df = current_data_1m.copy()
                df = df.set_index('date')
                daily = df.resample('1D').agg({'open':'first','high':'max','low':'min','close':'last','volume':'sum'}).dropna()
                if len(daily) >= 210:
                    daily = daily.reset_index().rename(columns={'index':'date'})
                    ind_htf = calculate_indicators(daily, pair, config)
            except Exception:
                ind_htf = {}

        new_row_1m = {
            'time': current_date,
            'value': current_price,
            'open': float(current_data_1m['open'].iloc[-1]),
            'high': float(current_data_1m['high'].iloc[-1]),
            'low': float(current_data_1m['low'].iloc[-1]),
            'close': current_price,
            'RSI': float(ind_1m['current']['rsi']),
            'MACD': float(ind_1m['current']['macd'][0]),
            'Signal': float(ind_1m['current']['macd'][1]),
            'Histogram': float(ind_1m['current']['histogram']),
        }

        async with self.lock:
            self.visualization_data_1m[pair]['candlestickSeries'].append(new_row_1m)

        state = self.portfolio.state(pair)
        bar_index = len(self.equity_history[pair])
        entry_cooldown = int(pair_cfg.get('ENTRY_COOLDOWN_BARS', 0)) if isinstance(pair_cfg, dict) else 0
        exit_confirm_bars = int(pair_cfg.get('EXIT_CONFIRM_BARS', 0)) if isinstance(pair_cfg, dict) else 0
        if state == 'stable':
            # Enforce entry cooldown
            if bar_index - self.last_entry_index[pair] < entry_cooldown:
                ok, diag = False, {'cooldown': True}
            else:
                ok, diag = buy_signal_diag(ind_1m, ind_htf, current_price, config=config)
            if ok:
                async with self.lock:
                    # enrich diagnostics with indicator snapshot
                    indicator_cols = ['rsi', 'macd', 'macd_hist', 'adx', 'close', 'volume', 'volume_ma', 'middle_band', 'sma200', 'sma200_slope', 'donchian_upper', 'donchian_lower', 'atr']
                    cur = ind_1m.get('current') if isinstance(ind_1m, dict) else {}
                    diag_enriched = dict(diag)
                    for k in indicator_cols:
                        diag_enriched[k] = cur.get(k)
                    self.portfolio.switch_to_crypto(pair, current_price)
                    eq_after = self.portfolio.equity(pair, current_price)
                    # reset trailing peak on new entry
                    self.trailing_peak_price[pair] = current_price
                    delta = eq_after - self.last_switch_equity[pair]
                    delta_pct = (delta / self.last_switch_equity[pair] * 100.0) if self.last_switch_equity[pair] else 0.0
                    event = {
                        'time': current_date,
                        'action': 'crypto',
                        'price': current_price,
                        'equity': float(eq_after),
                        'delta_since_prev': float(delta),
                        'delta_pct_since_prev': float(delta_pct),
                        'diag': diag_enriched,
                    }
                    self.visualization_data_1m[pair]['switches'].append(event)
                    self.visualization_data_1m[pair]['tradeMarkers'].append({
                        'time': current_date,
                        'position': 'belowBar',
                        'color': 'green',
                        'shape': 'arrowUp',
                        'text': f"Switch: Crypto (+{delta_pct:.2f}%)",
                        'price': current_price,
                    })
                    self.last_switch_equity[pair] = float(eq_after)
                    self.last_entry_index[pair] = bar_index
        elif state == 'crypto':
            ok, diag = sell_signal_diag(ind_1m, ind_htf, current_price, position={}, config=config)
            # Trailing stops (ATR and percent) per pair
            try:
                pcfg = getattr(config, 'PAIR_CONFIGS', {}).get(pair, {})
                atr = float(ind_1m['current'].get('atr') or 0.0)
                trail_mult = float(pcfg.get('TRAIL_ATR_MULT', 0.0))
                use_pct = bool(pcfg.get('USE_PERCENT_TRAIL', True))
                pct_mult = float(pcfg.get('TRAIL_PCT', 0.03))
            except Exception:
                atr, trail_mult, use_pct, pct_mult = 0.0, 0.0, True, 0.03
            peak = self.trailing_peak_price.get(pair, 0.0)
            self.trailing_peak_price[pair] = max(peak, current_price)
            # ATR trail
            if atr > 0 and trail_mult > 0 and (self.trailing_peak_price[pair] - current_price) >= trail_mult * atr:
                ok = True
            # Percent trail
            if use_pct and pct_mult > 0 and self.trailing_peak_price[pair] > 0:
                if (self.trailing_peak_price[pair] - current_price) / self.trailing_peak_price[pair] >= pct_mult:
                    ok = True
            # Exit confirmation: require signal to persist for N bars
            if ok and exit_confirm_bars > 0:
                if bar_index - self.last_exit_index[pair] < exit_confirm_bars:
                    ok = False
                else:
                    self.last_exit_index[pair] = bar_index
            if ok:
                async with self.lock:
                    indicator_cols = ['rsi', 'macd', 'macd_hist', 'adx', 'close', 'volume', 'volume_ma', 'middle_band', 'sma200', 'sma200_slope', 'donchian_upper', 'donchian_lower', 'atr']
                    cur = ind_1m.get('current') if isinstance(ind_1m, dict) else {}
                    diag_enriched = dict(diag)
                    for k in indicator_cols:
                        diag_enriched[k] = cur.get(k)
                    self.portfolio.switch_to_stable(pair, current_price)
                    eq_after = self.portfolio.equity(pair, current_price)
                    # clear trailing peak on exit
                    self.trailing_peak_price[pair] = 0.0
                    delta = eq_after - self.last_switch_equity[pair]
                    delta_pct = (delta / self.last_switch_equity[pair] * 100.0) if self.last_switch_equity[pair] else 0.0
                    event = {
                        'time': current_date,
                        'action': 'stable',
                        'price': current_price,
                        'equity': float(eq_after),
                        'delta_since_prev': float(delta),
                        'delta_pct_since_prev': float(delta_pct),
                        'diag': diag_enriched,
                    }
                    self.visualization_data_1m[pair]['switches'].append(event)
                    self.visualization_data_1m[pair]['tradeMarkers'].append({
                        'time': current_date,
                        'position': 'aboveBar',
                        'color': '#ef5350',
                        'shape': 'arrowDown',
                        'text': f"Switch: Stable ({delta_pct:+.2f}%)",
                        'price': current_price,
                    })
                    self.last_switch_equity[pair] = float(eq_after)

        eq = self.portfolio.equity(pair, current_price)
        async with self.lock:
            self.equity_history[pair].append({'time': current_date, 'equity': float(eq)})

    async def save_visualization_data(self):
        out_dir = getattr(config, 'DATA_DIR', 'spot-trading/data')
        os.makedirs(out_dir, exist_ok=True)
        def _json_default(o):
            try:
                return o.item()
            except Exception:
                return str(o)
        for pair, data in self.visualization_data_1m.items():
            filename = f'{out_dir}/{pair.replace("/", "_")}_visualization_data.json'
            with open(filename, 'w') as f:
                json.dump(data, f, indent=4, default=_json_default)
        # Also persist a copy into the run directory if available
        try:
            run_dir = f"out/backtests/{self.run_id}"
            os.makedirs(run_dir, exist_ok=True)
            for pair, data in self.visualization_data_1m.items():
                filename = f'{run_dir}/{pair.replace("/", "_")}_visualization_data.json'
                with open(filename, 'w') as f:
                    json.dump(data, f, indent=4, default=_json_default)
        except Exception:
            pass

    def display_results(self):
        # Detailed per-pair and aggregate summary
        total_initial = 0.0
        total_final = 0.0
        for pair, hist in self.equity_history.items():
            if not hist:
                continue
            start_eq = float(hist[0]['equity'])
            end_eq = float(hist[-1]['equity'])
            total_initial += start_eq
            total_final += end_eq
            abs_ret = end_eq - start_eq
            pct_ret = (abs_ret / start_eq * 100.0) if start_eq else 0.0
            logging.info(f"{pair}: start={start_eq:.2f} end={end_eq:.2f} abs={abs_ret:.2f} ({pct_ret:+.2f}%)")
        gross_ret = total_final - total_initial
        gross_pct = (gross_ret / total_initial * 100.0) if total_initial else 0.0
        logging.info(f"PORTFOLIO: start={total_initial:.2f} end={total_final:.2f} PnL={gross_ret:.2f} ({gross_pct:+.2f}%)")

    def save_run_outputs(self):
        base = getattr(config, 'OUT_BASE_DIR', 'spot-trading/out')
        out_dir = f"{base}/backtests/{self.run_id}"
        import os
        os.makedirs(out_dir, exist_ok=True)
        import csv
        # Save config snapshot for reproducibility
        cfg_path = f"{out_dir}/config_snapshot.json"
        try:
            import inspect
            cfg_items = {k: getattr(config, k) for k in dir(config) if k.isupper()}
            with open(cfg_path, 'w') as f:
                import json as _json
                _json.dump(cfg_items, f, indent=2)
        except Exception:
            pass
        for pair, hist in self.equity_history.items():
            if not hist:
                continue
            path = f"{out_dir}/equity_{pair.replace('/', '_')}.csv"
            with open(path, 'w') as f:
                w = csv.DictWriter(f, fieldnames=['time', 'equity'])
                w.writeheader()
                for row in hist:
                    w.writerow(row)
        # Save switches per pair for analysis
        for pair, v in self.visualization_data_1m.items():
            switches = v.get('switches') or []
            if not switches:
                continue
            spath = f"{out_dir}/switches_{pair.replace('/', '_')}.csv"
            with open(spath, 'w') as f:
                w = csv.DictWriter(f, fieldnames=['time', 'action', 'price', 'equity', 'delta_since_prev', 'delta_pct_since_prev'])
                w.writeheader()
                for ev in switches:
                    row = {k: ev.get(k) for k in ['time', 'action', 'price', 'equity', 'delta_since_prev', 'delta_pct_since_prev']}
                    w.writerow(row)
            # Diagnostics file with flattened diag if present
            dpath = f"{out_dir}/switches_{pair.replace('/', '_')}_diag.csv"
            with open(dpath, 'w') as f:
                # Flatten diag dict keys into columns if exists
                base_cols = ['time', 'action', 'price', 'equity', 'delta_since_prev', 'delta_pct_since_prev']
                # Collect union of diag keys
                diag_keys = set()
                for ev in switches:
                    d = ev.get('diag') or {}
                    for k in d.keys():
                        diag_keys.add(k)
                # Also include current indicator snapshot columns for analysis
                indicator_cols = ['rsi', 'macd', 'macd_hist', 'adx', 'close', 'volume', 'volume_ma', 'middle_band', 'sma200', 'sma200_slope', 'donchian_upper', 'donchian_lower', 'atr']
                cols = base_cols + sorted(diag_keys) + indicator_cols
                w = csv.DictWriter(f, fieldnames=cols)
                w.writeheader()
                for ev in switches:
                    row = {k: ev.get(k) for k in base_cols}
                    d = ev.get('diag') or {}
                    for k in diag_keys:
                        row[k] = d.get(k)
                    # embed indicators from last computed state if present in diag
                    cur = ind_1m.get('current') if 'ind_1m' in locals() else None
                    if isinstance(cur, dict):
                        for k in indicator_cols:
                            val = cur.get(k)
                            if isinstance(val, tuple):
                                # handle macd tuple
                                try:
                                    row[k] = float(val[0])
                                except Exception:
                                    row[k] = str(val)
                            else:
                                row[k] = val if (isinstance(val, (int, float, str)) or val is None) else str(val)
                    w.writerow(row)
        # Save portfolio summary including fees/switches
        summary_path = f"{out_dir}/summary.csv"
        with open(summary_path, 'w') as f:
            w = csv.writer(f)
            w.writerow(['pair', 'start_equity', 'end_equity', 'abs_pnl', 'pct_pnl', 'fees_paid', 'switches_to_crypto', 'switches_to_stable'])
            total_start = 0.0
            total_end = 0.0
            total_fees = 0.0
            for pair, hist in self.equity_history.items():
                if not hist:
                    continue
                start_eq = float(hist[0]['equity'])
                end_eq = float(hist[-1]['equity'])
                acc = self.portfolio.accounts().get(pair)
                fees = float(getattr(acc, 'fees_paid', 0.0)) if acc else 0.0
                s_crypto = int(getattr(acc, 'switches_to_crypto', 0)) if acc else 0
                s_stable = int(getattr(acc, 'switches_to_stable', 0)) if acc else 0
                pnl = end_eq - start_eq
                pct = (pnl / start_eq * 100.0) if start_eq else 0.0
                w.writerow([pair, f"{start_eq:.2f}", f"{end_eq:.2f}", f"{pnl:.2f}", f"{pct:.2f}", f"{fees:.2f}", s_crypto, s_stable])
                total_start += start_eq
                total_end += end_eq
                total_fees += fees
            total_pnl = total_end - total_start
            total_pct = (total_pnl / total_start * 100.0) if total_start else 0.0
            w.writerow([])
            w.writerow(['TOTAL', f"{total_start:.2f}", f"{total_end:.2f}", f"{total_pnl:.2f}", f"{total_pct:.2f}", f"{total_fees:.2f}", '', ''])


