"""Clean Hourly Solana paper bot: capitulation-basket ensemble, long only.

Bounty: Clean Hourly Solana Paper Bot Benchmark (Dec 23) on make.fun.
Protocol: agent-fun/bars-replay/v1, newline JSON on stdin/stdout.
Universe: FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF (hourly bars).
Capital is paper USDC; the harness caps any symbol at 25% weight,
charges 10 bps fee plus 5 bps modelled slippage plus pool impact,
and fills an order decided on bar k at bar k+1's open (1-bar latency).
Guardrails: at least 8 trades, max drawdown 25%, beat buy-and-hold.

Why this shape, from the dev window (136 hourly bars, every symbol
down 3% to 14%, equal-weight buy-and-hold about -5.8%):
  * Pure momentum and plain Bollinger mean reversion both lost money
    after the 15 bps round-trip cost; they trade too often into a
    falling tape and pay the fee on every false turn.
  * A plain z-score capitulation rule was also negative unless its
    entry was pushed so deep that it barely traded.
  * What paid was buying a market-wide washout as a basket: when the
    mean 24h return across all seven symbols fell below -4%, the
    snapback over the next day was strong and broad, so holding the
    whole basket (not picking one name) captured it with low
    drawdown and few trades.
  * RSI(14) washout below 25 with an exit above 55 paid on its own
    and, importantly, fired on single-name dislocations on days the
    basket rule stayed silent, so the two sleeves complement.
  * A deep-dip snapback sleeve (8% below the 24h high, first green
    hour) added a little and rarely overlapped the other two.
  * A small slow-trend sleeve (price above its 48h mean and 24h
    return above +2%) cost a little on the falling dev window but
    keeps the bot participating if the forward 72h window trends
    up, which is exactly when buy-and-hold must be beaten; a bot
    that only buys capitulation sits in cash through a rally.

Sleeve weights (score contributions, capped at 1.0 per symbol):
  basket capitulation 0.45, RSI washout 0.35, dip snapback 0.20,
  slow trend 0.25. A symbol's target weight is 25% times its score,
  and targets are scaled down proportionally if they would exceed
  100% gross, so cash is never over-committed.

Hysteresis matters: each sleeve latches on at its entry condition
and off at a separate, easier exit condition. Without latching the
score flickers bar to bar and the 15 bps cost eats the edge; with
it, dev trades stayed near ninety fills for the full ensemble
instead of several hundred for a flickering rule.

Rebalancing uses a 2%-of-equity no-trade band per symbol: small
drifts from the target are ignored, full exits always trade. The
band cut dev fills roughly in half at no return cost. Sells are
sent before buys, and buys are scaled to the cash actually on hand
because a sell in the same reply does not fund a buy.

Windows adapt to the history available (min(window, bars seen)),
with minimum-history floors, so the bot still trades sensibly if
the scored window starts with little or no warm-up, while behaving
exactly as backtested once 48+ bars of history exist.

Everything is deterministic: standard library json and sys only,
no clock, no network, no randomness, no environment reads. The
same bar stream always produces byte-identical replies, which the
harness requires across its two executions.
"""

import json
import sys

# Sleeve score weights; see the module docstring for the rationale.
W_BASKET = 0.45
W_RSI = 0.35
W_SNAP = 0.20
W_TREND = 0.25
MAX_WEIGHT = 0.25          # harness cap per symbol (2500 bps)
GROSS_CAP = 1.0            # never target more than 100% invested
BAND = 0.02                # no-trade band, fraction of equity
MAX_SLIPPAGE_BPS = 300     # room for gap + impact vs latest close


def mean(values):
    """Arithmetic mean of a non-empty list of floats."""
    return sum(values) / len(values)


def ret(closes, i, w):
    """Return over the last w bars ending at index i, or None."""
    if i < w or closes[i - w] <= 0:
        return None
    return closes[i] / closes[i - w] - 1.0


def rsi(closes, i, w):
    """Simple (non-Wilder) RSI over w bars, matching the backtest."""
    if i < w:
        return None
    gains = 0.0
    losses = 0.0
    for j in range(i - w + 1, i + 1):
        diff = closes[j] - closes[j - 1]
        if diff > 0:
            gains += diff
        else:
            losses -= diff
    if losses == 0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + (gains / w) / (losses / w))


class Bot:
    """Stateful ensemble: close history plus one latch per sleeve."""

    def __init__(self, hello):
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.meta = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.warmup = hello.get("warmup_bars", 0)
        self.closes = {s: [] for s in self.symbols}
        self.latest = {}
        self.latch = {s: {"basket": 0, "rsi": 0, "snap": 0, "trend": 0}
                      for s in self.symbols}
        self.counter = 0

    def value(self, symbol, qty):
        """Quote-unit value of qty at the latest close (truncated)."""
        bar = self.latest.get(symbol)
        if bar is None or qty == 0:
            return 0
        meta = self.meta[symbol]
        return (qty * int(bar["c"]) * 10 ** self.quote_scale
                // 10 ** (meta["qty_scale"] + meta["price_scale"]))

    def market_ret(self, w):
        """Mean w-bar return across symbols with enough history."""
        vals = []
        for s in self.symbols:
            r = ret(self.closes[s], len(self.closes[s]) - 1, w)
            if r is not None:
                vals.append(r)
        return mean(vals) if len(vals) >= 4 else None

    def score(self, symbol):
        """Ensemble score in [0, 1] for one symbol at its latest bar."""
        closes = self.closes[symbol]
        i = len(closes) - 1
        if i < 7:
            return 0.0
        px = closes[i]
        latch = self.latch[symbol]

        # Basket capitulation: broad 24h washout, buy the basket.
        w = min(24, i)
        mret = self.market_ret(w)
        own = ret(closes, i, w)
        if mret is not None and own is not None:
            # Per-name take-profit: a name that already snapped back
            # more than 5% in six hours has done its job; banking it
            # cut dev drawdown and raised return versus holding the
            # whole basket until the market-wide exit alone fired.
            r6 = ret(closes, i, 6) or 0.0
            if latch["basket"] and (mret > 0.0 or r6 > 0.05):
                latch["basket"] = 0
            elif mret < -0.04 and own < mret + 0.01:
                latch["basket"] = 1

        # RSI washout: single-name oversold, exit on recovery.
        r = rsi(closes, i, min(14, i))
        if r is not None:
            if latch["rsi"] and r > 55:
                latch["rsi"] = 0
            elif r < 25:
                latch["rsi"] = 1

        # Deep-dip snapback: far below the 24h high, first green hour.
        if i >= 12:
            window = closes[max(0, i - 23):i + 1]
            dip = 1.0 - px / max(window)
            r1 = ret(closes, i, 1) or 0.0
            r6 = ret(closes, i, 6) or 0.0
            if latch["snap"] and (r6 > 0.04 or dip < 0.01):
                latch["snap"] = 0
            elif dip > 0.08 and r1 > 0:
                latch["snap"] = 1

        # Slow trend: participation sleeve for an up-trending window.
        if i >= 12:
            ww = min(48, i)
            sma = mean(closes[i - ww + 1:i + 1])
            r24 = ret(closes, i, min(24, i)) or 0.0
            if latch["trend"] and (px < sma or r24 < 0):
                latch["trend"] = 0
            elif px > sma * 1.01 and r24 > 0.02:
                latch["trend"] = 1

        total = (W_BASKET * latch["basket"] + W_RSI * latch["rsi"]
                 + W_SNAP * latch["snap"] + W_TREND * latch["trend"])
        return min(1.0, total)

    def orders(self, batch):
        """Target-weight rebalancing orders for one batch."""
        if batch["seq"] < self.warmup:
            return []
        account = batch["account"]
        cash = int(account["cash_quote_units"])
        equity = int(account["equity_quote_units"])
        if equity <= 0:
            return []
        held = {p["symbol"]: int(p["qty"]) for p in account["positions"]}

        targets = {s: MAX_WEIGHT * self.score(s) for s in self.symbols}
        gross = sum(targets.values())
        if gross > GROSS_CAP:
            targets = {s: w * GROSS_CAP / gross for s, w in targets.items()}

        sells = []
        buys = []
        for s in self.symbols:
            qty = held.get(s, 0)
            current = self.value(s, qty)
            want = int(targets[s] * equity)
            diff = want - current
            if abs(diff) < BAND * equity and not (want == 0 and current > 0):
                continue
            if diff < 0 and qty > 0 and current > 0:
                sell_qty = qty if want == 0 else qty * (-diff) // current
                if sell_qty > 0:
                    sells.append((s, sell_qty))
            elif diff > 0:
                buys.append((s, diff))

        # A sell in this reply does not fund a buy: scale to cash.
        total_buy = sum(amount for _, amount in buys)
        if total_buy > cash and total_buy > 0:
            buys = [(s, amount * cash // total_buy) for s, amount in buys]

        orders = []
        for s, qty in sells:
            self.counter += 1
            orders.append({"side": "sell", "client_id": "o%d" % self.counter,
                           "symbol": s, "qty": str(qty),
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
        for s, amount in buys:
            if amount < 1000000:  # harness minimum notional ($1)
                continue
            self.counter += 1
            orders.append({"side": "buy", "client_id": "o%d" % self.counter,
                           "symbol": s, "notional_quote_units": str(amount),
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
        return orders[:16]


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch" and bot is not None:
            for bar in msg["bars"]:
                symbol = bar["symbol"]
                if symbol in bot.closes:
                    bot.closes[symbol].append(float(int(bar["c"])))
                    bot.latest[symbol] = bar
            reply = {"type": "reply", "seq": msg["seq"],
                     "orders": bot.orders(msg)}
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
