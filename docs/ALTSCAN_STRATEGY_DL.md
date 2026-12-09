# altscan: short D + long ép short (live from 2026-12-10)

The bot auto-trades only two setups. Every other HOT alert (B/X long) is sent to Telegram but never traded, because
long HOT lost money in almost every regime from 2021 to 2026.

| | Short D (kind `D`) | Long ép short (kind `Q`) |
|---|---|---|
| Coin | long HOT (B ≥ 85 with 24h < 30%, or X ≥ 70) | long HOT |
| Market | alt median 7d < 0 **or** USDT.D proxy 30d change > 0 | alt median 7d > 0 **and** BTC daily close > SMA50 |
| Crowd | all-accounts L/S ≥ 1.5 (crowd long) | all-accounts L/S ≤ 0.8 (crowd short) |
| Liquidity | OI ≥ $2M | OI ≥ $2M |
| Exit | TP −18% / SL +10% / 72h | TP +40% / SL −10% / 72h |

Sizing and guards (`altscan/executor.py` `TradeCfg`): 25% of equity per trade (compounding), cross margin, leverage up to
5, at most 6 open **bot** trades (manual positions are not counted), one position per coin, no new entries after
a −10% equity drawdown in the VN day, and an automatic pause after 3 losing VN days in a row (`altscan/account.py`).
Telegram `/chienluoc` shows the rules and whether the market currently allows each side.

Code: `altscan/screener.py` (`fade_mask`, `squeeze_mask`, `levels`), `altscan/macro.py` (USDT.D proxy, daily),
`altscan/run.py` (alerts and trading), `altscan/config.py` (thresholds).
USDT.D proxy = USDT mcap / (USDT + BTC mcap + ETH mcap); USDT mcap comes from DefiLlama, and BTC/ETH come from Binance
daily closes. Over 2021–26 it correlates 0.998 with CoinMarketCap USDT.D.

## Backtest

Data: Binance 1h bars, HOT events rebuilt from 12/2021 to 03/12/2026, and live VPS signals from 06/12/2026 simulated
on real 1h bars. Returns are after fees, slippage and funding. Portfolio: $2,000, 25% of equity per trade, max 6,
one per coin, day stop 10%. Reproduce with `research/altscan_strategy_dl/replay.py`.

| Window | $2,000 → | Max DD | Trades (long) | Win (closed) |
|---|---|---|---|---|
| 12/2021 → 12/2026 | ×89 | −31% | 1,003 (101) | short 54%, long 47% |
| 2023 | $4,850 (+142%) | −15% | 179 (42) | 56% |
| 06/2022 → 06/2023 | $4,742 (+137%) | −15% | 153 (32) | 61% |
| 12/2025 → 12/2026 | $3,208 (+60%) | −31% | 244 (16) | 47% |
| 06/2026 → 12/2026 | $3,088 (+54%) | −28% | 150 (7) | 47% |
| 09/2026 → 12/2026 | $2,005 (+0.3%) | −28% | 65 (1) | 42% |
| 11/2026 → 12/2026 | $2,178 (+8.9%) | −15% | 21 (0) | 44% |

Per trade, 12/2021 → 12/2026:

| | Trades | Win | Avg/trade | Avg win | Avg loss |
|---|---|---|---|---|---|
| Short D | 897 | 54% | +1.5% | +9.6% | −8.1% |
| Long ép short | 101 | 47% | +7.0% | +25.0% | −8.7% |

Last 12 months: short D +0.3%/trade (win 47%), long +9.1%/trade (win 50%, 16 trades). Most of the year's profit came
from the long side.

Rolling windows of short D at 25%: the 3-month median is +11% (77% of windows positive), 6 months +25% (89%) and
9 months +39% (95%). The worst start dates lose 15–20% over their first 3–4 months (12/2025 → 03/2026).

Exit grid for short D (TP 8–30 × SL 7–20 × 24/48/72h): an SL of +10% was best in every slice, and 72h beat 48h.
TP 18 gave the highest growth; TP 10 raised the win rate to ~58% but cut the 6-year result from ×17 to ×6.
For the long side, TP +40% beat TP +20% and trailing exits. BTC > SMA50 and L/S ≤ 0.8 were the two filters that held
up in both halves of the sample (2021–23 and 2024–26).

Known weaknesses:
- Short D loses in sharp alt relief rallies. Examples: 10–11/2026 (39 trades, win 38%) and 07–08/12/2026 (7 stops in
  2 days).
- Long trades are rare (about 17 a year, none while BTC is below SMA50) and their results swing a lot.
- Data before 2023 has fewer coins, so its results may look better than live trading would.

## Files

`research/altscan_strategy_dl/`:
- `trades_dl.csv`: every signal with its exit, side and net return.
- `replay.py`: portfolio replay with flags `--start`, `--end`, `--pct`, `--max-pos`, `--day-stop` and `--no-long`.
- Research chain (needs the local `data/altscan/hist_vision` and `cycles_feat` caches; set `LAB_DIR` for the
  intermediate pickles): `regime_panel.py` (daily BTC / alt index / USDT.D panel) → `regime_an.py` (HOT events joined
  to the previous day's panel) → `both_sim.py` → `grid.py` (short exit grid) → `lgrid.py` / `lfac.py` (long exits and
  filters). `live_d72.py` re-simulates live VPS signals and runs on the VPS.
