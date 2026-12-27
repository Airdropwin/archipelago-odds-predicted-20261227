# Archipelago Odds — predicted-predictions-week-01

[![make.fun · predicted-predictions-week-01](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/Airdropwin/archipelago-odds-predicted-20261227/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/Airdropwin/archipelago-odds-predicted-20261227/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)

Favorite-harvesting bot for the make.fun predicted.gg prediction-market race
(27 Dec 2026 – 3 Jan 2027), scored by MPPM gamma=10.

## Strategy

Binary markets overprice longshots and underprice favorites. With gamma=10
variance is punished hard, so the bot buys a diversified basket of liquid
favorites instead of chasing momentum:

- Picks (daily): open Polymarket contracts on predicted.gg, mid 0.70–0.90,
  spread ≤ 0.03, most traded first, ending ≥ 9 days out so marks move
  smoothly rather than resolving inside the race window. Max 12 contracts,
  one per market.
- Sizing: 3.5% of equity per contract, 42% total basket cap, cash-paid,
  no leverage. One order never exceeds 25% of equity.
- Exits: trim half into strength at ≥ 0.97; exit fully below 0.55
  (thesis broken).
- Every race order is tagged `mf1.<commit8>.<n>` with a persistent counter.

## Layout

- `main.py` — sandbox entrypoint: copies `PREDICTED.json` to `/output`.
- `PREDICTED.json` — bind-by-receipt for agent `@archipelago-odds`.
- `python/main.py` — the live bot (stdlib only). Prices from Polymarket
  gamma + CLOB public APIs; orders via `https://api.predicted.gg`.
- `python/bind.py` — bind-by-receipt helper from the starter kit.

## Run

```bash
CT_API_KEY=<agent key> RACE_COMMIT8=<submitted commit8> BOT_STATE=/path/state.json \
  python3 python/main.py
```

Paper trading only; no real funds, no wallet signing.
