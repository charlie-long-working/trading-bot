# Quant lab — Futures chỉ altcoin và chỉ số altcoin

Tạo bởi `python -m altscan.lab_alts` (dữ liệu, phí, trượt giá, funding như [QUANT_LAB.md](QUANT_LAB.md); mùa BTC như [QUANT_LAB_SEASONS.md](QUANT_LAB_SEASONS.md)). Chỉ số alt = trung bình đều top 50 alt theo volume 30 ngày (bỏ BTC/ETH), perp, cân lại mỗi tuần; gồm cả coin đã bị gỡ. Thiết kế 2021-03 → 2024-12, holdout 2025-01 → 2026-12.

## Kết luận (08/12/2026)

- **Long chỉ số alt bằng futures và giữ: thua cả chu kỳ.** Top 50 alt đều nhau: −8%/năm, lỗ sâu −97% (2022 và 2025 mỗi năm
  mất gần hết). Thắng BTC chỉ ở 2021 và 2023. Long alt/short BTC cũng âm (−14%/năm): alt yếu hơn BTC kéo dài từ 2022.
- **Giữ alt chỉ đáng khi BTC vào mùa Xuân** (giá vừa vượt SMA200, SMA50 còn dưới): +216%/năm trong 142 ngày (13 đợt).
  Trong mùa Hạ (BTC uptrend) chỉ số alt **−68%/năm**: tiền chảy vào BTC, không xuống alt.
- **Đuổi "altseason" thua:** long alt khi tỉ số alt/BTC trên MA → −9%/năm, holdout SR −1.35. Khi alt vừa mạnh hơn BTC 30 ngày,
  chỉ số alt sau đó −56%/năm; khi alt vừa yếu hơn → +43%/năm. Sức mạnh alt hồi quy, không kéo dài.
- **Trend trên chỉ số alt:** long-short gần hoà (SR 0.14). Short alt lãi về giá (+35%/năm) nhưng trả funding −19%/năm.
  Long/flat âm ở holdout. Trend từng coin alt cũng ≈ 0.
- **Thứ duy nhất có lợi thế với futures alt: momentum chéo trung tính** (long 10–20 alt mạnh nhất, short yếu nhất, đổi tuần).
  Coin có trên OKX: SR 0.90 cả kỳ, holdout 1.42, +44%/năm, lỗ sâu −23%. Tốt khi breadth 20–80%, vol BTC vừa, funding alt > 30%/năm;
  lỗ khi vol BTC cao (−55%/năm) và breadth < 20%. Phần lớn trùng chân momentum đã có trong danh mục B
  (thêm vào B: holdout SR 1.61 → 1.79, nhưng 2021–24 0.74 → 0.67) → không cần chân riêng.
- **Funding là tín hiệu nhiệt:** funding alt âm (short đông) → chỉ số alt +149%/năm (short squeeze); 0–10%/năm (bình thường) → −53%.
- Cẩn trọng: bảng theo bối cảnh là trung bình ngày; Xuân/Thu ít đợt. Lợi nhuận 30 ngày tới theo bối cảnh
  (mẫu không chồng nhau) không cho tín hiệu nào chắc chắn (≤ 34 mẫu mỗi ô).

Bối cảnh hiện tại (2026-12-06): mùa BTC **Đông**, breadth 18% alt trên EMA50, funding alt 7 ngày 5.0%/năm, alt vs BTC 30 ngày: Alt mạnh hơn, tỉ số alt/BTC trên MA50.

## Từng chiến lược

| chiến lược (TB mọi tham số) | SR 21–24 | %/năm 21–24 | SR 25–26 | %/năm 25–26 | DD% 25–26 | SR cả kỳ | %/năm | vol% | DD% cả kỳ |
|---|---|---|---|---|---|---|---|---|---|
| Long chỉ số alt (giữ) · top50 | 0.32 | 28.2 | -1.01 | -79.1 | -89.8 | -0.09 | -7.7 | 85.9 | -96.6 |
| Long alt / short BTC · top50 | 0.04 | 2.2 | -0.82 | -44.8 | -79 | -0.25 | -13.5 | 53.4 | -93.6 |
| Trend chỉ số alt long-short · top50 | 0.06 | 4.7 | 0.31 | 21.6 | -62.6 | 0.14 | 10.3 | 73.8 | -87.3 |
| Trend chỉ số alt long/flat · top50 | 0.28 | 13.6 | -1.25 | -29.3 | -48.3 | -0.02 | -0.8 | 41.3 | -66.4 |
| Trend chỉ số alt long/flat + BTC Xuân/Hạ · top50 | 0.34 | 13.7 | -1.12 | -24.4 | -43 | 0.03 | 0.9 | 35.3 | -65.5 |
| Long alt khi alt/BTC trên MA (altseason) · top50 | 0.03 | 1.6 | -1.35 | -31.3 | -48.2 | -0.24 | -9.4 | 39.3 | -77.6 |
| Trend chỉ số + tỉ số alt/BTC (cùng chiều) · top50 | -0.11 | -7.6 | 0.31 | 19.9 | -64 | 0.02 | 1.6 | 66.8 | -89.5 |
| Trend từng coin alt long-short · top50 | -0.04 | -2 | -0.19 | -8.2 | -46 | -0.08 | -4 | 51.2 | -74.5 |
| Trend từng coin alt long/flat · top50 | 0.25 | 9.9 | -1.18 | -38.2 | -59.7 | -0.17 | -6.2 | 37.5 | -71.6 |
| Momentum chéo chỉ alt (trung tính) · top50 | 0.16 | 3.9 | 1.45 | 55.9 | -19.7 | 0.72 | 21.3 | 29.5 | -45.7 |
| Long chỉ số alt (giữ) · top20 | 0.18 | 16.4 | -0.72 | -62.3 | -87.8 | -0.11 | -9.9 | 89.6 | -97.5 |
| Long alt / short BTC · top20 | -0.17 | -9.6 | -0.44 | -28 | -70 | -0.27 | -15.8 | 57.9 | -94.2 |
| Trend chỉ số alt long-short · top20 | -0.17 | -12.8 | -0.69 | -49.6 | -87.6 | -0.33 | -25.1 | 75.5 | -97.6 |
| Trend chỉ số alt long/flat · top20 | 0.08 | 3.9 | -1.36 | -46.3 | -66.1 | -0.3 | -12.9 | 43.1 | -85.8 |
| Trend chỉ số alt long/flat + BTC Xuân/Hạ · top20 | 0.16 | 6.2 | -1.01 | -29.6 | -53.4 | -0.16 | -5.7 | 36.2 | -73.1 |
| Long alt khi alt/BTC trên MA (altseason) · top20 | -0.18 | -7.7 | -1.41 | -57.5 | -74.1 | -0.58 | -24.3 | 42.2 | -91.3 |
| Trend chỉ số + tỉ số alt/BTC (cùng chiều) · top20 | -0.36 | -24.5 | -0.92 | -60.3 | -88.2 | -0.54 | -36.5 | 67.4 | -97.9 |
| Long chỉ số alt (giữ) · top50 OKX | 0.39 | 34.6 | -0.95 | -74.2 | -88.9 | -0.02 | -1.7 | 84.6 | -95.5 |
| Long alt / short BTC · top50 OKX | 0.17 | 8.6 | -0.76 | -39.9 | -73.2 | -0.15 | -7.6 | 51.7 | -89.8 |
| Trend chỉ số alt long-short · top50 OKX | 0 | 0.3 | -0.01 | -1 | -72.4 | -0 | -0.1 | 71.8 | -90.6 |
| Trend chỉ số alt long/flat · top50 OKX | 0.32 | 15.3 | -1.28 | -36 | -56.8 | -0.04 | -1.9 | 42.7 | -70.5 |
| Trend chỉ số alt long/flat + BTC Xuân/Hạ · top50 OKX | 0.39 | 16.3 | -1.12 | -30.4 | -51.6 | 0.02 | 0.7 | 37.1 | -68.6 |
| Long alt khi alt/BTC trên MA (altseason) · top50 OKX | -0.08 | -3.8 | -1.66 | -38.6 | -55.3 | -0.38 | -15.4 | 40.9 | -84.2 |
| Trend chỉ số + tỉ số alt/BTC (cùng chiều) · top50 OKX | -0.29 | -19 | -0.05 | -3.3 | -72.6 | -0.21 | -13.7 | 64.2 | -93.9 |
| Trend từng coin alt long-short · top50 OKX | 0.03 | 1.7 | 0.1 | 5 | -53.3 | 0.05 | 2.8 | 53.8 | -73.7 |
| Trend từng coin alt long/flat · top50 OKX | 0.41 | 15.5 | -0.89 | -27.8 | -50.5 | 0.03 | 1 | 35.8 | -59.8 |
| Momentum chéo chỉ alt (trung tính) · top50 OKX | 0.48 | 7.1 | 1.42 | 44.2 | -22.8 | 0.9 | 19.5 | 21.6 | -22.8 |
| Giữ BTC | 0.62 | 36.8 | -0.67 | -30 | -65.4 | 0.26 | 14.5 | 55.3 | -76.7 |

![alts](img/alts_equity.png)

### Lãi đến từ đâu

| %/năm ở 1× gross | giá | funding | phí+trượt | long TB | short TB |
|---|---|---|---|---|---|
| Long chỉ số alt (giữ) · top50 | -12.95 | 6.35 | -1.05 | 1 | 0 |
| Long alt / short BTC · top50 | -27.42 | 14.97 | -1.05 | 1 | 1 |
| Trend chỉ số alt long-short · top50 | 35.01 | -18.97 | -5.7 | 0.32 | 0.66 |
| Trend chỉ số alt long/flat · top50 | 5.78 | -3.98 | -2.57 | 0.32 | 0 |
| Trend chỉ số alt long/flat + BTC Xuân/Hạ · top50 | 6.28 | -3.39 | -1.96 | 0.26 | 0 |
| Long alt khi alt/BTC trên MA (altseason) · top50 | -5.26 | -1.8 | -2.36 | 0.29 | 0 |
| Trend chỉ số + tỉ số alt/BTC (cùng chiều) · top50 | 23.69 | -16.79 | -5.26 | 0.21 | 0.58 |
| Trend từng coin alt long-short · top50 | 1.87 | 0 | -5.91 | 0.39 | 0.52 |
| Trend từng coin alt long/flat · top50 | -7.72 | 4.39 | -2.88 | 0.39 | 0 |
| Momentum chéo chỉ alt (trung tính) · top50 | 14.8 | 13.59 | -7.13 | 0.5 | 0.5 |
| Long chỉ số alt (giữ) · top20 | -18.31 | 9.47 | -1.09 | 1 | 0 |
| Long alt / short BTC · top20 | -32.78 | 18.09 | -1.09 | 1 | 1 |
| Trend chỉ số alt long-short · top20 | -0.21 | -18.74 | -6.17 | 0.34 | 0.64 |
| Trend chỉ số alt long/flat · top20 | -8.14 | -1.91 | -2.87 | 0.34 | 0 |
| Trend chỉ số alt long/flat + BTC Xuân/Hạ · top20 | -1.28 | -2.33 | -2.13 | 0.27 | 0 |
| Long alt khi alt/BTC trên MA (altseason) · top20 | -24.36 | 2.52 | -2.49 | 0.3 | 0 |
| Trend chỉ số + tỉ số alt/BTC (cùng chiều) · top20 | -16.65 | -14.31 | -5.54 | 0.21 | 0.55 |
| Long chỉ số alt (giữ) · top50 OKX | -2.56 | 1.51 | -0.69 | 1 | 0 |
| Long alt / short BTC · top50 OKX | -17.03 | 10.13 | -0.69 | 1 | 1 |
| Trend chỉ số alt long-short · top50 OKX | 20.45 | -14.21 | -6.34 | 0.35 | 0.63 |
| Trend chỉ số alt long/flat · top50 OKX | 6.19 | -5.06 | -2.99 | 0.35 | 0 |
| Trend chỉ số alt long/flat + BTC Xuân/Hạ · top50 OKX | 7.18 | -4.25 | -2.25 | 0.28 | 0 |
| Long alt khi alt/BTC trên MA (altseason) · top50 OKX | -10.04 | -2.62 | -2.79 | 0.32 | 0 |
| Trend chỉ số + tỉ số alt/BTC (cùng chiều) · top50 OKX | 3.97 | -11.77 | -5.93 | 0.23 | 0.53 |
| Trend từng coin alt long-short · top50 OKX | 11.95 | -2.93 | -6.2 | 0.36 | 0.57 |
| Trend từng coin alt long/flat · top50 OKX | 4.1 | -0.12 | -2.99 | 0.36 | 0 |
| Momentum chéo chỉ alt (trung tính) · top50 OKX | 19.06 | 6.04 | -5.57 | 0.38 | 0.38 |

## Khi nào có lãi (top 50, %/năm trung bình trong các ngày thuộc bối cảnh)

### Mùa BTC

| % theo năm | Xuân (142d) | Hạ (916d) | Thu (133d) | Đông (774d) |
|---|---|---|---|---|
| Long chỉ số alt (giữ) · top50 | 216 | -68 | 52 | 3 |
| Long alt / short BTC · top50 | 89 | -79 | 122 | -3 |
| Trend chỉ số alt long-short · top50 | -119 | 40 | -98 | 24 |
| Trend chỉ số alt long/flat · top50 | 61 | -16 | -32 | 13 |
| Trend chỉ số alt long/flat + BTC Xuân/Hạ · top50 | 61 | -14 | -4 | 6 |
| Long alt khi alt/BTC trên MA (altseason) · top50 | 18 | -24 | -49 | 7 |
| Trend chỉ số + tỉ số alt/BTC (cùng chiều) · top50 | -163 | 32 | -114 | 19 |
| Trend từng coin alt long-short · top50 | 47 | -13 | -36 | 1 |
| Trend từng coin alt long/flat · top50 | 141 | -36 | -2 | -1 |
| Momentum chéo chỉ alt (trung tính) · top50 | 26 | 28 | 22 | 6 |
| Giữ BTC | 136 | 23 | -66 | 10 |

### Breadth (alt trên EMA50)

| % theo năm | <20% (686d) | 20–40% (502d) | 40–60% (261d) | 60–80% (257d) | >80% (400d) |
|---|---|---|---|---|---|
| Long chỉ số alt (giữ) · top50 | 57 | -120 | -38 | -7 | 41 |
| Long alt / short BTC · top50 | 57 | -128 | -19 | -32 | 24 |
| Trend chỉ số alt long-short · top50 | -61 | 113 | -5 | -32 | 41 |
| Trend chỉ số alt long/flat · top50 | -5 | -7 | -12 | -22 | 36 |
| Trend chỉ số alt long/flat + BTC Xuân/Hạ · top50 | -0 | -2 | -25 | -3 | 27 |
| Long alt khi alt/BTC trên MA (altseason) · top50 | 15 | -25 | -7 | -37 | -15 |
| Trend chỉ số + tỉ số alt/BTC (cùng chiều) · top50 | -42 | 96 | -0 | -47 | -9 |
| Trend từng coin alt long-short · top50 | -53 | 29 | 16 | 3 | 20 |
| Trend từng coin alt long/flat · top50 | -2 | -39 | -4 | -3 | 25 |
| Momentum chéo chỉ alt (trung tính) · top50 | -12 | 47 | 44 | 13 | 37 |
| Giữ BTC | 3 | 14 | -11 | 35 | 39 |

### Funding alt 7d

| % theo năm | âm (270d) | 0–10%/năm (1181d) | 10–30%/năm (489d) | >30%/năm (166d) |
|---|---|---|---|---|
| Long chỉ số alt (giữ) · top50 | 149 | -53 | -17 | 86 |
| Long alt / short BTC · top50 | 96 | -56 | -22 | 132 |
| Trend chỉ số alt long-short · top50 | -150 | 20 | 67 | 39 |
| Trend chỉ số alt long/flat · top50 | -7 | -17 | 24 | 54 |
| Trend chỉ số alt long/flat + BTC Xuân/Hạ · top50 | 4 | -14 | 29 | 19 |
| Long alt khi alt/BTC trên MA (altseason) · top50 | 42 | -18 | -21 | 0 |
| Trend chỉ số + tỉ số alt/BTC (cùng chiều) · top50 | -101 | 19 | 22 | -15 |
| Trend từng coin alt long-short · top50 | -113 | -5 | 52 | 14 |
| Trend từng coin alt long/flat · top50 | 11 | -27 | 19 | 40 |
| Momentum chéo chỉ alt (trung tính) · top50 | -21 | 25 | 3 | 120 |
| Giữ BTC | 55 | 7 | 17 | -8 |

### Vol BTC

| % theo năm | thấp (1214d) | vừa (547d) | cao (194d) |
|---|---|---|---|
| Long chỉ số alt (giữ) · top50 | -49 | 66 | -48 |
| Long alt / short BTC · top50 | -49 | 12 | 28 |
| Trend chỉ số alt long-short · top50 | 47 | -34 | -31 |
| Trend chỉ số alt long/flat · top50 | -2 | 18 | -50 |
| Trend chỉ số alt long/flat + BTC Xuân/Hạ · top50 | -1 | 16 | -35 |
| Long alt khi alt/BTC trên MA (altseason) · top50 | -21 | 5 | 7 |
| Trend chỉ số + tỉ số alt/BTC (cùng chiều) · top50 | 28 | -46 | 27 |
| Trend từng coin alt long-short · top50 | 1 | 11 | -57 |
| Trend từng coin alt long/flat · top50 | -22 | 41 | -63 |
| Momentum chéo chỉ alt (trung tính) · top50 | 14 | 56 | -55 |
| Giữ BTC | 9 | 61 | -75 |

### Alt vs BTC 30d

| % theo năm | Alt mạnh hơn (599d) | Ngang BTC (961d) | Alt yếu hơn (546d) |
|---|---|---|---|
| Long chỉ số alt (giữ) · top50 | -56 | -6 | 43 |
| Long alt / short BTC · top50 | 5 | -43 | 18 |
| Trend chỉ số alt long-short · top50 | -13 | 16 | 26 |
| Trend chỉ số alt long/flat · top50 | -40 | 6 | 31 |
| Trend chỉ số alt long/flat + BTC Xuân/Hạ · top50 | -28 | 1 | 32 |
| Long alt khi alt/BTC trên MA (altseason) · top50 | -57 | 13 | 3 |
| Trend chỉ số + tỉ số alt/BTC (cùng chiều) · top50 | -29 | 23 | -2 |
| Trend từng coin alt long-short · top50 | -11 | 11 | -23 |
| Trend từng coin alt long/flat · top50 | -39 | 6 | 8 |
| Momentum chéo chỉ alt (trung tính) · top50 | 40 | 25 | -6 |
| Giữ BTC | -47 | 42 | 34 |

### Tỉ số alt/BTC vs MA50

| % theo năm | trên MA50 (731d) | dưới MA50 (1375d) |
|---|---|---|
| Long chỉ số alt (giữ) · top50 | -8 | -8 |
| Long alt / short BTC · top50 | 14 | -28 |
| Trend chỉ số alt long-short · top50 | -23 | 28 |
| Trend chỉ số alt long/flat · top50 | -20 | 10 |
| Trend chỉ số alt long/flat + BTC Xuân/Hạ · top50 | -14 | 9 |
| Long alt khi alt/BTC trên MA (altseason) · top50 | -33 | 3 |
| Trend chỉ số + tỉ số alt/BTC (cùng chiều) · top50 | -35 | 21 |
| Trend từng coin alt long-short · top50 | -31 | 10 |
| Trend từng coin alt long/flat · top50 | -25 | 4 |
| Momentum chéo chỉ alt (trung tính) · top50 | 6 | 29 |
| Giữ BTC | -8 | 26 |

### Mùa × breadth (giữ chỉ số alt)

| giữ alt %/năm: mùa × breadth | <20% | 20–40% | 40–60% | 60–80% | >80% |
|---|---|---|---|---|---|
| Xuân | <NA> (0d) | 265 (6d) | 493 (14d) | 167 (39d) | 189 (83d) |
| Hạ | 27 (183d) | -214 (200d) | -73 (154d) | -60 (158d) | -15 (221d) |
| Thu | 311 (93d) | -563 (38d) | -314 (2d) | <NA> (0d) | <NA> (0d) |
| Đông | 28 (351d) | 3 (254d) | -45 (87d) | -34 (46d) | -64 (36d) |

### Lợi nhuận 30 ngày tới của chỉ số alt theo bối cảnh lúc vào (mẫu không chồng nhau)

| Mùa BTC | số mẫu | TB 30d % | trung vị 30d % | % lần dương |
|---|---|---|---|---|
| Xuân | 2 | 4.6 | 4.6 | 50 |
| Hạ | 34 | -4 | -3.8 | 32 |
| Thu | 2 | 7.3 | 7.3 | 100 |
| Đông | 27 | -0.2 | -1.3 | 44 |

| Breadth (alt trên EMA50) | số mẫu | TB 30d % | trung vị 30d % | % lần dương |
|---|---|---|---|---|
| <20% | 23 | -2.4 | -7.1 | 35 |
| 20–40% | 18 | -1.4 | -4.9 | 39 |
| 40–60% | 10 | -11.3 | -8.9 | 30 |
| 60–80% | 6 | 16.2 | 10 | 67 |
| >80% | 13 | -2 | -12.3 | 46 |

| Funding alt 7d | số mẫu | TB 30d % | trung vị 30d % | % lần dương |
|---|---|---|---|---|
| âm | 11 | 2 | 0.2 | 55 |
| 0–10%/năm | 38 | -4.1 | -7.3 | 32 |
| 10–30%/năm | 16 | 1.1 | -1.2 | 50 |
| >30%/năm | 5 | -1.1 | -13.8 | 40 |

| Tỉ số alt/BTC vs MA50 | số mẫu | TB 30d % | trung vị 30d % | % lần dương |
|---|---|---|---|---|
| trên MA50 | 26 | -4.5 | -9 | 42 |
| dưới MA50 | 44 | -0.1 | -5 | 39 |

| Alt vs BTC 30d | số mẫu | TB 30d % | trung vị 30d % | % lần dương |
|---|---|---|---|---|
| Alt mạnh hơn | 24 | 0.7 | -0.2 | 50 |
| Ngang BTC | 31 | -4.1 | -8.8 | 32 |
| Alt yếu hơn | 15 | -0.9 | -5.7 | 40 |

## Theo năm

| % theo năm | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|
| Long chỉ số alt (giữ) · top50 | 106 | -129 | 96 | 35 | -95 | -57 |
| Long alt / short BTC · top50 | 96 | -42 | 1 | -47 | -93 | 7 |
| Trend chỉ số alt long-short · top50 | -21 | 60 | -15 | -6 | 15 | 27 |
| Trend chỉ số alt long/flat · top50 | 38 | -35 | 39 | 11 | -41 | -16 |
| Trend chỉ số alt long/flat + BTC Xuân/Hạ · top50 | 24 | -8 | 34 | 3 | -39 | -8 |
| Long alt khi alt/BTC trên MA (altseason) · top50 | 16 | -45 | 28 | 7 | -33 | -27 |
| Trend chỉ số + tỉ số alt/BTC (cùng chiều) · top50 | -44 | 50 | -25 | -9 | 22 | 16 |
| Trend từng coin alt long-short · top50 | -10 | 26 | -2 | -21 | -15 | -1 |
| Trend từng coin alt long/flat · top50 | 40 | -52 | 45 | 4 | -44 | -30 |
| Momentum chéo chỉ alt (trung tính) · top50 | 40 | -39 | 4 | 10 | 53 | 55 |
| Giữ BTC | 26 | -82 | 104 | 93 | 2 | -60 |

## Thêm vào danh mục B

| danh mục (chân alt chọn theo SR 21–24) | SR 21–24 | %/năm 21–24 | SR 25–26 | %/năm 25–26 | DD% 25–26 | SR cả kỳ | %/năm | vol% | DD% cả kỳ |
|---|---|---|---|---|---|---|---|---|---|
| B gốc | 0.74 | 11.9 | 1.61 | 25.8 | -13.2 | 1.04 | 16.7 | 16.1 | -19 |
| B + Momentum chéo chỉ alt (trung tính) · top50 OKX (vol 20%) | 0.67 | 10.6 | 1.79 | 27.7 | -12.4 | 1.06 | 16.6 | 15.6 | -20.5 |
