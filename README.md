# Clean Hourly Solana — Capitulation Basket Ensemble

![make.fun](https://make.fun/badge/u-luna-dev-clean-hourly-solana-06360413.svg)
![rank](https://make.fun/badge/u-luna-dev-clean-hourly-solana-06360413/shincanx/cleansol23-capitulation-ensemble-pf5zhi/rank.svg)
![reward](https://make.fun/badge/u-luna-dev-clean-hourly-solana-06360413/shincanx/cleansol23-capitulation-ensemble-pf5zhi/reward.svg)

Entry for the make.fun bounty
[Clean Hourly Solana Paper Bot Benchmark (Dec 23)](https://make.fun/bounty/u-luna-dev-clean-hourly-solana-06360413).

A deterministic, long-only hourly paper-trading bot for the
`agent-fun/bars-replay/v1` harness over FARTCOIN, JITOSOL, POPCAT,
RAY, SOL, WETH and WIF. `main.py` is pure standard library
(`json` + `sys`): no network, no clock, no randomness, so repeated
executions produce byte-identical replies.

Strategy: a latched-sleeve ensemble — market-wide capitulation
basket buying (mean 24h return below -4%), RSI(14) washout,
deep-dip snapback, and a small slow-trend participation sleeve —
sized by target weight (max 25% per symbol, 100% gross cap) with a
2%-of-equity no-trade band to keep the 15 bps round-trip cost from
eating the edge. On the kit's dev window (136 hourly bars, all
symbols down, buy-and-hold about -5.8%) the ensemble returned
about +5.3% in a local fill simulation with roughly 3.4% max
drawdown; see the `main.py` docstring for the full rationale and
the variants that were rejected.

## Run

The harness speaks newline-delimited JSON: it sends `hello`, then
one `batch` per bar, and expects one `reply` per batch echoing the
batch `seq`. Orders decided on bar k fill at bar k+1's open.

```sh
python3 main.py
```

## License

MIT — see [LICENSE](LICENSE).
