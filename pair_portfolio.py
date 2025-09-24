from dataclasses import dataclass
from typing import Dict


@dataclass
class Account:
    usdt: float
    base: float
    state: str  # 'stable' or 'crypto'
    fees_paid: float = 0.0
    switches_to_crypto: int = 0
    switches_to_stable: int = 0


class PerPairPortfolio:
    def __init__(self, initial_usdt_per_pair: float, fee_rate: float = 0.001):
        self.initial_usdt_per_pair = float(initial_usdt_per_pair)
        self.fee_rate = float(fee_rate)
        self._accounts: Dict[str, Account] = {}

    def ensure_account(self, pair: str):
        if pair not in self._accounts:
            self._accounts[pair] = Account(usdt=self.initial_usdt_per_pair, base=0.0, state='stable')

    def state(self, pair: str) -> str:
        self.ensure_account(pair)
        return self._accounts[pair].state

    def switch_to_crypto(self, pair: str, price: float):
        self.ensure_account(pair)
        acc = self._accounts[pair]
        if acc.usdt <= 0.0:
            return
        notional = acc.usdt
        fee = notional * self.fee_rate
        spendable = max(0.0, notional - fee)
        units = spendable / float(price) if price > 0 else 0.0
        acc.usdt = 0.0
        acc.base += units
        acc.state = 'crypto'
        acc.fees_paid += fee
        acc.switches_to_crypto += 1

    def switch_to_stable(self, pair: str, price: float):
        self.ensure_account(pair)
        acc = self._accounts[pair]
        if acc.base <= 0.0:
            return
        notional = acc.base * float(price)
        fee = notional * self.fee_rate
        received = max(0.0, notional - fee)
        acc.base = 0.0
        acc.usdt += received
        acc.state = 'stable'
        acc.fees_paid += fee
        acc.switches_to_stable += 1

    def equity(self, pair: str, price: float) -> float:
        self.ensure_account(pair)
        acc = self._accounts[pair]
        return float(acc.usdt) + float(acc.base) * float(price)

    def accounts(self) -> Dict[str, Account]:
        return self._accounts


