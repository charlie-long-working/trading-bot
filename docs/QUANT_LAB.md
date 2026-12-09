# Quant lab — tìm chiến lược crypto có lợi thế thật (2021 → 12/2026)

Tạo bởi `python -m altscan.lab_run` rồi `python -m altscan.lab_report` (cập nhật 08/12/2026).
Mã: `altscan/lab_panel.py` (dữ liệu), `lab_engine.py` (backtest theo trọng số), `lab_strats.py` (các họ chiến lược),
`lab_report.py` (kiểm định). Nghiên cứu trước về breakout/HOT: [ALTSCAN_CYCLES.md](ALTSCAN_CYCLES.md).

## 1. Kết luận

- **Đáng giữ (lợi thế qua được kiểm tra ngoài mẫu):** trend theo EMA trên **BTC** và **ETH** (khung ngày, giữ vài tuần),
  và **momentum chéo** (long 10–20 coin mạnh nhất 30 ngày, short 10–20 coin yếu nhất, đổi rổ mỗi tuần, chỉ coin có trên OKX).
  Mỗi cái riêng lẻ chỉ SR ≈ 0.5–0.9 và có năm lỗ (2022). Ghép lại vì gần như không tương quan → danh mục B
  SR ≈ 1.0, lỗ sâu nhất ≈ −19% ở mức biến động 16%/năm; 2025–2026 (dữ liệu chưa dùng để chọn) SR ≈ 1.6.
- **Cash & carry** (short perp + mua spot ăn funding): con số đẹp (13%/năm) chỉ có khi cho phép mọi coin top 50 Binance —
  phần lớn là coin nhỏ **không có spot trên OKX**. Bản giao dịch được trên OKX chỉ lãi trong năm bull (2023–2024: +5…12%),
  **≈ 0 trong 2025–2026**. Dùng như chỗ để tiền nhàn rỗi khi funding cao, không phải nguồn lãi chính.
- **Không có lợi thế sau phí** (đừng làm): mọi thứ ngắn hạn — đảo chiều 1–5 ngày, short coin vừa pump 24h, fade funding cực đoan,
  carry funding chéo, cặp đôi z-score, chọn giờ/thứ trong tuần để giữ BTC, low-vol, đổi alt/BTC theo xu hướng tỉ số.
  Phí + trượt + funding ăn hết, hoặc lợi thế giá vốn đã âm. Short coin mới niêm yết có lãi trung bình nhưng lỗ sâu −88% → không dùng.
- Đòn bẩy không tạo ra lợi thế: chiến lược ngắn hạn âm thì đòn bẩy chỉ làm cháy nhanh hơn. Với chiến lược có lợi thế,
  đòn bẩy hợp lý là để danh mục đạt ~20–30% biến động/năm (×1.5–2 so với bảng), chấp nhận lỗ sâu ~−30…−40%.

## 2. Dữ liệu và cách kiểm tra

- 670 hợp đồng perp USDT từng giao dịch trên Binance (kể cả coin đã chết), nến 1h + funding thật, 01/2021 → 06/12/2026.
  BTC/ETH tải thêm từ Binance Vision. Universe mỗi ngày: top N theo volume 30 ngày, ≥ 30 ngày tuổi.
- Chi phí mỗi chiều: phí taker 0.05% + trượt theo thanh khoản (≥ $500M/ngày 0.02%, ≥ $50M 0.05%, còn lại 0.15%).
  Funding trả/nhận theo giờ thật. Cash & carry tính phí ×3 (thêm chân spot 0.1%).
- Kiểm tra (để tránh "khớp ngưỡng cho vài coin thắng" như lần trước):
  1. **Ensemble không chọn tham số**: lấy trung bình mọi biến thể của một họ (ví dụ trend BTC = TB của EMA 20/50/100/200 × long-short/long-flat).
  2. **Thiết kế 2021-03 → 2024-12, holdout 2025-01 → 2026-12**: luật chọn danh mục chỉ nhìn giai đoạn thiết kế.
  3. **Walk-forward** chọn tham số tốt nhất 365 ngày trước, giữ 91 ngày (cột WF). Thường kém ensemble → tham số tốt nhất không ổn định.
  4. **Phí ×2**, tách theo regime / tháng / thứ / giờ, tương quan với BTC.
- Đã thử 142 biến thể trong 14 họ. Với ngần ấy lần thử, SR in-sample ~0.9 có thể chỉ do may;
  chỉ tin cái gì dương ở cả hai giai đoạn và ở mức ensemble.
- Đối chiếu funding OKX vs Binance (3 tháng gần nhất, 20 coin lớn): gần như bằng nhau (BTC 5.3% vs 5.5%/năm).

## 3. Tổng kết theo họ chiến lược

SR = Sharpe năm hoá (lợi nhuận ngày, sau mọi chi phí, 1× gross). WF = walk-forward chọn tham số.

| họ | chiến lược | số biến thể | SR tốt nhất | SR trung vị | WF SR | WF %/năm |
|---|---|---|---|---|---|---|
| cash_and_carry | Cash & carry (short perp + mua spot, ăn funding) | 8 | 5.97 | 5.13 | 3.82 | 10.1 |
| cash_and_carry_okx | Cash & carry, chỉ coin có spot+swap OKX, ≥1 năm tuổi | 8 | 4.64 | 4.14 | 4.26 | 3.5 |
| xs_momentum_okx | Momentum chéo, chỉ coin có trên OKX | 8 | 1.15 | 0.62 | -0.15 | -4.3 |
| xs_momentum | Momentum chéo (long mạnh/short yếu, tuần) | 8 | 0.92 | 0.6 | 0 | 0.2 |
| ts_trend | Trend theo EMA (BTC, ETH, rổ top 20) | 24 | 0.8 | 0.36 | 0.32 | 14.9 |
| new_listing_short | Short coin mới niêm yết | 18 | 0.43 | 0.22 | -0.21 | -17.2 |
| funding_carry_ls | Carry funding chéo (long funding âm/short funding dương) | 12 | 0.14 | -0.07 | -0.46 | -14.9 |
| alt_btc_switch | Đổi alt/BTC theo xu hướng tỉ số | 8 | 0.31 | -0.1 | -0.23 | -5.1 |
| funding_fade | Fade funding cực đoan | 12 | 0.48 | -0.25 | -0.52 | -29 |
| low_vol | Low-vol (long ít biến động/short biến động mạnh) | 6 | -0.2 | -0.27 | -0.24 | -9.6 |
| pump_fade | Short coin vừa pump 24h | 12 | -0 | -0.86 | -0.57 | -35.4 |
| xs_reversal | Đảo chiều ngắn hạn chéo (long giảm/short tăng, ngày) | 6 | -1.1 | -1.25 | -1.44 | -61.1 |
| pairs_zscore | Cặp đôi z-score top 20 | 8 | -0.45 | -1.4 | -1.04 | -32.3 |
| btc_hours | Giữ BTC theo giờ/ngày trong tuần (chọn walk-forward) | 4 | -0.18 | -2.32 | -0.93 | -19.7 |

### Ensemble: giai đoạn thiết kế vs holdout

| chiến lược (TB mọi biến thể) | SR 21–24 | %/năm 21–24 | SR 25–26 | %/năm 25–26 | DD% 25–26 | SR cả kỳ | t | DD% cả kỳ |
|---|---|---|---|---|---|---|---|---|
| Cash & carry (mọi coin top 50 Binance) | 7.63 | 13.8 | 4.2 | 13.6 | -2.6 | 5.76 | 13.85 | -2.6 |
| Cash & carry (coin có spot+swap OKX) | 6.26 | 4.4 | -0.84 | -0.3 | -0.9 | 4.62 | 11.11 | -0.9 |
| Short coin mới (hedge BTC) | 0.55 | 32.7 | 0.01 | 0.7 | -88.8 | 0.33 | 0.8 | -88.8 |
| Trend BTC | 0.54 | 20 | 0.55 | 18.4 | -27 | 0.55 | 1.31 | -40.5 |
| Momentum chéo (coin có trên OKX) | 0.49 | 7.4 | 1.46 | 45.2 | -24.2 | 0.92 | 2.22 | -24.2 |
| Trend ETH | 0.44 | 15.8 | 0.7 | 22.5 | -25.8 | 0.52 | 1.25 | -45.8 |
| Trend rổ top 20 | 0.33 | 6 | 0.16 | 2.7 | -14.4 | 0.28 | 0.66 | -37.3 |
| Carry funding chéo | 0.25 | 4.9 | -0.51 | -21.6 | -64.9 | -0.14 | -0.33 | -64.9 |
| Momentum chéo | 0.18 | 4.2 | 1.53 | 58.9 | -18.7 | 0.76 | 1.83 | -45.4 |
| funding_fade:long | 0.16 | 8.2 | -0.83 | -72.4 | -95.2 | -0.28 | -0.68 | -95.2 |
| new_listing_short:trần | 0.14 | 10.8 | 0.1 | 8.6 | -84.5 | 0.12 | 0.3 | -89.4 |
| Đổi alt/BTC | 0.12 | 2.7 | -0.06 | -1.3 | -36.1 | 0.06 | 0.15 | -42.5 |
| alt_btc_switch:lf | 0.1 | 1.4 | -0.99 | -12.2 | -29.7 | -0.23 | -0.55 | -49.8 |
| btc_hours:weekday | -0.32 | -5.1 | -0.14 | -1.5 | -14.4 | -0.27 | -0.66 | -29.3 |
| Short funding cực đoan | -0.53 | -11.6 | -0.34 | -17.6 | -67.1 | -0.39 | -0.95 | -75.3 |
| low_vol | -0.53 | -14.5 | -0.21 | -9.3 | -59.5 | -0.37 | -0.9 | -70 |
| Short coin pump 24h | -0.91 | -39.6 | -0.92 | -90.4 | -96.6 | -0.85 | -2.03 | -99.2 |
| pump_fade:hedged | -1.27 | -47.5 | -1.24 | -119.7 | -97.5 | -1.13 | -2.71 | -99.6 |
| Cặp đôi majors | -1.42 | -38.7 | 0.5 | 9.7 | -24.3 | -0.9 | -2.17 | -85.5 |
| Đảo chiều ngắn hạn | -1.43 | -38.7 | -1.87 | -82.7 | -86.1 | -1.58 | -3.79 | -97.2 |
| pairs_zscore:top20 | -2.07 | -76.5 | -3.43 | -196.3 | -98.5 | -2.6 | -6.24 | -99.9 |
| btc_hours:hour | -7.15 | -99.4 | -8.61 | -89.8 | -82.5 | -7.49 | -17.99 | -99.6 |

### Phí ×2

|  | SR phí thường | SR phí ×2 | %/năm phí ×2 |
|---|---|---|---|
| Cash & carry (coin có spot+swap OKX) | 4.62 | 1.75 | 1.4 |
| Cash & carry (mọi coin top 50 Binance) | 5.76 | 2.98 | 8 |
| Momentum chéo (coin có trên OKX) | 0.92 | 0.66 | 14.4 |
| Trend BTC | 0.55 | 0.46 | 16.5 |
| Trend ETH | 0.52 | 0.45 | 15.6 |
| Trend rổ top 20 | 0.28 | 0.15 | 2.6 |
| Momentum chéo | 0.76 | 0.52 | 15.4 |
| Short coin mới (hedge BTC) | 0.33 | 0.25 | 16.7 |
| Đổi alt/BTC | 0.06 | -0.21 | -4.7 |
| Carry funding chéo | -0.14 | -0.75 | -22 |
| Short funding cực đoan | -0.39 | -0.69 | -24 |
| Short coin pump 24h | -0.85 | -1.21 | -81 |
| Cặp đôi majors | -0.9 | -1.21 | -30.2 |
| Đảo chiều ngắn hạn | -1.58 | -3.02 | -102.1 |

### Lãi đến từ đâu (%/năm ở 1× gross, cả kỳ)

|  | giá | funding | phí+trượt | gross TB |
|---|---|---|---|---|
| Cash & carry (coin có spot+swap OKX) | 0 | 4.3 | -1.4 | 0.3 |
| Cash & carry (mọi coin top 50 Binance) | 0 | 19.5 | -5.7 | 0.7 |
| Momentum chéo (coin có trên OKX) | 19.6 | 6.1 | -5.6 | 0.8 |
| Trend BTC | 27.2 | -4.8 | -3 | 0.8 |
| Trend ETH | 24.7 | -4.2 | -2.4 | 0.6 |
| Trend rổ top 20 | 8 | -0.8 | -2.3 | 0.4 |
| Momentum chéo | 16 | 13.5 | -7.1 | 1 |
| Short coin mới (hedge BTC) | 43.4 | -16.1 | -5.3 | 1.4 |
| Đổi alt/BTC | 13.1 | -5.7 | -6 | 1 |
| Carry funding chéo | -45 | 59.1 | -18.1 | 1 |
| Short funding cực đoan | -14.6 | 11.3 | -10.4 | 0.2 |
| Short coin pump 24h | 19.5 | -51.8 | -24.4 | 0.3 |
| Cặp đôi majors | -15.7 | 0.8 | -7.7 | 1 |
| Đảo chiều ngắn hạn | 5.8 | -10.5 | -48.7 | 1 |

Đọc bảng: carry funding chéo nhận +59%/năm funding nhưng mất −45% vì coin funding cao tiếp tục tăng; short coin pump 24h thắng
về giá (+20%) nhưng trả −52% funding (coin pump funding âm sâu); đảo chiều ngắn hạn mất −49%/năm phí.

## 4. Theo giai đoạn thị trường (%/năm trung bình trong các ngày thuộc giai đoạn)

BTC tăng/giảm: giá so với SMA200 và SMA50 so với SMA200. Alt mạnh hơn BTC: trung vị % 30 ngày của top 50 alt hơn BTC > 5 điểm
(yếu hơn: < −10). Vol: biến động 30 ngày của BTC theo tercile (chỉ dùng dữ liệu đến hôm đó). Đi ngang: BTC 30 ngày trong ±5%.

|  | BTC giảm (774d) | BTC tăng (916d) | Chuyển tiếp (416d) |
|---|---|---|---|
| Cash & carry (coin có spot+swap OKX) | -0 | 7 | 0 |
| Cash & carry (mọi coin top 50 Binance) | 6 | 14 | 27 |
| Momentum chéo (coin có trên OKX) | 10 | 24 | 29 |
| Trend BTC | 12 | 6 | 63 |
| Trend ETH | 12 | 5 | 58 |
| Trend rổ top 20 | 2 | -5 | 32 |
| Momentum chéo | 9 | 28 | 35 |
| Short coin mới (hedge BTC) | -22 | 59 | 22 |
| Đổi alt/BTC | -9 | 16 | -12 |
| Carry funding chéo | -26 | -1 | 31 |
| Short funding cực đoan | -16 | 1 | -42 |
| Short coin pump 24h | -71 | -45 | -56 |
| Cặp đôi majors | -15 | -17 | -49 |
| Đảo chiều ngắn hạn | -62 | -45 | -56 |
| Giữ BTC | 10 | 23 | 4 |

|  | Alt mạnh hơn BTC (599d) | Alt yếu hơn BTC (546d) | Alt ≈ BTC (961d) |
|---|---|---|---|
| Cash & carry (coin có spot+swap OKX) | 6 | 1 | 2 |
| Cash & carry (mọi coin top 50 Binance) | 25 | 8 | 10 |
| Momentum chéo (coin có trên OKX) | 38 | -7 | 24 |
| Trend BTC | -9 | 22 | 36 |
| Trend ETH | 2 | 9 | 33 |
| Trend rổ top 20 | -4 | 8 | 9 |
| Momentum chéo | 39 | -3 | 27 |
| Short coin mới (hedge BTC) | 21 | 38 | 13 |
| Đổi alt/BTC | -6 | -21 | 19 |
| Carry funding chéo | 37 | -0 | -32 |
| Short funding cực đoan | 13 | -19 | -27 |
| Short coin pump 24h | -21 | -88 | -61 |
| Cặp đôi majors | -47 | 4 | -23 |
| Đảo chiều ngắn hạn | -45 | -40 | -66 |
| Giữ BTC | -47 | 34 | 42 |

|  | Vol cao (194d) | Vol thấp (1214d) | Vol vừa (698d) |
|---|---|---|---|
| Cash & carry (coin có spot+swap OKX) | 4 | 2 | 3 |
| Cash & carry (mọi coin top 50 Binance) | 5 | 11 | 21 |
| Momentum chéo (coin có trên OKX) | -33 | 19 | 37 |
| Trend BTC | -25 | 25 | 23 |
| Trend ETH | -1 | 15 | 29 |
| Trend rổ top 20 | -27 | 5 | 14 |
| Momentum chéo | -54 | 16 | 55 |
| Short coin mới (hedge BTC) | 72 | 58 | -54 |
| Đổi alt/BTC | -1 | 0 | 4 |
| Carry funding chéo | -18 | -12 | 13 |
| Short funding cực đoan | 36 | -20 | -16 |
| Short coin pump 24h | 32 | -55 | -84 |
| Cặp đôi majors | -4 | -35 | -6 |
| Đảo chiều ngắn hạn | -20 | -60 | -52 |
| Giữ BTC | -75 | 9 | 49 |

|  | Có xu hướng (1473d) | Đi ngang (BTC 30d < ±5%) (633d) |
|---|---|---|
| Cash & carry (coin có spot+swap OKX) | 4 | 1 |
| Cash & carry (mọi coin top 50 Binance) | 16 | 9 |
| Momentum chéo (coin có trên OKX) | 17 | 26 |
| Trend BTC | 26 | 3 |
| Trend ETH | 30 | -11 |
| Trend rổ top 20 | 11 | -9 |
| Momentum chéo | 15 | 41 |
| Short coin mới (hedge BTC) | -5 | 86 |
| Đổi alt/BTC | -7 | 22 |
| Carry funding chéo | -9 | 7 |
| Short funding cực đoan | -26 | 15 |
| Short coin pump 24h | -27 | -125 |
| Cặp đôi majors | -18 | -32 |
| Đảo chiều ngắn hạn | -35 | -95 |
| Giữ BTC | 10 | 25 |

Điểm chính: trend BTC/ETH kiếm nhiều nhất ở giai đoạn chuyển tiếp và khi có xu hướng, gần như 0 khi đi ngang, lỗ khi vol cực cao.
Momentum chéo tốt khi alt mạnh hơn BTC và khi đi ngang, lỗ nặng khi vol cực cao (đảo chiều đột ngột) — đó là lúc trend
cũng lỗ, nên giảm đòn bẩy khi BTC vol 30 ngày vào nhóm cao.

## 5. Theo năm, tháng, thứ, giờ

|  | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|
| Cash & carry (coin có spot+swap OKX) | 0 | -0 | 5 | 12 | 0 | -1 |
| Cash & carry (mọi coin top 50 Binance) | 28 | -1 | 5 | 21 | 7 | 19 |
| Momentum chéo (coin có trên OKX) | 20 | -9 | -1 | 18 | 42 | 46 |
| Trend BTC | -14 | -4 | 42 | 52 | 0 | 35 |
| Trend ETH | 27 | -10 | 11 | 33 | 21 | 23 |
| Trend rổ top 20 | 18 | -13 | 4 | 14 | -5 | 10 |
| Momentum chéo | 42 | -39 | 5 | 8 | 53 | 61 |
| Short coin mới (hedge BTC) | -8 | 23 | 51 | 59 | 25 | -24 |
| Đổi alt/BTC | 9 | 2 | 12 | -12 | 5 | -8 |
| Carry funding chéo | 36 | -14 | 16 | -18 | 28 | -69 |
| Short funding cực đoan | -31 | 1 | 2 | -18 | 5 | -39 |
| Short coin pump 24h | -49 | -26 | 4 | -82 | -96 | -78 |
| Cặp đôi majors | -42 | -53 | -41 | -12 | -14 | 32 |
| Đảo chiều ngắn hạn | -14 | -41 | -55 | -38 | -92 | -68 |
| Giữ BTC | 26 | -82 | 104 | 93 | 2 | -60 |

|  | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Cash & carry (coin có spot+swap OKX) | 3 | 8 | 9 | 2 | 1 | 1 | 0 | 1 | -0 | -1 | 4 | 8 |
| Cash & carry (mọi coin top 50 Binance) | 11 | 4 | 32 | 28 | 12 | 7 | 2 | 13 | 5 | 7 | 22 | 20 |
| Momentum chéo (coin có trên OKX) | 36 | -23 | 26 | 22 | 41 | 9 | 14 | 12 | 35 | 36 | -16 | 44 |
| Trend BTC | 90 | 85 | -6 | -36 | -8 | 62 | -30 | -24 | -49 | 50 | 86 | 42 |
| Trend ETH | 26 | 109 | -0 | -13 | 31 | 8 | 20 | 87 | -37 | -29 | 56 | -26 |
| Trend rổ top 20 | 5 | 5 | -6 | -21 | 0 | -6 | -17 | 12 | 16 | -3 | 53 | 26 |
| Momentum chéo | 70 | -41 | 54 | 26 | -11 | 15 | -10 | 1 | 61 | 45 | 24 | 31 |
| Short coin mới (hedge BTC) | 222 | -47 | 7 | -25 | 71 | 23 | 13 | 11 | -24 | 138 | -61 | -63 |
| Đổi alt/BTC | -1 | 1 | 4 | 26 | -21 | 13 | -23 | -6 | -50 | 34 | -6 | 52 |
| Carry funding chéo | 74 | -80 | -9 | 57 | -40 | 14 | -53 | 98 | -11 | -107 | -0 | 7 |
| Short funding cực đoan | 23 | -25 | -52 | -69 | 5 | -7 | -23 | -45 | -15 | 5 | -17 | 70 |
| Short coin pump 24h | -110 | 59 | -122 | -183 | 2 | -18 | -1 | -71 | -159 | -3 | -116 | 73 |
| Cặp đôi majors | 11 | -1 | 28 | -31 | -62 | -37 | -25 | -8 | -15 | -37 | -71 | -12 |
| Đảo chiều ngắn hạn | -138 | -16 | -12 | -34 | -61 | -77 | -60 | -30 | -64 | -32 | -47 | -77 |
| Giữ BTC | 45 | 52 | 154 | -8 | -77 | -120 | 100 | -2 | 36 | 134 | -45 | -104 |

|  | T2 | T3 | T4 | T5 | T6 | T7 | CN |
|---|---|---|---|---|---|---|---|
| Cash & carry (coin có spot+swap OKX) | 3 | 3 | 3 | 3 | 3 | 3 | 3 |
| Cash & carry (mọi coin top 50 Binance) | 13 | 10 | 13 | 13 | 15 | 17 | 16 |
| Momentum chéo (coin có trên OKX) | 28 | -5 | 43 | 20 | 24 | -35 | 66 |
| Trend BTC | 62 | -65 | 65 | -39 | 82 | 6 | 25 |
| Trend ETH | -15 | -63 | 37 | 26 | 67 | 13 | 60 |
| Trend rổ top 20 | -13 | -61 | 13 | -5 | 52 | 17 | 32 |
| Momentum chéo | 34 | -8 | 75 | 30 | -13 | -40 | 81 |
| Short coin mới (hedge BTC) | 169 | 113 | 89 | 28 | -92 | -117 | -37 |
| Đổi alt/BTC | -21 | 1 | -28 | 41 | -12 | 5 | 23 |
| Carry funding chéo | 17 | 23 | 27 | -16 | 2 | -9 | -71 |
| Short funding cực đoan | 2 | 37 | -21 | -11 | -49 | -26 | -27 |
| Short coin pump 24h | 13 | -40 | -146 | 28 | -136 | -103 | -11 |
| Cặp đôi majors | 17 | 39 | -45 | -53 | -85 | -5 | -27 |
| Đảo chiều ngắn hạn | -66 | -51 | -73 | -39 | -82 | -37 | -26 |
| Giữ BTC | 94 | -15 | 109 | -121 | -17 | -13 | 64 |

Không thấy mùa vụ ổn định: dấu theo tháng/thứ đổi giữa các chiến lược và nhiễu lớn (mỗi ô chỉ ~25–90 ngày).
Kiểm tra trực tiếp "chỉ giữ BTC vào giờ/thứ tốt (chọn walk-forward)" thua sau phí (bảng mục 3).

Lợi nhuận trung bình BTC theo giờ (bp/giờ, UTC; giờ VN = UTC+7):

| giờ | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 | dương/6 năm | TB bp |
|---|---|---|---|---|---|---|---|---|
| 00 UTC (07 VN) | 4.7 | -3 | 5.7 | 1.3 | -4.3 | 1.2 | 4 | 0.8 |
| 01 UTC (08 VN) | 4.1 | -4.8 | -1.8 | -3.6 | 1.4 | -4.5 | 2 | -1.7 |
| 02 UTC (09 VN) | -7.4 | -1.5 | -0.7 | 3.7 | 2.2 | -2.5 | 2 | -0.8 |
| 03 UTC (10 VN) | -7.4 | -2.5 | 1 | 1.5 | -0.1 | 0.9 | 3 | -0.9 |
| 04 UTC (11 VN) | 0.1 | 0.7 | 1.2 | -0.7 | 1.2 | 0.7 | 5 | 0.5 |
| 05 UTC (12 VN) | 3.9 | 3.7 | -1.5 | 1.6 | 0.7 | -3.5 | 4 | 0.8 |
| 06 UTC (13 VN) | 2.7 | -2.7 | 0.8 | 4 | -1.1 | -1.4 | 3 | 0.4 |
| 07 UTC (14 VN) | 0.1 | 4.3 | -2.4 | -0.6 | -1.5 | -0.1 | 2 | -0 |
| 08 UTC (15 VN) | -0.4 | -0 | 1.7 | 3.4 | 2.3 | 3.9 | 4 | 1.8 |
| 09 UTC (16 VN) | -3 | -2.2 | 1.1 | 1.8 | 1.3 | -1.4 | 3 | -0.3 |
| 10 UTC (17 VN) | 3.5 | 2.7 | 2.7 | 0.3 | 0 | -2.8 | 4 | 1 |
| 11 UTC (18 VN) | 0.6 | -1.2 | 1.5 | 2.1 | 0.8 | 2.3 | 5 | 1 |
| 12 UTC (19 VN) | -4.5 | -3.3 | 4 | 0.7 | -1.9 | -1.8 | 2 | -1 |
| 13 UTC (20 VN) | 14 | -3.2 | -2.3 | -0.2 | -2.5 | -2.6 | 1 | 0.2 |
| 14 UTC (21 VN) | -11.7 | 4 | 0.4 | -0.6 | 0.8 | -0.2 | 3 | -0.9 |
| 15 UTC (22 VN) | 3.4 | 0.7 | -0.5 | 1.4 | -1.9 | 2.2 | 4 | 0.8 |
| 16 UTC (23 VN) | 0.6 | -1.1 | 0.2 | 1 | -3.2 | -1.9 | 3 | -0.7 |
| 17 UTC (00 VN) | 0.2 | -10 | 2.7 | 6.6 | 3.7 | -2.5 | 4 | 0.1 |
| 18 UTC (01 VN) | 1.7 | -3.4 | 5.9 | 1.1 | -1.4 | -5.9 | 3 | -0.3 |
| 19 UTC (02 VN) | -0.2 | -1.8 | -1.4 | -7 | -0.5 | 2.9 | 1 | -1.4 |
| 20 UTC (03 VN) | -7.4 | 7.7 | 3.1 | -0.8 | -0.2 | 3.2 | 3 | 1.1 |
| 21 UTC (04 VN) | 12.7 | -4.5 | -0.3 | 5.2 | 3.7 | 0.7 | 4 | 2.7 |
| 22 UTC (05 VN) | -0.8 | 1 | 6.6 | 5.5 | 4.6 | -3.5 | 4 | 2.4 |
| 23 UTC (06 VN) | -0.4 | -2.3 | 0.4 | -2.3 | -3.3 | -1.5 | 1 | -1.6 |

21–22 UTC (4–5 giờ sáng VN) dương 4/6 năm, ~+2.5 bp/giờ — nhỏ hơn nhiều so với phí một vòng (~14 bp), không giao dịch được.

## 6. Tương quan

![Tương quan](img/quantlab_corr.png)

Trend BTC, ETH, rổ top 20 tương quan cao với nhau (0.6–0.7) — coi là một nguồn. Momentum chéo, cash & carry gần như
không tương quan với trend và với BTC (|ρ| < 0.1) → ghép được. Ngày BTC giảm > 3%:

|  | % TB ngày BTC < −3% |
|---|---|
| Cash & carry (coin có spot+swap OKX) | 0.01 |
| Cash & carry (mọi coin top 50 Binance) | 0.04 |
| Momentum chéo (coin có trên OKX) | 0.31 |
| Trend BTC | -0.67 |
| Trend ETH | -0.52 |
| Trend rổ top 20 | -0.34 |
| Momentum chéo | 0.49 |
| Short coin mới (hedge BTC) | 1.36 |
| Đổi alt/BTC | 0.06 |
| Carry funding chéo | 0.18 |
| Short funding cực đoan | 1.07 |
| Short coin pump 24h | 1.61 |
| Cặp đôi majors | -0.14 |
| Đảo chiều ngắn hạn | -0.51 |
| Giữ BTC | -5.17 |

## 7. Danh mục

Mỗi chiến lược được scale theo biến động 60 ngày gần nhất để đạt 20%/năm (tối đa ×3), rồi chia đều.
A dùng luật cố định trước holdout: ensemble giao dịch được trên OKX có SR 2021–24 > 0.3 (Short coin mới (hedge BTC), Trend BTC, Momentum chéo (coin có trên OKX), Trend ETH, Trend rổ top 20).
B bỏ hai thành phần yếu/rủi ro của A — có nhìn kết quả nên coi holdout của B là lạc quan hơn A.

| danh mục | %/năm | vol% | SR | DD% | SR 25–26 | %/năm 25–26 | DD% 25–26 |
|---|---|---|---|---|---|---|---|
| A: luật chọn trên 2021–24 | 13.5 | 14.1 | 0.95 | -16.7 | 1.37 | 18.7 | -10.2 |
| B: trend BTC + trend ETH + momentum OKX | 16.7 | 16.1 | 1.04 | -19 | 1.61 | 25.8 | -13.2 |
| Giữ BTC | 16.9 | 53.4 | 0.32 | -76.7 | -0.67 | -30 | -65.4 |

| % theo năm | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|
| A: luật chọn trên 2021–24 | 16 | -8 | 15 | 18 | 13 | 23 |
| B: trend BTC + trend ETH + momentum OKX | 19 | -10 | 19 | 17 | 20 | 30 |
| Giữ BTC | 26 | -82 | 104 | 93 | 2 | -60 |

![Đường vốn](img/quantlab_equity.png)

Với tài khoản $3,000 (B, biến động mục tiêu 16%/năm): kỳ vọng thô ~+15%/năm ≈ $450, năm xấu (như 2022) ~−10%.
Muốn ~25–30%/năm thì ×1.7 đòn bẩy, chấp nhận lỗ sâu ~−30%. Momentum chéo cần ~20 vị thế (10 long + 10 short, ~$150 mỗi lệnh
ở 1× gross) và đổi rổ mỗi tuần; trend BTC/ETH chỉ 2 vị thế, đổi khi giá cắt EMA.

## 8. Giới hạn — chưa mô hình

- Lọc "có trên OKX" dùng danh sách OKX hôm nay (từ ngày niêm yết): coin OKX đã gỡ bị thiếu → momentum OKX có thể hơi lạc quan.
- Trọng số giữ cố định giữa các lần đổi (không trôi theo giá); không có stop-loss; không mô hình thanh lý — ở 1–2× gross
  với ký quỹ isolated cho từng chân thì rủi ro thanh lý thấp nhưng không bằng 0 với coin nhỏ.
- Cash & carry: không mô hình chênh lệch giá spot–perp lúc vào/ra (basis) và phí rút/chuyển ví.
- Chưa có OI / long-short nhiều năm (chỉ có 6 tháng, nghiên cứu trước thấy không thêm lợi thế).

## 9. Bước tiếp theo đề xuất

1. Chạy giấy (paper/demo OKX) danh mục B 4–8 tuần: tín hiệu tính lúc 07:00 VN mỗi ngày (trend) và thứ Hai (momentum).
2. Thêm bộ lọc vol: khi BTC vol 30 ngày ở nhóm cao, giảm một nửa quy mô (phải kiểm walk-forward trước khi dùng).
3. Cash & carry bản OKX: chỉ bật khi funding TB 7 ngày của coin lớn > 0.03%/ngày (~11%/năm).
