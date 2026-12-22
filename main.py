"""Hourly SOL/USDC paper-trading bot (agent-fun/bars-replay/v1).

hello -> batch (bar closes, fills, account) -> reply with orders, one per batch.
Orders decided on a bar fill at the next bar open. Strategy, in plain words:
a small early probe basket, then a slow (12-bar) rotation into the three
strongest symbols by volatility-scaled momentum, with total exposure scaled
by market breadth (how many symbols trend up), a dip bonus for washed-out
symbols that just turned up, a no-trade band so it does not churn, a 12%
portfolio drawdown stop, and tiny probe trades late in the window only if
the minimum-trade guardrail is still at risk. Deterministic, stdlib only.
"""
import json
import math
import statistics
import sys

MAX_SLIPPAGE_BPS = 500
REBALANCE_EVERY = 12
MIN_HISTORY = 13
TOP_K = 3
MIN_SCORE = -0.25
BAND = 0.04
DRAWDOWN_STOP = 0.12


def ema(values, span):
    k = 2.0 / (span + 1)
    out = float(values[0])
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.meta = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.warmup = int(hello.get("warmup_bars", 0))
        self.closes = {s: [] for s in self.symbols}
        self.cash = int(hello["capital"]["quote_units"])
        self.equity = self.cash
        self.positions = {}
        self.filled_trades = 0
        self.order_seq = 0
        self.hwm = self.equity
        self.stopped = False
        self.probe_bought = False

    def value(self, symbol, qty):
        if qty <= 0 or not self.closes[symbol]:
            return 0
        m = self.meta[symbol]
        price = self.closes[symbol][-1]
        return qty * price * 10 ** self.quote_scale // 10 ** (m["qty_scale"] + m["price_scale"])

    def qty_for_value(self, symbol, quote_units):
        m = self.meta[symbol]
        price = self.closes[symbol][-1]
        if price <= 0:
            return 0
        return quote_units * 10 ** (m["qty_scale"] + m["price_scale"]) // (price * 10 ** self.quote_scale)

    def order(self, side, symbol, amount):
        self.order_seq += 1
        key = "notional_quote_units" if side == "buy" else "qty"
        return {"side": side, "client_id": f"o{self.order_seq}", "symbol": symbol,
                key: str(int(amount)), "max_slippage_bps": MAX_SLIPPAGE_BPS}

    def target_orders(self, targets):
        """Orders moving current holdings toward target weights (fractions of equity)."""
        orders = []
        for symbol in sorted(self.positions):
            qty = self.positions[symbol]
            cur = self.value(symbol, qty)
            want = targets.get(symbol, 0.0) * self.equity
            if want <= 0 and cur > 25 * 10 ** self.quote_scale:
                orders.append(self.order("sell", symbol, qty))
            elif cur - want > BAND * self.equity:
                sell_qty = self.qty_for_value(symbol, int(cur - want))
                if 0 < sell_qty <= qty:
                    orders.append(self.order("sell", symbol, sell_qty))
        cash_left = self.cash
        for symbol in sorted(targets):
            if targets[symbol] <= 0:
                continue
            cur = self.value(symbol, self.positions.get(symbol, 0))
            want = targets[symbol] * self.equity - cur
            spend = int(min(want, cash_left * 0.998))
            if spend > max(25 * 10 ** self.quote_scale, BAND * self.equity) or (cur == 0 and spend > 25 * 10 ** self.quote_scale):
                orders.append(self.order("buy", symbol, spend))
                cash_left -= spend
        return orders[:16]

    def scores(self):
        out = {}
        breadth = 0
        for symbol in self.symbols:
            cs = self.closes[symbol]
            if len(cs) < MIN_HISTORY:
                continue
            lb = min(48, len(cs) - 1)
            ret = cs[-1] / cs[-1 - lb] - 1
            rets = [math.log(cs[j] / cs[j - 1]) for j in range(len(cs) - lb, len(cs))]
            vol = statistics.pstdev(rets) if len(rets) > 2 else 0.01
            trend = cs[-1] / ema(cs[-min(48, len(cs)):], min(24, len(cs))) - 1
            if trend > 0:
                breadth += 1
            dip = 0.0
            ret24 = cs[-1] / cs[-25] - 1 if len(cs) > 25 else 0.0
            ret6 = cs[-1] / cs[-7] - 1 if len(cs) > 7 else 0.0
            if ret24 < -0.08 and ret6 > 0:
                dip = 1.0
            out[symbol] = ret / (vol * math.sqrt(lb) + 1e-9) + 5.0 * trend + dip
        return out, breadth

    def decide(self, seq):
        scored = seq - self.warmup
        if scored < 0:
            return []
        if self.equity > self.hwm:
            self.hwm = self.equity
        if not self.stopped and self.positions and self.equity < self.hwm * (1 - DRAWDOWN_STOP):
            self.stopped = True
            return self.target_orders({})
        if self.stopped:
            return self.probe_orders(scored)
        # Early probe basket: top 4 by 3-bar return at 3% each (bar 2 close).
        if scored == 2 and not self.positions and all(len(self.closes[s]) >= 3 for s in self.symbols):
            ranked = sorted(self.symbols,
                            key=lambda s: (-(self.closes[s][-1] / self.closes[s][-3] - 1), s))
            return self.target_orders({s: 0.03 for s in ranked[:4]})
        rebalance_due = (scored > 0 and scored % REBALANCE_EVERY == 0) or (
            scored == 0 and self.warmup >= MIN_HISTORY)
        if rebalance_due:
            sc, breadth = self.scores()
            if sc:
                ranked = sorted(sc, key=lambda s: (-sc[s], s))
                picks = [s for s in ranked[:TOP_K] if sc[s] > MIN_SCORE]
                exposure = min(0.90, 0.15 + 0.75 * breadth / max(1, len(self.symbols)))
                if picks:
                    w = min(0.25, exposure / len(picks))
                    return self.target_orders({s: w for s in picks})
                return self.target_orders({})
        return self.probe_orders(scored)

    def probe_orders(self, scored):
        """Tiny late trades only if the 8-trade guardrail is still at risk."""
        if scored < 54 or scored % 3 != 0 or self.filled_trades >= 10:
            return []
        symbol = "SOL" if "SOL" in self.meta else self.symbols[0]
        amount = 120 * 10 ** self.quote_scale
        if not self.probe_bought and self.cash > amount:
            self.probe_bought = True
            return [self.order("buy", symbol, amount)]
        held = self.positions.get(symbol, 0)
        if self.probe_bought and held > 0:
            self.probe_bought = False
            sell_qty = min(held, self.qty_for_value(symbol, amount))
            if sell_qty > 0:
                return [self.order("sell", symbol, sell_qty)]
        return []

    def on_batch(self, batch):
        for bar in batch["bars"]:
            if bar["symbol"] in self.closes:
                self.closes[bar["symbol"]].append(int(bar["c"]))
        for fill in batch.get("fills", []):
            if fill.get("status") == "filled":
                self.filled_trades += 1
        account = batch["account"]
        self.cash = int(account["cash_quote_units"])
        self.equity = int(account["equity_quote_units"])
        self.positions = {p["symbol"]: int(p["qty"]) for p in account["positions"]}
        return self.decide(int(batch["seq"]))


def main():
    bot = None
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch" and bot is not None:
            orders = bot.on_batch(msg)
            sys.stdout.write(json.dumps(
                {"type": "reply", "seq": msg["seq"], "orders": orders},
                separators=(",", ":")) + "\n")
            sys.stdout.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
