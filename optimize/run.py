import asyncio
import importlib
import json
import os
import random
import time
from dataclasses import dataclass
from typing import Dict, Any, List, Tuple


CONFIG_MODULE = 'spot-trading.config'
MAIN_MODULE = 'spot-trading.main'


def load_config_module():
    return importlib.import_module(CONFIG_MODULE)


def set_config_values(cfg, updates: Dict[str, Any]):
    # Update pair-specific full configs, and support select global config keys
    pcs = getattr(cfg, 'PAIR_CONFIGS', {})
    eth = pcs.get('ETH/USDT', {}).copy()
    btc = pcs.get('BTC/USDT', {}).copy()
    GLOBAL_KEYS = {'TIMEFRAME', 'BACKTEST_START', 'BACKTEST_END', 'INITIAL_DEPOSIT_USDT'}
    for k, v in updates.items():
        if k in GLOBAL_KEYS:
            setattr(cfg, k, v)
        elif k.startswith('BTC_'):
            btc[k[len('BTC_'):]] = v
        elif k.startswith('ETH_'):
            eth[k[len('ETH_'):]] = v
        else:
            eth[k] = v
            btc[k] = v
    # Per-pair timeframe support
    if 'BTC_TIMEFRAME' in updates:
        btc['TIMEFRAME'] = updates['BTC_TIMEFRAME']
    if 'ETH_TIMEFRAME' in updates:
        eth['TIMEFRAME'] = updates['ETH_TIMEFRAME']
    pcs['ETH/USDT'] = eth
    pcs['BTC/USDT'] = btc
    setattr(cfg, 'PAIR_CONFIGS', pcs)


def now_id() -> str:
    return time.strftime('%Y%m%d_%H%M%S')


async def run_backtest_once() -> str:
    # Import main and run
    main_mod = importlib.import_module(MAIN_MODULE)
    await main_mod.main()
    # main writes out/backtests/<run_id>, but we need to find latest spot_* folder
    try:
        cfg = load_config_module()
        base = getattr(cfg, 'OUT_BASE_DIR', 'spot-trading/out')
    except Exception:
        base = 'spot-trading/out'
    out_dir = os.path.join(base, 'backtests')
    runs = [d for d in os.listdir(out_dir) if os.path.isdir(os.path.join(out_dir, d)) and d.startswith('spot_')]
    runs.sort()
    return runs[-1] if runs else ''


def read_summary(run_id: str) -> Tuple[float, float, Dict[str, float]]:
    cfg = load_config_module()
    base_root = getattr(cfg, 'OUT_BASE_DIR', 'spot-trading/out')
    base = os.path.join(base_root, 'backtests', run_id)
    path = os.path.join(base, 'summary.csv')
    if not os.path.exists(path):
        return 0.0, 0.0, {}
    total_line = None
    with open(path, 'r') as f:
        lines = [line.strip() for line in f if line.strip()]
    per_pair: Dict[str, float] = {}
    for ln in lines:
        if ln.startswith('TOTAL,'):
            total_line = ln
        else:
            # pair,start,end,abs,pct,fees,swc,swc
            parts = ln.split(',')
            if not parts or parts[0] in ('pair',):
                continue
            if '/' in parts[0] or '_' in parts[0]:
                try:
                    start = float(parts[1])
                    end = float(parts[2])
                    roi = (end - start) / start if start else 0.0
                    per_pair[parts[0]] = roi
                except Exception:
                    pass
    if not total_line:
        return 0.0, 0.0, per_pair
    parts = total_line.split(',')
    try:
        start = float(parts[1])
        end = float(parts[2])
    except Exception:
        return 0.0, 0.0, per_pair
    roi = (end - start) / start if start else 0.0
    return roi, end, per_pair


def candidate_space(seed: int, sample_n: int) -> List[Dict[str, Any]]:
    random.seed(seed)
    grid = {
        # Global exploration (applies as defaults; per-pair overrides below)
        'TIMEFRAME': ['1h', '2h', '4h', '6h'],
        'ADX_MIN': [25, 30, 35, 40],
        'MIN_ATR_PCT': [0.005, 0.006, 0.008, 0.01, 0.012],
        'DONCHIAN_WIDTH_MIN_PCT': [0.01, 0.015, 0.02, 0.025],
        'VOL_MA_MULTIPLIER': [1.5, 1.8, 2.0, 2.2, 2.5],
        'BREAKOUT_ATR_BUFFER_MULT': [0.05, 0.1, 0.15, 0.2],
        'RSI_ENTER': [52, 55, 58],
        'RSI_EXIT': [42, 45, 48],
        'SMA200_SLOPE_MIN': [0.0, 0.0001, 0.0002],
        'REENTRY_WINDOW_BARS': [8, 12, 16],
        'USE_BREAKOUT_STRATEGY': [True],
        'USE_REENTRY_RELAX': [True],
        'ETH_USE_MOMENTUM_STRATEGY': [True, False],
        'ETH_USE_PULLBACK_STRATEGY': [True, False],
        # BTC Turtle-specific overrides
        'BTC_USE_TURTLE_STRATEGY': [True],
        'BTC_DONCHIAN_PERIOD': [40, 55, 80, 100],
        'BTC_DONCHIAN_EXIT_PERIOD': [10, 20, 30],
        'BTC_TRAIL_ATR_MULT': [2.0, 2.5, 3.0],
        'BTC_DAILY_RSI_MIN': [50, 55, 60],
        'BTC_USE_HTF_REGIME': [True],
        'BTC_USE_MOMENTUM_STRATEGY': [False],
        'BTC_USE_PULLBACK_STRATEGY': [False],
        # BTC breakout-related gates still available but secondary
        'BTC_REQUIRE_ABOVE_SMA200': [True],
        'BTC_DISABLE_MIDDLE_BAND_EXIT': [True],
        'BTC_DONCHIAN_WIDTH_MIN_PCT': [0.02, 0.025, 0.03],
        'BTC_BREAKOUT_ATR_BUFFER_MULT': [0.1, 0.15, 0.2, 0.25],
        # Pair-specific timeframe
        'BTC_TIMEFRAME': ['1h', '2h', '4h', '6h'],
        'ETH_TIMEFRAME': ['1h', '2h', '4h', '6h'],
        # ETH overrides to try (kept moderate)
        'ETH_RSI_ENTER': [55, 58, 60],
        'ETH_RSI_EXIT': [42, 45, 48],
        'ETH_MIN_ATR_PCT': [0.005, 0.006, 0.008],
        'ETH_DONCHIAN_WIDTH_MIN_PCT': [0.01, 0.015, 0.02],
        'ETH_BREAKOUT_ATR_BUFFER_MULT': [0.05, 0.1, 0.15],
        'ETH_ADX_MIN': [25, 30, 35],
        'ETH_VOL_MA_MULTIPLIER': [2.0, 2.2, 2.5],
        'ETH_REQUIRE_ABOVE_SMA200': [False, True],
    }
    keys = list(grid.keys())
    all_vals = [grid[k] for k in keys]
    picks: List[Dict[str, Any]] = []
    for _ in range(sample_n):
        cand = {k: random.choice(vs) for k, vs in zip(keys, all_vals)}
        picks.append(cand)
    return picks


async def optimize(target_roi: float = 1.0, rounds: int = 20, sample_n: int = 6, seed: int = 42, continuous: bool = False, target_eth: float = 0.5, target_btc: float = 0.3):
    best: Dict[str, Any] = {}
    best_score = -1e9
    cfg = load_config_module()
    r = 0
    base_root = getattr(cfg, 'OUT_BASE_DIR', 'spot-trading/out')
    os.makedirs(os.path.join(base_root, 'opt_runs'), exist_ok=True)
    history_path = os.path.join(base_root, 'opt_runs', 'trials.csv')
    if not os.path.exists(history_path):
        with open(history_path, 'w') as f:
            f.write('ts,run_id,roi,roi_eth,roi_btc,params\n')
    while True:
        cands = candidate_space(seed + r, sample_n)
        r += 1
        for cand in cands:
            set_config_values(cfg, cand)
            run_id = await run_backtest_once()
            # Analyze this run before next
            roi, end_equity, per_pair = read_summary(run_id)
            # Simple adaptive nudge: if BTC ROI < 0, bias next params toward stricter BTC filters
            if (per_pair.get('BTC/USDT') or per_pair.get('BTC_USDT') or 0.0) < 0.0:
                cand.setdefault('BTC_ADX_MIN', 35)
                cand.setdefault('BTC_MIN_ATR_PCT', 0.01)
                cand.setdefault('BTC_DONCHIAN_WIDTH_MIN_PCT', 0.02)
                cand.setdefault('BTC_BREAKOUT_ATR_BUFFER_MULT', 0.15)
                cand.setdefault('BTC_REQUIRE_ABOVE_SMA200', True)
            roi_eth = per_pair.get('ETH/USDT') or per_pair.get('ETH_USDT') or 0.0
            roi_btc = per_pair.get('BTC/USDT') or per_pair.get('BTC_USDT') or 0.0
            # Pair-target scoring: progress toward targets, with strong penalty for negatives
            progress_eth = roi_eth / max(1e-9, target_eth)
            progress_btc = roi_btc / max(1e-9, target_btc)
            penalty = 0.5 * max(0.0, -roi_eth) + 1.0 * max(0.0, -roi_btc)
            score = 2.0 * progress_btc + 1.5 * progress_eth + roi - penalty
            if score > best_score:
                best_score = score
                best = {'run_id': run_id, 'roi': roi, 'equity': end_equity, 'roi_eth': roi_eth, 'roi_btc': roi_btc, 'params': cand}
            print(f"Tried {cand} => ROI={roi*100:.2f}% (ETH {roi_eth*100:.2f}%, BTC {roi_btc*100:.2f}%) run={run_id}")
            try:
                with open(history_path, 'a') as f:
                    import datetime
                    ts = datetime.datetime.utcnow().isoformat()
                    f.write(f"{ts},{run_id},{roi:.6f},{roi_eth:.6f},{roi_btc:.6f},{json.dumps(cand)}\n")
            except Exception:
                pass
            # Early stop if both pair targets met
            if roi_eth >= target_eth and roi_btc >= target_btc:
                print(f"Pair targets reached: ETH {roi_eth*100:.2f}% BTC {roi_btc*100:.2f}% with {cand} (run {run_id})")
                return best
        if not continuous and r >= rounds:
            break
    print(f"Best after rounds: score={best_score:.3f} run={best.get('run_id')} params={best.get('params')}")
    return best


def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument('--target_roi', type=float, default=1.0, help='(Deprecated) Overall target ROI as fraction')
    p.add_argument('--target_eth', type=float, default=0.5, help='ETH target ROI as fraction (0.5 = 50%)')
    p.add_argument('--target_btc', type=float, default=0.3, help='BTC target ROI as fraction (0.3 = 30%)')
    p.add_argument('--rounds', type=int, default=20)
    p.add_argument('--sample_n', type=int, default=6)
    p.add_argument('--seed', type=int, default=42)
    p.add_argument('--continuous', action='store_true')
    args = p.parse_args()

    best = asyncio.run(optimize(args.target_roi, args.rounds, args.sample_n, args.seed, args.continuous, args.target_eth, args.target_btc))
    cfg = load_config_module()
    out_dir = os.path.join(getattr(cfg, 'OUT_BASE_DIR', 'spot-trading/out'), 'opt_runs')
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, f'best_{now_id()}.json'), 'w') as f:
        json.dump(best, f, indent=2)
    if best:
        print(f"Best => ROI={best['roi']*100:.2f}% run={best['run_id']} params={best['params']}")


if __name__ == '__main__':
    main()


