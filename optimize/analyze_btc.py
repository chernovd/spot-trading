import os
import csv
from typing import Dict, Any, List


def load_switches(run_dir: str, pair_safe: str) -> List[Dict[str, Any]]:
    path = os.path.join(run_dir, f'switches_{pair_safe}.csv')
    if not os.path.exists(path):
        return []
    out: List[Dict[str, Any]] = []
    with open(path, 'r') as f:
        r = csv.DictReader(f)
        for row in r:
            out.append(row)
    return out


def load_equity(run_dir: str, pair_safe: str) -> List[Dict[str, Any]]:
    path = os.path.join(run_dir, f'equity_{pair_safe}.csv')
    if not os.path.exists(path):
        return []
    out: List[Dict[str, Any]] = []
    with open(path, 'r') as f:
        r = csv.DictReader(f)
        for row in r:
            out.append(row)
    return out


def analyze_btc(run_dir: str) -> Dict[str, Any]:
    pair_safe = 'BTC_USDT'
    switches = load_switches(run_dir, pair_safe)
    eq = load_equity(run_dir, pair_safe)
    n_crypto = sum(1 for s in switches if s.get('action') == 'crypto')
    n_stable = sum(1 for s in switches if s.get('action') == 'stable')
    # Aggregate deltas
    gain = 0.0
    loss = 0.0
    for s in switches:
        try:
            d = float(s.get('delta_since_prev') or 0.0)
            if s.get('action') == 'stable':
                # realized at exit
                gain += d if d > 0 else 0.0
                loss += d if d < 0 else 0.0
        except Exception:
            pass
    res = {
        'n_switches': len(switches),
        'n_crypto': n_crypto,
        'n_stable': n_stable,
        'realized_gain': gain,
        'realized_loss': loss,
        'net': gain + loss,
    }
    return res


def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument('--run_dir', required=True)
    args = p.parse_args()
    res = analyze_btc(args.run_dir)
    print(res)


if __name__ == '__main__':
    main()


