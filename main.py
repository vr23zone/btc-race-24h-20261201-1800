"""ChannelRider: Donchian breakout bot for the cbBTC 24h bars race.

Strategy (long only, one position):
- Entry: close breaks the 90-bar Donchian high while price sits above a
  rising EMA(240) regime line and the 14-bar ATR sits between the 15th
  and 85th percentile of its trailing 240 values (dead and chaotic
  volatility are both skipped).
- Sizing: volatility-targeted. The notional is sized so a one-ATR(240)
  move is about 0.6% of equity, capped at 100% of equity.
- Exits: a chandelier trailing stop 2.5x the hourly (60-bar aggregated)
  ATR below the highest close since entry, or a close under the
  180-bar Donchian low.
- Brake: two losing round trips in a row pause entries for 120 bars;
  every exit imposes a 10-bar cooldown.

Deterministic: integer inputs, float math only, no clock, no network.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
SLIP_BPS = 300

# Final parameters, tuned on the kit dev window (see README).
PARAMS = dict(
    dc_in=90,
    dc_out=180,
    atr_n=14,
    atr_long=240,
    pct_win=240,
    pct_lo=15,
    pct_hi=85,
    chand_mult=2.5,
    risk_frac=0.006,
    max_frac=1.0,
    min_frac=0.05,
    brake_losses=2,
    brake_bars=120,
    cooldown=10,
)


class Strategy:
    """Pure Donchian/ATR logic over float USDC prices, one bar at a time."""

    def __init__(self, **kw):
        self.dc_in = kw["dc_in"]
        self.dc_out = kw["dc_out"]
        self.atr_n = kw["atr_n"]
        self.atr_long = kw["atr_long"]
        self.pct_win = kw["pct_win"]
        self.pct_lo = kw["pct_lo"]
        self.pct_hi = kw["pct_hi"]
        self.chand_mult = kw["chand_mult"]
        self.risk_frac = kw["risk_frac"]
        self.max_frac = kw["max_frac"]
        self.min_frac = kw["min_frac"]
        self.brake_losses = kw["brake_losses"]
        self.brake_bars = kw["brake_bars"]
        self.cooldown = kw["cooldown"]
        self.highs = []
        self.lows = []
        self.closes = []
        self.atrs = []
        self.h_atrs = []
        self._agg = None
        self._agg_n = 0
        self._ema = None
        self.in_pos = False
        self.entry_price = 0.0
        self.highest_close = 0.0
        self.loss_streak = 0
        self.brake_until = -1
        self.cool_until = -1
        self.bar_idx = -1

    def _atr(self, n=None):
        if n is None:
            n = self.atr_n
        if len(self.closes) < n + 1:
            return None
        trs = []
        for i in range(len(self.closes) - n, len(self.closes)):
            h, l, pc = self.highs[i], self.lows[i], self.closes[i - 1]
            trs.append(max(h - l, abs(h - pc), abs(l - pc)))
        return sum(trs) / n

    def on_bar(self, o, h, l, c, cash, qty, equity):
        self.bar_idx += 1
        i = self.bar_idx
        self.highs.append(h)
        self.lows.append(l)
        self.closes.append(c)
        atr = self._atr()
        if atr is not None:
            self.atrs.append(atr)
        # Aggregate 60-bar blocks: an ATR matched to the holding horizon.
        if self._agg is None:
            self._agg = [h, l]
            self._agg_n = 1
        else:
            self._agg[0] = max(self._agg[0], h)
            self._agg[1] = min(self._agg[1], l)
            self._agg_n += 1
            if self._agg_n == 60:
                pc = self.closes[-61] if len(self.closes) > 60 else self.closes[0]
                tr = max(self._agg[0] - self._agg[1],
                         abs(self._agg[0] - pc), abs(self._agg[1] - pc))
                self.h_atrs.append(tr)
                self._agg = None
                self._agg_n = 0
        k240 = 2.0 / 241.0
        self._ema = c if self._ema is None else self._ema + k240 * (c - self._ema)

        if self.in_pos:
            if c > self.highest_close:
                self.highest_close = c
            if len(self.h_atrs) >= 6:
                atr_h = sum(self.h_atrs[-14:]) / len(self.h_atrs[-14:])
                if c < self.highest_close - self.chand_mult * atr_h:
                    return ("sell",)
            if i >= self.dc_out and c < min(self.lows[i - self.dc_out:i]):
                return ("sell",)
            return None

        if i < self.dc_in or atr is None:
            return None
        if i < self.brake_until or i < self.cool_until:
            return None
        if len(self.atrs) < 60:
            return None
        win = self.atrs[-self.pct_win:]
        rank = sum(1 for a in win if a < atr) / len(win) * 100.0
        if rank < self.pct_lo or rank > self.pct_hi:
            return None
        if c <= max(self.highs[i - self.dc_in:i]):
            return None
        if self._ema is not None and c < self._ema:
            return None
        atr_l = self._atr(self.atr_long)
        vol = (atr_l if atr_l is not None else atr) / c
        if vol <= 0:
            return None
        frac = self.risk_frac / vol
        if frac > self.max_frac:
            frac = self.max_frac
        if frac < self.min_frac:
            frac = self.min_frac
        notional = equity * frac
        if notional > cash:
            notional = cash
        if notional < 20.0:
            return None
        return ("buy", notional)

    def on_fill_buy(self, price):
        self.in_pos = True
        self.entry_price = price
        self.highest_close = price

    def on_close_trade(self, pnl):
        self.in_pos = False
        self.entry_price = 0.0
        self.highest_close = 0.0
        if pnl < 0:
            self.loss_streak += 1
            if self.loss_streak >= self.brake_losses:
                self.brake_until = self.bar_idx + self.brake_bars
                self.loss_streak = 0
        else:
            self.loss_streak = 0
        self.cool_until = self.bar_idx + self.cooldown


STRAT = Strategy(**PARAMS)
SCALES = {"price": 5, "qty": 8, "quote": 6}
_pre_entry_cash = [None]


def on_hello(state):
    sym = state.symbols.get(SYMBOL)
    if sym is not None:
        SCALES["price"] = sym["price_scale"]
        SCALES["qty"] = sym["qty_scale"]
    SCALES["quote"] = state.hello["capital"]["quote_scale"]


def on_batch(state, batch):
    q = 10 ** SCALES["quote"]
    # Book fills first: they describe orders decided on earlier bars.
    for f in batch["fills"]:
        if f.get("status") != "filled" or f.get("symbol") != SYMBOL:
            continue
        price = int(f["price"]) / (10 ** SCALES["price"])
        if f["side"] == "buy":
            STRAT.on_fill_buy(price)
        elif STRAT.in_pos:
            pnl = 0.0
            if _pre_entry_cash[0] is not None:
                pnl = (state.cash - _pre_entry_cash[0]) / q
            _pre_entry_cash[0] = None
            STRAT.on_close_trade(pnl)

    bar = None
    for b in batch["bars"]:
        if b["symbol"] == SYMBOL:
            bar = b
            break
    if bar is None:
        return []
    p = 10 ** SCALES["price"]
    o, h, l, c = (int(bar["o"]) / p, int(bar["h"]) / p,
                  int(bar["l"]) / p, int(bar["c"]) / p)
    cash = state.cash / q
    equity = state.equity / q
    act = STRAT.on_bar(o, h, l, c, cash, 0.0, equity)
    if act is None or state.warming_up:
        return []
    if act[0] == "buy":
        # Stay inside the harness weight cap even if equity dipped since
        # the strategy sized the order.
        room = state.weight_room(SYMBOL)
        notional_units = int(min(act[1], cash) * q)
        if room is not None and notional_units > room:
            notional_units = int(room)
        if notional_units < 1_000_000:
            return []
        _pre_entry_cash[0] = state.cash
        return [{"side": "buy", "symbol": SYMBOL,
                 "notional_quote_units": notional_units,
                 "max_slippage_bps": SLIP_BPS}]
    held = state.positions.get(SYMBOL)
    if held is None or held.qty <= 0:
        return []
    return [{"side": "sell", "symbol": SYMBOL, "qty": held.qty,
             "max_slippage_bps": SLIP_BPS}]


if __name__ == "__main__":
    makefun_bars.run(on_batch, on_hello=on_hello)
