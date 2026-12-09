---
name: trading-bot
description: >-
  Navigate and change the Trading-bot crypto repo (botdown engines, OI+USDT.D
  Telegram alerts on GitHub Actions, OKX Regime Fusion bot, MACD+RSI backtest/live
  bot, TradingView webhook, Binance Vision crawler, Streamlit OI dashboard, altscan
  300-altcoin scanner on a VPS). Use
  when editing Trading-bot, botdown, data_loaders, OI alerts, OKX bot, Binance/Gate
  fallbacks, or when the user mentions crypto live alerts / GHA oi-telegram — for
  OI scenario math use crypto-oi-usdtd; not for VN stocks (vn-stock) or gold (precious-metals).
---

# Trading-bot (crypto)

Repo: `Documents/Cursor/Trading-bot` (git, **public**: `charlie-long-working/trading-bot`).
Read this first instead of scanning the tree. Deep dives: [architecture.md](architecture.md), [entrypoints.md](entrypoints.md), `docs/ARCHITECTURE.md`.
Vận hành VPS Vultr (status, log, deploy, dry-run, Telegram không báo) → skill `vps-bot-ops`. OI playbook math → skill `crypto-oi-usdtd`. VN → `vn-stock`. Vàng/bạc → `precious-metals`.

## Agent rules

1. `PYTHONPATH=.` từ gốc repo, `.venv/bin/python` (3.13). Đọc `botdown/reports/` trước khi chạy lại.
2. Nhà chính: `botdown/` + `data_loaders/`. Không mở rộng `archive/`.
3. Không tạo Telegram client / webhook / engine MACD thứ hai (`notify/telegram.py` là duy nhất).
4. GHA: đừng giả định Binance `fapi` / `api.binance.com` chạy (451) — dùng fallback trong `oi_history.py`.
5. **Repo khác import từ đây**: `stock` và `precious-metals` dùng `botdown.engine_macd_rsi_bt` (kể cả `_ema`, `_rsi_wilder`), `engine_smc_bt`, `ml_ops`, `crypto_consensus`; `real-estate` dùng `data_loaders.liquidation_map`. Đổi tên/chữ ký → sửa cả repo kia. Để repo private sẽ cần `TB_CHECKOUT_TOKEN` ở CI của chúng.
6. Test Telegram luôn `--dry-run`. Lệnh đặt lệnh thật (OKX/ccxt) mặc định dry-run — không tắt nếu user chưa yêu cầu.

## Đang chạy thật trên VPS (cập nhật 09/12/2026 10:45 VN — đọc trước khi đụng altscan/Fund B)

Kiểm lại bằng skill `vps-bot-ops` (mục "Trạng thái nhanh") trước khi tin bảng này.

| Bot | Chế độ | Ghi chú |
|-----|--------|---------|
| `altscan.service` (15') | gửi Telegram thật (`ALTSCAN_ARGS=""`) | 513 coin/lượt, chat coin bật (`altscan/chatcmd.py`, long-poll `getUpdates` — **không** cho thứ gì khác poll token này) |
| Auto-trading altscan | `ALTSCAN_TRADE=okx-demo` (từ 08/12 16:52 VN) | sub-account demo `altscan01`, net mode, khoá `OKX_DEMO_*` trong `/opt/altscan/.env`; rủi ro 1%/lệnh, long+short, isolated ≤x5, 3 vị thế, dừng khi lỗ 3%/ngày. Coin không có trên OKX → chỉ báo tin |
| Short R thoát lệnh | **TP −15% / SL +10% / 48h** (từ 09/12 10:41 VN, `fade_sl_atr=None` trong `altscan/config.py`) | backtest 21–26: +0.13R/lệnh vs ATR 4/2 +0.06R; long HOT giữ TP20/SL10/72h (TP15 tệ hơn: −0.77 vs −0.58%/lệnh). Đã thử: L TP15/20, S ATR4/2, S 15/10 48h/72h — đừng chạy lại (`docs/ALTSCAN_FILTERS.md`) |
| Lọc bốn mùa | `season_filter="block"` (live từ 08/12 20:09) | mùa lúc deploy: **Đông** → không chặn gì; `long_gate=False` (user muốn nhận mọi long HOT) |
| `fund-b.timer` 07:15 VN | **paper** (`/etc/default/fund-b` = `--commit --send`) | chạy lần đầu 09/12. okx-demo **chờ** sub-account demo riêng (xem Quỹ B) |
| `swing-crypto.timer` 07:10 VN | gửi thật | BTC/ETH 1D/1W |
| Backup Drive (Mac) | launchd `local.trading-bot.drive-backup` mỗi giờ | `~/.local/bin/trading-bot-drive-backup.sh` (bản chép của `deploy/altscan/backup_to_drive.sh` — sửa xong phải chép lại) |

**Chờ user quyết (đừng tự làm):** okx-live (đề xuất rủi ro 0.5% + chỉ short); Fund B okx-demo cần user tạo sub-account demo thứ hai + tự nhập `FUND_B_OKX_DEMO_*`; push GitHub nhánh `feat/altscan-screener-filters`. Báo PnL (`9c716d9`) và backup Drive (`cdd5882`) đã commit; code deploy 08/12 Fund B + mùa **chưa commit** — VPS chạy working tree, không phải HEAD.

**Deploy:** test xanh → `ALTSCAN_SSH_KEY=~/.ssh/id_ed25519_charlie deploy/altscan/push.sh "$(cat ~/.config/vps-bot/host)"` (rsync toàn bộ + `setup_vps.sh` + restart; giữ DB, `.env`, `/etc/default/*`). VPS sshd chặn khi nối dồn dập → gộp lệnh vào một `ssh`. Không bao giờ nhập API key thay user.

## Trạng thái (15/11/2026)

- **Altscan (06/12/2026)**: `altscan/` quét top 300 coin perp Binance Futures 15'/lần, điểm A gom hàng / B breakout / C mạnh vs BTC / X tổng → HOT (B≥85 & 24h<30% hoặc X≥70, cooldown 6h), digest 4h, báo cáo 08:00 VN, tracker +20%/−10%/72h trong SQLite. Ngưỡng ở `altscan/config.py`, hiệu chỉnh `python -m altscan.calibrate` → `docs/ALTSCAN_CALIBRATION.md`. Chạy trên VPS Singapore (systemd, `deploy/altscan/push.sh`, `docs/DEPLOY_ALTSCAN.md`); mặc định `--dry-run` tới khi user bảo gửi thật. Client Binance bulk: `data_loaders/binance_futures.py` (không chạy trên GHA — 451).

- **Swing 1D/1W chạy trên VPS altscan** (từ 06/12/2026): systemd `swing-crypto.timer` 07:10 VN, log `journalctl -u swing-crypto`; launchd `com.cursor.swing-crypto` trên Mac đang **disabled** (bật lại: `launchctl enable gui/$UID/com.cursor.swing-crypto && launchctl bootstrap gui/$UID ~/Library/LaunchAgents/com.cursor.swing-crypto.plist`) → `botdown/run_swing_signals.py` (OI G/K/I trên nến ngày đã đóng, TP8/SL3/10 nến, chỉ báo khi kịch bản vừa bật + MACD+RSI pct EMA) + bản tin xu hướng tuần BTC/ETH. Module chung cho cả stock/precious-metals: `botdown/swing_common.py` (đổi API thì sửa 3 repo). Log `~/Library/Logs/swing/crypto.log`, dedupe `data/swing/swing_sent.json`. H1/H4 vẫn ở GitHub Actions.

- OI alerts **bật lại 15/11/2026** (bị `disabled_inactivity` 22/10–15/11). Repo public: 60 ngày không push GitHub lại tắt — bật bằng `gh workflow enable oi-telegram-alerts.yml`. Cron `45 * * * *` bị giãn còn ~5 lần/ngày.
- Đã sửa 15/11 (`9da9903`): text Telegram được `html.escape` — trước đó cảnh báo K bị Telegram từ chối (`<` thô) mà job vẫn xanh. Thêm text mới vào tin HTML thì luôn escape.
- Cache local cũ: `data/macro/usdt_d_daily.csv` dừng 2026-08-22 và loader không kiểm tra ngày cuối → scan local (dashboard, `run_oi_telegram` trên máy) dùng USDT.D phẳng. GHA không bị vì mỗi lần chạy không có cache.
- `run_okx_bot._size_to_sz` làm tròn số hợp đồng về 0 với `--size-usdt 100` (BTC/ETH); cần khoá OKX kể cả `--paper`.
- Dockerfile hỏng (CMD trỏ `dashboard.app` đã chuyển vào `archive/`).
- Hai bộ tên env OKX: `run_okx_bot` đọc `OKX_SECRET_KEY/OKX_PASSPHRASE/OKX_DEMO`; ccxt (`exchange_factory`) đọc `OKX_API_SECRET/OKX_API_PASSPHRASE/OKX_SANDBOX`.

## Quant lab — chiến lược đã kiểm (08/12/2026, chi tiết `docs/QUANT_LAB.md`)

Dữ liệu 670 perp Binance 1h + funding 2021→12/2026, phí 0.05% + trượt 0.02–0.15%/chiều, funding thật. Kiểm bằng ensemble
(TB mọi tham số), thiết kế 2021–24 / holdout 2025–26, walk-forward, phí ×2. Đọc báo cáo trước khi chạy lại; thêm họ mới vào
`altscan/lab_strats.py` (`FAMILIES`) rồi `lab_run --only <họ>` + `lab_report`.

- **Có lợi thế (SR ensemble cả kỳ / holdout 25–26):** trend EMA ngày BTC (0.55 / 0.55), ETH (0.52 / 0.70); momentum chéo
  30 ngày long top/short bottom, đổi tuần, chỉ coin có trên OKX (0.92 / 1.46, có thiên lệch sống sót). Gần như không tương quan
  nhau và với BTC → danh mục B (vol-target 20% mỗi cái, chia đều): SR ~1.0, DD −19%, năm 2022 −10%.
- **Cash & carry:** 13%/năm chỉ khi dùng coin nhỏ không có spot OKX; bản OKX (spot+swap, ≥1 năm) ≈ 0 trong 2025–26, +5…12% năm bull.
- **Không có lợi thế sau phí — đừng thử lại cùng dạng:** đảo chiều 1–5 ngày, short coin pump 24h (trả funding âm sâu),
  fade funding cực đoan, carry funding chéo, cặp đôi z-score (majors hay top 20), giữ BTC theo giờ/thứ, low-vol, đổi alt/BTC;
  short coin mới niêm yết có lãi TB nhưng DD −88%.
- Walk-forward chọn tham số tốt nhất thường thua ensemble → tham số không ổn định; dùng ensemble.
- Funding OKX ≈ Binance với coin lớn (3 tháng gần nhất). Danh sách OKX + ngày niêm yết: `data/altscan/okx_instruments.json`.

## Bốn mùa BTC + futures chỉ alt (08/12/2026)

Chi tiết: `docs/QUANT_LAB_SEASONS.md`, `docs/QUANT_LAB_ALTS.md`, bot: `docs/ALTSCAN_SEASONS.md`. Mùa = nến ngày BTC:
Xuân (giá > SMA200, SMA50 < SMA200), Hạ (cả hai trên), Thu (giá < SMA200, SMA50 > SMA200), Đông (cả hai dưới).
Không chạy lại cùng nghiên cứu; đọc báo cáo.

- **Chia long/short theo mùa không cải thiện danh mục B.** Trend BTC: cổng mùa ≈ không đổi; ETH cải thiện nhẹ 2021–24.
  Long-only theo mùa ≈ 0 ở 2025–26 (bỏ mất chân short năm 2026). Nghiêng momentum theo mùa làm hỏng nó
  (holdout SR 1.46 → 0.64 → 0.18). Danh mục 4 mùa (tỷ trọng fit 21–24): holdout SR 1.33 vs B 1.67, DD thấp hơn.
  → Hướng do EMA từng tài sản quyết định; mùa chỉ để chỉnh quy mô/bối cảnh.
- **Futures chỉ alt:** giữ chỉ số alt top 50 −8%/năm, DD −97%; long alt/short BTC âm; đuổi altseason (tỉ số alt/BTC trên MA) âm;
  trend chỉ số alt ≈ 0 (short alt trả funding −19%/năm). Chỉ momentum chéo trung tính trong alt có lợi thế
  (OKX: SR 0.90, holdout 1.42), trùng chân momentum của B.
- **Khi nào rổ alt lãi:** mùa Xuân (+216%/năm), funding alt âm (+149%/năm), sau khi alt yếu hơn BTC 30 ngày.
  Lỗ: mùa Hạ (−68%/năm), sau khi alt vừa mạnh hơn BTC (−56%/năm), vol BTC cao.
- **Long HOT altscan (TP20/SL10) âm ở mọi mùa** (Xuân −1.67, Hạ −0.79, Thu −0.14, Đông −0.26 %/lệnh, ~4.000 lệnh 2021–26).
  Short R chỉ dương ở Hạ (+0.45, cả 2 giai đoạn).
- **Bot (`altscan/seasons.py`, cấu hình `season_*` trong `altscan/config.py`):** mặc định `season_filter="block"`:
  long chỉ Thu/Đông, short chỉ Hạ/Đông, ngoại lệ funding alt < −2%/năm → cho long. Tín hiệu bị chặn lưu shadow `SL`/`SR`
  (tracker chấm, không gửi, executor không vào lệnh). `"tag"` = gửi hết, chỉ gắn nhãn. Tin đổi mùa + bản tin mùa sau
  báo cáo 08:00 VN + chat `mùa`/`/mua` (đọc meta `season_msg`). Deploy chép thêm `data/altscan/okx_instruments.json`
  (universe momentum = coin có swap OKX). Test: `tests/test_altscan_seasons.py`.

## Quỹ B — bot paper / OKX demo (08/12/2026, `docs/FUND_B.md`)

- `altscan/fund_b.py`: hàm tín hiệu thuần (`trend_weight`, `mom_universe`, `mom_weight`, `vt_scale`, `targets`) giống lab;
  `paper_step` (sổ SQLite, phí/trượt như lab, funding Binance), `okx_rebalance` (OKX demo, cross, net mode, lệnh market).
  Sửa tín hiệu → chạy `python -m altscan.fund_b_check` (phải giữ trend |Δ| = 0, B SR ≈ 1.04–1.08) + `tests/test_fund_b.py`.
- **okx-demo phải dùng sub-account riêng** (`FUND_B_OKX_DEMO_API_KEY/_API_SECRET/_PASSPHRASE`): `okx_rebalance` đóng
  mọi vị thế ngoài mục tiêu của nó (và tính vốn = cả tài khoản), nên dùng chung `OKX_DEMO_*` với altscan sẽ đóng lệnh
  altscan mỗi sáng. `okx_demo_client()` báo lỗi khi thiếu key hoặc trùng key altscan (paper vẫn chạy, lỗi hiện trong tin).
- Không có chế độ tiền thật; khoá OKX demo do user tự nhập. `OKXSwap.market/set_leverage` có thêm `td_mode`/`mgn_mode`
  (mặc định isolated cho altscan executor).
- VPS: `fund-b.service/.timer` (07:15 VN), bật khi có `/etc/default/fund-b`; log `journalctl -u fund-b`.

## Where to change what

| Task | Touch |
|------|--------|
| Live OI alert text / I+K | `botdown/oi_live_signal.py` |
| OI dashboard | `botdown/dashboard_oi_playbook.py` (`python run_strategy_dashboard.py`, :8501) |
| OI scenarios A–K | `botdown/oi_liq_strategy.py` |
| Fetch OI/klines/funding | `data_loaders/oi_history.py` |
| USDT.D | `data_loaders/usdt_d.py` |
| Liquidation map | `data_loaders/liquidation_map.py` |
| Telegram send | `notify/telegram.py` + `botdown/run_oi_telegram.py` |
| Cron | `.github/workflows/oi-telegram-alerts.yml` |
| OKX Fusion live | `run_okx_bot.py`, `signals/okx_signal.py`, `exchange/okx_client.py`, `strategy/*` |
| MACD backtest (SoT) | `botdown/engine_macd_rsi_bt.py`, `botdown/run_backtest_macd_rsi.py` |
| MACD live ccxt | `botdown/bot_macd_rsi.py`, `botdown/exchange_factory.py` |
| TradingView → OKX | `botdown/tradingview_okx_webhook.py` |
| Downtrend short MTF | `botdown/bot.py`, `botdown/strategy*.py`, `engine*.py` |
| Consensus / registry | `botdown/crypto_consensus.py`, `botdown/ml_ops.py` |
| Pine | `tradingview/*.pine` |

## Quick commands

```bash
cd /Users/namnguyen/Documents/Cursor/Trading-bot
export PYTHONPATH=.
PY=.venv/bin/python
$PY -m botdown.run_oi_telegram --dry-run --interval 1h --no-liq
$PY -m botdown.run_oi_scenarios --interval 1h,4h --refresh
$PY -m botdown.run_liquidation_map --symbol BTCUSDT
$PY -m botdown.run_backtest_macd_rsi --interval 1d --exit pct --tp-pct 0.10 --sl-pct 0.04
$PY run_okx_signal_only.py --symbols BTCUSDT --market swap --interval 1h
gh workflow list ; gh run list --limit 10
```

## Trace OI alert

GHA run → `run_oi_telegram` → `build_oi_panel_recent` (nguồn: vision klines / Gate OI / Gate funding) → `enrich_features` → I/K → `format_oi_telegram` → `notify.telegram` (xem log `SEND FAIL`).

Khi thêm entrypoint hoặc file nguồn sự thật: thêm một dòng vào `docs/ARCHITECTURE.md` và [entrypoints.md](entrypoints.md).

## Tests

`PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -t .` — offline (synthetic OHLC, mocked network/Telegram):
`test_swing_common.py` (weekly trend, resample, HTML escape, message split, dedupe store), `test_run_swing_signals.py`
(edge-trigger, levels, dedupe across runs, heartbeat, failed send not stored), `test_oi_telegram_format.py` (K `<` regression).
