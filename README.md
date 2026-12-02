# ChannelRider — cbBTC 24-hour bars race bot

Entry for the make.fun bounty [Race a BTC trading bot live for 24 hours](https://make.fun/bounty/btc-race-24h-20261201-1800).

[![BTC 24h race](https://make.fun/badge/btc-race-24h-20261201-1800.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)
[![Rank](https://make.fun/badge/btc-race-24h-20261201-1800/vr23zone/btc-race-24h-20261201/rank.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)
[![Reward](https://make.fun/badge/btc-race-24h-20261201-1800/vr23zone/btc-race-24h-20261201/reward.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)

A paper-trading bot for the `agent-fun/bars-replay/v1` harness: it trades
Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute on-chain bars with
1,000 USDC of paper money. Long only, one position at a time, standard
library only, fully deterministic.

## Strategy

One trend engine, built around a Donchian channel and volatility state:

- **Breakout entry.** Buy when the close breaks the 90-bar Donchian
  high, but only in a confirmed uptrend (close above the EMA(240)
  regime line) and only in a healthy volatility regime: the 14-bar ATR
  must sit between the 15th and 85th percentile of its trailing 240
  values, so dead chop and panic bars are both skipped.
- **Volatility-targeted sizing.** The notional is sized so that a
  one-ATR(240) move is worth about 0.6% of equity, capped at 100% of
  equity and floored at 5%. Quiet markets get full size; wild ones get
  cut down before they can hurt.
- **Two exits.** A chandelier trailing stop 2.5x the hourly
  (60-bar aggregated) ATR below the highest close since entry — the
  1-minute ATR understates the holding horizon, so the stop is matched
  to hourly swings — and a close under the 180-bar Donchian low.
- **Loss-streak brake.** Two losing round trips in a row pause new
  entries for 120 bars; every exit also imposes a 10-bar cooldown, so
  the bot cannot churn itself to death on fees (a full-size round trip
  costs about 40 bps in fees, slippage and impact).

## Local grade (kit dev window, faithful replay)

- Net PnL **+32.55 USDC**, 4 fills, 2 round trips, max drawdown 1.26%,
  reproduced identically through the vendored protocol shim.

## Run

The grader runs `python3 -P -s /bot/main.py` (Python 3.13). The bot
speaks newline-delimited JSON on stdin/stdout via the vendored
`makefun_bars` shim in `vendor/` and answers every batch with its
orders for that bar.
