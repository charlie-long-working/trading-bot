# Quỹ B — bot paper / OKX demo cho danh mục B

Code: `altscan/fund_b.py` (tín hiệu, sổ paper, khớp lệnh OKX demo, báo cáo), kiểm đối chiếu với lab: `altscan/fund_b_check.py`,
test: `tests/test_fund_b.py`, lịch: `deploy/altscan/fund-b.{service,timer}` (07:15 VN mỗi ngày). Tạo 08/12/2026.

## Chiến lược

Danh mục B của [QUANT_LAB.md](QUANT_LAB.md), không thêm gì:

| chân | tín hiệu | cỡ |
|---|---|---|
| Trend BTC | TB của sign(giá − EMA n)·0.5/vol30 với n = 20/50/100/200, long-short và long-flat | |w| ≤ 1.5 |
| Trend ETH | như trên | |w| ≤ 1.5 |
| Momentum | TB 8 biến thể: lợi nhuận L = 7/14/30/60 ngày, long top-k / short bottom-k (k = 10/20), top 100 volume 30 ngày, ≥ 30 ngày tuổi, có swap OKX | đổi rổ mỗi 7 ngày (thứ Sáu 00:00 UTC) |

Mỗi chân nhân hệ số k = 20% / biến động 60 ngày của chính nó (≤ 3), danh mục = TB 3 chân. Thường gross 0.2–0.6× vốn,
biến động ≈ 16%/năm. `--scale 1.5` để lên ~25%/năm.

## Kiểm tra code bot = backtest (`python -m altscan.fund_b_check`)

- Trọng số trend BTC/ETH khớp lab tuyệt đối (|Δ| = 0).
- Momentum: 90% ngày đổi rổ trùng hệt, trùng trọng số trung vị 100% (thấp nhất 94%) — lệch do xếp hạng volume theo ngày thay vì theo giờ.
- Chạy code bot qua engine lab (phí, trượt, funding thật):

| | SR | %/năm | DD% | SR 25–26 | %/năm 25–26 |
|---|---|---|---|---|---|
| Trend BTC | 0.63 | 22.7 | −40.4 | 0.56 | 18.4 |
| Trend ETH | 0.48 | 16.6 | −45.7 | 0.71 | 22.7 |
| Momentum | 1.02 | 22.4 | −23.7 | 1.57 | 48.7 |
| **Danh mục B (code bot)** | **1.08** | **17.4** | **−18.7** | **1.65** | **26.5** |
| Danh mục B (lab) | 1.04 | 16.7 | −19.0 | 1.61 | 25.8 |

## Chạy

```bash
PYTHONPATH=. .venv/bin/python -m altscan.fund_b                          # paper, chỉ in (không ghi sổ)
PYTHONPATH=. .venv/bin/python -m altscan.fund_b --commit --send          # ghi sổ paper + Telegram
PYTHONPATH=. .venv/bin/python -m altscan.fund_b --mode okx-demo          # xem lệnh OKX demo sẽ đặt (chưa gửi)
PYTHONPATH=. .venv/bin/python -m altscan.fund_b --mode okx-demo --commit --send
PYTHONPATH=. .venv/bin/python -m altscan.fund_b --status                 # NAV
```

- Paper: vốn ảo `--capital` (mặc định 10.000 USDT), khớp ở giá đóng cửa ngày, trừ phí 0.05% + trượt theo thanh khoản
  như lab, funding thật của Binance. Luôn chạy, kể cả ở chế độ okx-demo (làm mốc so sánh).
- OKX demo: lệnh market, margin cross, đòn bẩy `--leverage 3`, chỉnh vị thế về mục tiêu; bỏ lệnh < `--min-usd` hoặc
  thay đổi < `--band` (10%) mục tiêu. Tài khoản phải ở chế độ One-way. **Sub-account demo riêng**, khoá
  `FUND_B_OKX_DEMO_API_KEY`, `FUND_B_OKX_DEMO_API_SECRET`, `FUND_B_OKX_DEMO_PASSPHRASE` trong `/opt/altscan/.env` —
  **user tự nhập**. Không dùng chung `OKX_DEMO_*` của altscan: `okx_rebalance` đóng mọi vị thế ngoài mục tiêu nên sẽ
  đóng lệnh altscan mỗi sáng; code từ chối khi thiếu key hoặc trùng key altscan. Không có chế độ tiền thật.
- Sổ: `data/fund_b/fund_b.db` (bảng `nav`, `pos`). Chạy lại cùng ngày bị bỏ qua (trừ `--force`).

## VPS

`/etc/default/fund-b` quyết định chế độ (timer chỉ bật khi file này có):

```bash
echo 'FUND_B_ARGS="--commit --send"' > /etc/default/fund-b                       # paper
echo 'FUND_B_ARGS="--mode okx-demo --commit --send"' > /etc/default/fund-b       # + OKX demo
systemctl enable --now fund-b.timer ; journalctl -u fund-b
```

## Đánh giá sau vài tuần

So paper với kỳ vọng: SR ≈ 1, lỗ sâu ≈ −19% là bình thường; 1–2 tháng chưa nói được gì (SR 1 có xác suất lỗ một tháng
≈ 40%). So OKX demo với paper: chênh lớn = trượt giá/khớp lệnh thật khác giả định.
