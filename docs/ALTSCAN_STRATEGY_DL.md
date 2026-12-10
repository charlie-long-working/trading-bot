# altscan: short D + long ép short (live from 2026-12-10)

The bot auto-trades only two setups. Every other HOT alert (B/X long) is sent to Telegram but never traded, because
long HOT lost money in almost every regime from 2021 to 2026.

| | Short D (kind `D`) | Long ép short (kind `Q`) |
|---|---|---|
| Coin | backtest-style HOT: B ≥ 85 with 24h < 30%, or X ≥ 70, scored **without OI** on the last closed 1h bar, first HOT per coin per 6h | same |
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

## Live signal selection must match the backtest (fixed 2026-12-10 12:00 VN)

The 2021–26 study scored HOT **without OI**, because it had no OI history, so B ≥ 85 never fired there. The live scanner
adds OI points (up to +20 on B, and more on X through A), so from 10/12 03:26 to 12:00 VN the bot picked short D / long Q
from a HOT set about 11× larger than the one backtested. It also re-checked D at every 15-minute scan. One trade came
from this: LAUSDT short on 10/12 (B 86 with OI 4h +52%, only 66 without OI).

Re-test with real Binance Vision OI for ~113k candidate coin-days (`livestyle_oi.py` → `livestyle3.py`), using the same
exits and portfolio rules ($2,000, 25%, max 6, day stop 10%):

| | A. backtest selection (live now) | B. live 10/12 03:26–12:00 | C. B + first HOT/6h |
|---|---|---|---|
| Short D per year · win · avg/trade | 180 · 55% · +1.44% | 1,966 · 53% · +0.74% | 1,912 · 53% · +0.75% |
| Long Q per year · win · avg/trade | 24 · 45% · +5.9% | 238 · 39% · +1.7% | 213 · 39% · +2.0% |
| Max DD 12/2021 → 12/2026 | −33% | −65% | −52% |
| 2025 | +262% | −29% | +69% |
| Rolling 6 months: positive · worst | 97% · −3% | 72% · −53% | 78% · −29% |
| Rolling 9 months: positive · worst | 100% · +18% | 72% · −43% | 92% · −19% |

Without the 6-trade limit and the day stop (`nolimit.py`): A barely changes (×73, DD −40%); B and C drop 80–90%
(20+ correlated shorts open at once).

Live implementation: `altscan/scan.py` scores the last closed 1h bar with the OI columns blanked (`B_bt`, `X_bt`,
`chg24_bt`, `chg168_bt`, `bt_bar`). `altscan/screener.py` `bt_hot_events` keeps the first HOT per coin per 6h, and each
closed bar is evaluated once (meta `bt_last_bar`, `bt_hot_<symbol>`). D/Q use the alt median 7d of the closed bar.
Parity check on real history (`parity.py`, 5 past hours with 24 study HOT events): B is identical, X is within
0.3–1.6 points, and 23 of 24 HOT flags match. The one mismatch sits at X ≈ 70, because live features only see 499 1h bars.

## Old selection kept on OKX demo (from 2026-12-10 12:26 VN)

The old selection (HOT scored with OI, checked every scan) runs on the OKX demo account (`ALTSCAN_SHADOW_TRADE=okx-demo`)
as kinds `DO` / `QO`. Those signals are logged and tracked but never alerted. That executor has no pause guard, so demo
losses cannot pause real trading. The new selection (`D` / `Q`) trades on Binance live.
Telegram `/sosanh` and the 08:00 report compare signal outcomes (all coins) and real fills (trades table: `mode` live vs
okx-demo) from `account.COMPARE_SINCE`.

## Research 2026-12-10: smart money and entry timing (logged from 2026-12-10 13:50 VN, not traded)

Binance Vision metrics at the signal close, on the backtest-faithful events (`smart.py`, `smart2.py`). Thresholds were
picked on 2021-11 → 2024-05 and checked on 2024-06 → 2026-12:

| Short D filter | 21–24 avg/trade | 24–26 (out of sample) | Last 12 months |
|---|---|---|---|
| none (live) | +2.06% (355) | +1.04% (550) | +0.49% (227) |
| top-trader accounts L/S > 1.65 | +2.92% | +1.42% | +0.86% |
| taker buy/sell 1h ≤ 1.32 | +2.68% | +1.25% | +1.01% |
| both | +3.47% (164) | +1.69% (375) | +1.59% (146) |

Portfolio with both filters: 24–26 $14.8k → $17.1k with DD −33% → −28%; last 12 months $3.3k → $4.8k; but 21–24 is lower
($16.1k → $11.8k, fewer trades to compound). Top traders' position-ratio change and funding were not stable across
halves. Long Q has too few trades (~35 per bucket) to filter.
Live logging: `add_positioning` also fetches `taker_1h` (mean of the last 12 five-minute `takerlongshortRatio` points); D and DO signals get the tag `SM ✓` / `SM ✗` / `SM ?` (`screener.smart_ok`, thresholds `cfg.sm_top_acc_min` / `cfg.sm_taker_1h_max`), and `/sosanh` reports their outcomes separately.
Entry timing for short D: waiting 1–2h is worse (+0.73% / +0.49% vs +1.04% in 24–26). A limit order 2% above the signal
helps per trade (+1.61%) but fills only ~65% of signals. Waiting for the first red 1h bar is no better.

## Files

`research/altscan_strategy_dl/`:
- `trades_dl.csv`: every signal with its exit, side and net return.
- `replay.py`: portfolio replay with flags `--start`, `--end`, `--pct`, `--max-pos`, `--day-stop` and `--no-long`.
- Research chain (needs the local `data/altscan/hist_vision` and `cycles_feat` caches; set `LAB_DIR` for the
  intermediate pickles): `regime_panel.py` (daily BTC / alt index / USDT.D panel) → `regime_an.py` (HOT events joined
  to the previous day's panel) → `both_sim.py` → `grid.py` (short exit grid) → `lgrid.py` / `lfac.py` (long exits and
  filters). `live_d72.py` re-simulates live VPS signals and runs on the VPS.
