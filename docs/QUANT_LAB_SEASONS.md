# Quant lab — Bốn mùa: chia long/short theo xu hướng BTC

Tạo bởi `python -m altscan.lab_seasons` (cùng dữ liệu, phí, trượt giá, funding như [QUANT_LAB.md](QUANT_LAB.md)). Thiết kế 2021-03 → 2024-12, holdout 2025-01 → 2026-12. Mọi dòng là trung bình mọi tham số (không chọn tham số).

## Kết luận (08/12/2026)

- **Mùa dùng để chia long/short không làm tốt hơn.** Danh mục B gốc (trend BTC/ETH long-short + momentum trung tính)
  holdout 2025–26 SR 1.67, +27%/năm; bản thay chân theo mùa (B-mùa) SR 1.07, +21%/năm.
- **Trend BTC/ETH + cổng mùa (gate):** BTC gần như không đổi (cổng trùng với tín hiệu EMA đa số ngày); ETH tốt hơn
  ở 2021–24 (SR 0.23 → 0.44), holdout như cũ. Có thể dùng cho ETH, lợi ích nhỏ.
- **Long-only theo mùa (lf, gate_lf):** đẹp ở 2021–24 (SR ~0.7) nhưng ≈ 0 ở 2025–26 vì 2026 BTC −60%: tiền nằm ở chân short.
  Bỏ chân short trong downtrend là bỏ đúng phần lãi.
- **Nghiêng momentum theo mùa (tilt):** làm hỏng chiến lược. Momentum trung tính SR 1.46 holdout → tilt 50% 0.64 → tilt 100% 0.18,
  lỗ sâu −68%. Nghiêng = thêm rủi ro BTC vào một rổ vốn sống nhờ trung tính; MA 50/200 báo mùa trễ.
  Lọc coin theo EMA50 riêng (coinflt) cũng kém hơn (1.00).
- **Mùa thuần (long Hạ / short Đông, không EMA):** SR 0.18 — tín hiệu MA quá trễ để tự đứng.
- **Danh mục 4 mùa (tỷ trọng theo Sharpe từng mùa, fit 2021–24):** holdout SR 1.33, +22%/năm, lỗ sâu −9.9% (B gốc −13.8%).
  Ít lỗ hơn nhưng lãi kém hơn B; tỷ trọng Xuân/Thu học từ ~140 ngày, 13–18 đợt ngắn (7–11 ngày) → dễ khớp nhiễu.
  Chân Hạ dồn 77% vào cash & carry OKX, mà chân này ≈ 0 ở 2025–26.
- **Tiền kiếm ở đâu:** Xuân (BTC +136%/năm) và Thu (BTC −66%/năm) chỉ chiếm 14% số ngày nhưng là nơi trend long-short
  ăn nhiều nhất (+50…+180%/năm). Hạ và Đông kéo dài (~50 ngày/đợt) nhưng trend chỉ +5…15%/năm.
- **Dùng mùa thế nào:** làm bối cảnh và chỉnh quy mô (ví dụ funding/cash & carry trong Hạ), không lật hướng momentum.
  Hướng long/short để tín hiệu EMA của từng tài sản quyết định.

## Định nghĩa mùa

| mùa | điều kiện | ý nghĩa |
|---|---|---|
| Xuân | giá > MA chậm, MA nhanh < MA chậm | hồi phục sau downtrend |
| Hạ | giá > MA chậm, MA nhanh > MA chậm | uptrend |
| Thu | giá < MA chậm, MA nhanh > MA chậm | uptrend gãy |
| Đông | giá < MA chậm, MA nhanh < MA chậm | downtrend |

Hai bộ MA: 50/200 và 20/100 ngày (SMA của BTC). Các biến thể theo mùa lấy trung bình cả hai.
Hiện tại (2026-12-06): **Đông** theo 50/200 (từ 2026-12-05), **Đông** theo 20/100. BTC 43,061, SMA50 69,894, SMA200 70,886.

| mùa (50/200) | số ngày | số lần vào mùa | dài TB (ngày) | BTC %/năm trong mùa | BTC vol% |
|---|---|---|---|---|---|
| Xuân | 142 | 13 | 11 | 136 | 47 |
| Hạ | 916 | 18 | 51 | 23 | 49 |
| Thu | 133 | 18 | 7 | -66 | 62 |
| Đông | 774 | 14 | 55 | 10 | 56 |

## Từng chiến lược

| chiến lược (ensemble, 1× gross) | SR 21–24 | %/năm 21–24 | SR 25–26 | %/năm 25–26 | DD% 25–26 | SR cả kỳ | %/năm | vol% | DD% cả kỳ |
|---|---|---|---|---|---|---|---|---|---|
| Trend BTC · ls | 0.36 | 16.1 | 0.88 | 39.4 | -31.1 | 0.54 | 23.9 | 44.5 | -48 |
| Trend BTC · lf | 0.67 | 23.9 | -0.09 | -2.7 | -32.7 | 0.44 | 15 | 34.2 | -44.9 |
| Trend BTC · gate | 0.36 | 15.9 | 0.9 | 40.5 | -32.7 | 0.55 | 24.1 | 44.1 | -49.1 |
| Trend BTC · gate_lf | 0.71 | 23.2 | -0.07 | -2 | -26.5 | 0.47 | 14.8 | 31.3 | -32.2 |
| Trend BTC · season | 0.2 | 9.1 | 0.15 | 6.3 | -40.3 | 0.18 | 8.2 | 44.7 | -48.1 |
| Trend ETH · ls | 0.23 | 9.8 | 0.91 | 41.5 | -31.2 | 0.46 | 20.4 | 44.1 | -57 |
| Trend ETH · lf | 0.61 | 21.7 | 0.12 | 3.6 | -30.6 | 0.47 | 15.7 | 33.6 | -44.7 |
| Trend ETH · gate | 0.44 | 18.6 | 0.88 | 38.9 | -38.5 | 0.59 | 25.4 | 42.9 | -52.6 |
| Trend ETH · gate_lf | 0.55 | 17.4 | 0.1 | 2.6 | -31.5 | 0.42 | 12.4 | 29.9 | -35.5 |
| Trend ETH · season | 0.47 | 21.5 | 0.09 | 4.3 | -57.8 | 0.34 | 15.7 | 46.4 | -57.8 |
| Momentum OKX · neutral | 0.49 | 7.4 | 1.46 | 45.2 | -24.2 | 0.92 | 20 | 21.7 | -24.2 |
| Momentum OKX · tilt50 | 0.55 | 17.5 | 0.64 | 29.5 | -35.1 | 0.58 | 21.5 | 37.4 | -56.6 |
| Momentum OKX · tilt100 | 0.49 | 27.7 | 0.18 | 13.8 | -67.6 | 0.36 | 23 | 63.7 | -87.3 |
| Momentum OKX · coinflt | 0.37 | 8 | 1 | 37.5 | -28.7 | 0.64 | 17.9 | 27.9 | -31 |
| Momentum OKX · tilt50+coinflt | 0.45 | 15.7 | 0.44 | 21.6 | -41.8 | 0.44 | 17.7 | 40.4 | -66.1 |
| Cash & carry OKX | 6.26 | 4.4 | -0.84 | -0.3 | -0.9 | 4.62 | 2.8 | 0.6 | -0.9 |
| Giữ BTC | 0.62 | 36.8 | -0.67 | -30 | -65.4 | 0.26 | 14.5 | 55.3 | -76.7 |

![sleeves](img/seasons_sleeves.png)

| % theo năm | Xuân (142d) | Hạ (916d) | Thu (133d) | Đông (774d) |
|---|---|---|---|---|
| Trend BTC · ls | 174 | 6 | 85 | 15 |
| Trend BTC · lf | 185 | 6 | -15 | 9 |
| Trend BTC · gate | 179 | 8 | 106 | 7 |
| Trend BTC · gate_lf | 181 | 6 | -2 | 5 |
| Trend BTC · season | 51 | 10 | 59 | -8 |
| Trend ETH · ls | 32 | 3 | 161 | 13 |
| Trend ETH · lf | 84 | 8 | 3 | 10 |
| Trend ETH · gate | 77 | 14 | 162 | 4 |
| Trend ETH · gate_lf | 78 | 10 | -2 | 2 |
| Trend ETH · season | 39 | 24 | 68 | -17 |
| Momentum OKX · neutral | 76 | 24 | 5 | 10 |
| Momentum OKX · tilt50 | 162 | 13 | 56 | -0 |
| Momentum OKX · tilt100 | 249 | 1 | 107 | -10 |
| Momentum OKX · coinflt | 81 | 24 | -12 | 1 |
| Momentum OKX · tilt50+coinflt | 168 | 8 | 42 | -9 |
| Cash & carry OKX | 1 | 7 | -1 | -0 |
| Giữ BTC | 136 | 23 | -66 | 10 |

| % theo năm | Xuân (104d) | Hạ (947d) | Thu (112d) | Đông (902d) |
|---|---|---|---|---|
| Trend BTC · ls | 178 | 14 | 54 | 13 |
| Trend BTC · lf | 201 | 13 | 19 | -7 |
| Trend BTC · gate | 138 | 19 | 51 | 14 |
| Trend BTC · gate_lf | 151 | 17 | 5 | -1 |
| Trend BTC · season | -54 | 12 | 32 | 9 |
| Trend ETH · ls | 21 | 16 | 91 | 18 |
| Trend ETH · lf | 104 | 25 | 4 | -4 |
| Trend ETH · gate | 43 | 25 | 110 | 14 |
| Trend ETH · gate_lf | 66 | 22 | 2 | -2 |
| Trend ETH · season | -41 | 31 | 65 | 0 |
| Momentum OKX · neutral | -16 | 41 | 28 | 1 |
| Momentum OKX · tilt50 | -4 | 40 | 17 | 5 |
| Momentum OKX · tilt100 | 9 | 39 | 6 | 9 |
| Momentum OKX · coinflt | -25 | 48 | -1 | -8 |
| Momentum OKX · tilt50+coinflt | -11 | 44 | -14 | -4 |
| Cash & carry OKX | -0 | 7 | -0 | -0 |
| Giữ BTC | 198 | 25 | -6 | -27 |

| % theo năm | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|
| Trend BTC · ls | -19 | 24 | 18 | 38 | 3 | 73 |
| Trend BTC · lf | -8 | -32 | 66 | 67 | -3 | -3 |
| Trend BTC · gate | -37 | 43 | 18 | 37 | 2 | 76 |
| Trend BTC · gate_lf | -20 | -6 | 52 | 63 | -3 | -0 |
| Trend BTC · season | -50 | 65 | -16 | 36 | -8 | 20 |
| Trend ETH · ls | 16 | 6 | -9 | 25 | 26 | 54 |
| Trend ETH · lf | 37 | -26 | 31 | 41 | 16 | -9 |
| Trend ETH · gate | -1 | 24 | 9 | 39 | 37 | 38 |
| Trend ETH · gate_lf | 11 | -7 | 22 | 40 | 19 | -14 |
| Trend ETH · season | -5 | 41 | 9 | 37 | 30 | -21 |
| Momentum OKX · neutral | 20 | -9 | -1 | 18 | 42 | 46 |
| Momentum OKX · tilt50 | 25 | 12 | 19 | 11 | -2 | 59 |
| Momentum OKX · tilt100 | 30 | 33 | 38 | 4 | -45 | 72 |
| Momentum OKX · coinflt | 23 | -15 | 15 | 9 | 27 | 46 |
| Momentum OKX · tilt50+coinflt | 31 | 6 | 23 | 1 | -15 | 57 |
| Cash & carry OKX | 0 | -0 | 5 | 12 | 0 | -1 |
| Giữ BTC | 26 | -82 | 104 | 93 | 2 | -60 |

## Danh mục

Mỗi chân được đưa về biến động 20%/năm (theo 60 ngày trước). Tỷ trọng 4 mùa = Sharpe của từng chân trong mùa đó, chỉ tính trên 2021–24, số âm → 0; dùng nguyên cho 2025–26.

| tỷ trọng (fit 2021–24) | Xuân | Hạ | Thu | Đông |
|---|---|---|---|---|
| Trend BTC · ls | 0.16 | 0.05 | 0 | 0.62 |
| Trend ETH · ls | 0.03 | 0 | 0.16 | 0.35 |
| Momentum OKX · neutral | 0.1 | 0.06 | 0.38 | 0 |
| Trend BTC · gate | 0.14 | 0.04 | 0 | 0 |
| Trend ETH · gate | 0.03 | 0.04 | 0.18 | 0.04 |
| Momentum OKX · tilt50+coinflt | 0.26 | 0.03 | 0.28 | 0 |
| Cash & carry OKX | 0.28 | 0.77 | 0 | 0 |

| danh mục | SR 21–24 | %/năm 21–24 | SR 25–26 | %/năm 25–26 | DD% 25–26 | SR cả kỳ | %/năm | vol% | DD% cả kỳ |
|---|---|---|---|---|---|---|---|---|---|
| B (gốc): trend BTC/ETH ls + momentum neutral | 0.57 | 9.1 | 1.67 | 27.3 | -13.8 | 0.97 | 15.5 | 16 | -17.1 |
| B-mùa: trend gate + momentum tilt50+coinflt | 0.56 | 10.7 | 1.07 | 20.6 | -12.3 | 0.74 | 14.2 | 19.3 | -24.9 |
| 4 mùa: tỷ trọng theo mùa (fit 21–24) | 1.06 | 15.2 | 1.33 | 21.6 | -9.9 | 1.16 | 17.4 | 15 | -14.8 |
| Giữ BTC | 0.73 | 42.2 | -0.67 | -30 | -65.4 | 0.32 | 16.9 | 53.4 | -76.7 |

| % theo năm | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|
| B (gốc): trend BTC/ETH ls + momentum neutral | 12 | 2 | 4 | 17 | 17 | 35 |
| B-mùa: trend gate + momentum tilt50+coinflt | 3 | 19 | 9 | 13 | 6 | 34 |
| 4 mùa: tỷ trọng theo mùa (fit 21–24) | 13 | 13 | 18 | 10 | 11 | 31 |
| Giữ BTC | 26 | -82 | 104 | 93 | 2 | -60 |

| %/năm theo mùa | Xuân (142d) | Hạ (916d) | Thu (133d) | Đông (774d) |
|---|---|---|---|---|
| B (gốc): trend BTC/ETH ls + momentum neutral | 71 | 8 | 47 | 10 |
| B-mùa: trend gate + momentum tilt50+coinflt | 82 | 5 | 57 | 5 |
| 4 mùa: tỷ trọng theo mùa (fit 21–24) | 70 | 7 | 53 | 15 |
| Giữ BTC | 136 | 23 | -66 | 10 |

![portfolio](img/seasons_portfolio.png)
