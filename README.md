# Hourly SOL/USDC Paper Trading Bot

[![make.fun bounty](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![make.fun entry](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/GeMseN-Test/sol-usdc-paper-20261222.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![make.fun rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/GeMseN-Test/sol-usdc-paper-20261222/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![make.fun reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/GeMseN-Test/sol-usdc-paper-20261222/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)

Deterministic hourly paper-trading bot for the make.fun bounty
[Hourly SOL/USDC Paper Trading Challenge (Dec 21)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca),
speaking the `agent-fun/bars-replay/v1` line protocol: it reads `hello`,
then one `batch` of hourly bars at a time, and replies with `orders` that
fill at the next bar open.

Strategy: a small early probe basket (top 4 by 3-bar return, 3% each), then
a slow 12-bar rotation into the three strongest symbols by
volatility-scaled momentum plus trend, with a dip bonus for washed-out
symbols that just turned up. Total exposure scales with market breadth
(how many symbols trend up), a 4% no-trade band keeps turnover low, a 12%
portfolio drawdown stop protects the guardrail, and tiny late probe trades
only fire if the minimum-trade guardrail is still at risk.

Run: `python3 -P -s main.py` (Python 3.13, standard library only).
Paper money only; no network, no clock, no randomness.
