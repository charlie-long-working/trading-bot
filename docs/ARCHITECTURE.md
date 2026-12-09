# Trading-bot architecture

Crypto-only. VN equities → `../stock`. VRE / property → `../real-estate`.

## Mental model (3 live stacks)

```
┌─────────────────────────────────────────────────────────────┐
│ A. OI + USDT.D alerts (primary ops)                         │
│    data_loaders/oi_history + usdt_d                          │
│    → botdown/oi_liq_strategy + oi_live_signal                │
│    → botdown/run_oi_telegram  ← GHA oi-telegram-alerts.yml  │
├─────────────────────────────────────────────────────────────┤
│ B. Regime Fusion OKX bot                                    │
│    strategy/ + signals/okx_signal → exchange/okx_client      │
│    → run_okx_bot.py                                         │
├─────────────────────────────────────────────────────────────┤
│ C. MACD+RSI (backtest + optional live ccxt)                 │
│    botdown/engine_macd_rsi_bt.py  (SoT for % TP/SL)         │
│    botdown/bot_macd_rsi.py + exchange_factory               │
├─────────────────────────────────────────────────────────────┤
│ D. Altscan: 300 altcoin scanner (VPS, systemd)              │
│    data_loaders/binance_futures → altscan/{features,score}  │
│    → altscan/run (HOT + digest + tracker) → notify.telegram │
└─────────────────────────────────────────────────────────────┘
```

## Package map

| Dir | Own | Do not |
|-----|-----|--------|
| `botdown/` | Engines, OI live/scenarios, consensus, MACD bot, TV webhook | Dump one-off scripts without CLI |
| `data_loaders/` | All external I/O (klines, OI, USDT.D, liq, FRED M2) | Strategy math |
| `strategy/` + `signals/` | Regime Fusion primitives + OKX signal | OI scenarios |
| `exchange/` + `notify/` | OKX REST (Fusion bot), Telegram | Second Telegram client |
| `data/` | Caches (oi, macro, klines, liquidation) | Commit secrets |
| `tradingview/` | Pine mirrors | Runtime Python |
| `archive/` | Legacy botv2/dashboard/old webhooks | New production code |
| `crawler/` + `backtest/` | Offline vision ZIP + old fusion BT | Prefer botdown for new BT |

## Data flow — Swing 1D/1W (VPS systemd timer, từ 06/12/2026)

`swing-crypto.timer` 07:10 VN trên VPS altscan (`deploy/altscan/swing-crypto.{service,timer}`, mode ở `/etc/default/swing-crypto`; launchd `com.cursor.swing-crypto` trên Mac đã `launchctl disable`, plist mẫu `deploy/swing-crypto.plist`) → `botdown/run_swing_signals.py` → `build_oi_panel_recent(1d)` + `enrich_features` → G/K/I (edge-trigger) + MACD+RSI → `botdown/swing_common.py` (format, xu hướng tuần, dedupe `data/swing/swing_sent.json`) → `notify.telegram`. `swing_common` cũng được `stock` và `precious-metals` import.

## Data flow — Altscan (VPS systemd, 10 giây sau mỗi nến 15m đóng)

1. `data_loaders/binance_futures.py`: exchangeInfo (cache 12h), ticker/24hr, premiumIndex (bulk) + per coin klines 1h ×499 và openInterestHist 1h ×72 (ThreadPool 8, throttle theo `X-MBX-USED-WEIGHT-1M`)
2. `altscan/universe.py` top 300 COIN perp USDT ≥ $2M/24h, ≥14 ngày, bỏ BTC/ETH/stable/vàng
3. `altscan/features.py` (vector hoá, không look-ahead; `fast_features` cho nến 15m → điểm F) → `altscan/score.py` A/B/C/X + `hot_kind` (SoT quy tắc HOT, dùng chung với `calibrate`)
4. `altscan/run.py`: HOT (cooldown 6h) → `tracker` (+20%/−10%/72h) → digest 4h → báo cáo 08:00 VN; SQLite `data/altscan/altscan.db`
5. Nghiên cứu: `altscan/backtest.py` (lệnh thật, phí/trượt/funding, danh mục) · `altscan/history.py` (6 tháng, Binance Vision metrics) · `altscan/research.py` → `docs/ALTSCAN_BACKTEST.md`, `docs/ALTSCAN_RESEARCH.md`. Shadow kinds: F (15m), R (đảo chiều short khi alt yếu).
5b. Bộ lọc screener (07/12/2026): `altscan/screener.py` (vốn hoá CoinGecko `data_loaders/coingecko.py`, OI $, L/S Binance chỉ cho ứng viên HOT, mức TP/SL `levels`) → long HOT chỉ gửi khi OI/mcap ≥ 0.2 hoặc top trader TK ≤ 1 (còn lại shadow `L`); short R gửi khi alt yếu & L/S TK ≥ 2 & OI ≥ $2M, TP 4 ATR / SL 2 ATR / 48h. Backtest `python -m altscan.filter_study` → `docs/ALTSCAN_FILTERS.md`.
5c. Tự giao dịch (`altscan/executor.py`, ALTSCAN_TRADE=demo|live|okx-demo|okx-live): từ 10/12/2026 chỉ vào short D (TP −18% / SL +10% / 72h) và long ép short Q (TP +40% / SL −10% / 72h); luật ở `altscan/screener.py` (`fade_mask`, `squeeze_mask`), USDT.D proxy ở `altscan/macro.py`, backtest `docs/ALTSCAN_STRATEGY_DL.md` + `research/altscan_strategy_dl/`. 25% vốn/lệnh, ký quỹ cross (Binance), tối đa 6 lệnh bot, dừng ngày −10%. `altscan/account.py`: dừng vào lệnh mới sau 3 ngày VN thua liền, lệnh Telegram /taikhoan /baocao /lenh /thang /thua /danhgia /dung /chaytiep /chienluoc (qua `altscan/chatcmd.py`), báo cáo 08:00 VN theo ngày.
5c. Quant lab (08/12/2026): `altscan/lab_panel.py` (ma trận 1h close/high/low/qv/funding của 670 perp 2021→nay, `data/altscan/lab_panel.pkl`) → `altscan/lab_engine.py` (backtest theo trọng số, phí/trượt theo thanh khoản, funding thật, universe top-N, lọc coin có trên OKX) → `altscan/lab_strats.py` (họ chiến lược) → `altscan/lab_run.py` (`data/altscan/lab_results.pkl`) → `altscan/lab_report.py` + `lab_doc.py` → `docs/QUANT_LAB.md`. Bốn mùa (chia long/short theo xu hướng BTC 50/200 + 20/100): `altscan/lab_seasons.py` → `docs/QUANT_LAB_SEASONS.md` (cache `data/altscan/lab_seasons.pkl`). Futures chỉ altcoin + chỉ số alt top 50, tách theo mùa/breadth/funding: `altscan/lab_alts.py` → `docs/QUANT_LAB_ALTS.md`. Bốn mùa live: `altscan/seasons.py` (mùa BTC, bối cảnh alt, khuyến nghị, bộ lọc long/short `season_*` trong config; gắn vào `altscan/run.py`, chat `mùa` trong `altscan/chatcmd.py`) → `docs/ALTSCAN_SEASONS.md`. Quỹ B (paper/OKX demo danh mục B): `altscan/fund_b.py` (+ `fund_b_check.py`, systemd `deploy/altscan/fund-b.*`) → `docs/FUND_B.md`.
6. Ngưỡng: `altscan/config.py`, hiệu chỉnh bằng `python -m altscan.calibrate` → `docs/ALTSCAN_CALIBRATION.md`. Deploy: `docs/DEPLOY_ALTSCAN.md`

## Data flow — OI Telegram (cron :45 UTC, GitHub giãn ~5 lần/ngày)

1. GHA cron `45 * * * *` UTC → `python -m botdown.run_oi_telegram --interval auto --no-liq`
2. `build_oi_panel_recent` — klines: spot/vision → Bybit → fapi; OI: Bybit → BN → Gate
3. `enrich_features` + live I/K only (`oi_live_signal`)
4. Format entry/SL/TP from TF table → `notify.telegram`
5. Dedupe: `botdown/reports/oi_telegram_sent.json` (Actions cache)

## Sources of truth

| Concern | File |
|---------|------|
| MACD % TP/SL BT | `botdown/engine_macd_rsi_bt.py` |
| OI scenarios A–K | `botdown/oi_liq_strategy.py` |
| Live I/K message | `botdown/oi_live_signal.py` |
| GHA-safe OI panel | `data_loaders/oi_history.py` |
| Altscan scores + HOT rule | `altscan/score.py` (ngưỡng `altscan/config.py`) |
| USDT.D | `data_loaders/usdt_d.py` |
| Agent playbook | `.cursor/skills/trading-bot/SKILL.md` |

## Anti-debt rules

1. **One kline facade for new code** — call `data_loaders` helpers; do not add inline Binance URLs in CLIs.
2. **One Telegram product for cron** — OI alerts; regime Telegram is archived.
3. **One MACD engine** — `botdown/engine_macd_rsi_bt.py`; do not revive `archive/botv2` MACD.
4. **One TV→OKX webhook** — `botdown/tradingview_okx_webhook.py`.
5. **Reports** — write under `botdown/reports/`; caches under `data/`.
6. **VN / VRE code** — never reintroduce under this repo; use `stock/` (equities) or `real-estate/` (property).
